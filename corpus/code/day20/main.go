package main

import (
	"bufio"
	"context"
	"embed"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

//go:embed web/index.html
var webFS embed.FS

type config struct {
	baseURL          string
	model            string
	keyFile          string
	apiKey           string
	addr             string
	fsEnabled        bool
	fsCommand        string
	fsPackage        string
	fsRoot           string
	weatherFlagsPath string
	mcpStartTimeout  time.Duration
	reportPathPrompt string
}

type server struct {
	cfg     config
	store   *ChatStore
	agent   *Agent
	mcp     *MCPManager
	mcpInfo []MCPStatus
	chatMu  sync.Mutex
}

func main() {
	if len(os.Args) > 1 {
		switch os.Args[1] {
		case "weather-mcp":
			runWeatherMCPServer()
			return
		case "finance-mcp":
			runFinanceMCPServer()
			return
		}
	}

	if err := loadDotEnv(".env"); err != nil {
		log.Printf("config: %v", err)
	}

	cfg := loadConfig()
	if cfg.apiKey == "" {
		log.Printf("deepseek: ключ не найден в %s", cfg.keyFile)
	}

	store, err := NewChatStore("data")
	if err != nil {
		log.Fatalf("store: %v", err)
	}

	if err := os.MkdirAll(cfg.fsRoot, 0o755); err != nil {
		log.Fatalf("filesystem root: %v", err)
	}
	absRoot, err := filepath.Abs(cfg.fsRoot)
	if err != nil {
		log.Fatalf("filesystem root: %v", err)
	}
	cfg.fsRoot = absRoot
	cfg.reportPathPrompt = filepath.Join(absRoot, "trip-report.md")

	exe, err := os.Executable()
	if err != nil {
		log.Fatalf("executable: %v", err)
	}
	exe, _ = filepath.Abs(exe)
	workDir, _ := os.Getwd()

	tools := map[string]Tool{}
	mcpCtx, mcpCancel := context.WithCancel(context.Background())
	defer mcpCancel()
	manager := NewMCPManager(buildMCPServerConfigs(exe, workDir, cfg), cfg.mcpStartTimeout)
	manager.Start(mcpCtx)
	manager.AddTools(tools)

	statuses := manager.Statuses()
	if !cfg.fsEnabled {
		statuses = append(statuses, MCPStatus{
			Name:   "filesystem",
			Status: "unavailable",
			Tools:  []string{},
			Error:  "отключён через MCP_FILESYSTEM_ENABLED=false",
		})
		sort.Slice(statuses, func(i, j int) bool { return statuses[i].Name < statuses[j].Name })
	}
	for _, status := range statuses {
		if status.Status == "connected" {
			log.Printf("mcp %s: подключён, инструментов: %d", status.Name, len(status.Tools))
		} else {
			log.Printf("mcp %s: НЕДОСТУПЕН: %s", status.Name, status.Error)
		}
	}

	client := NewDeepSeekClient(cfg.baseURL, cfg.apiKey, cfg.model)
	agent := NewAgent(client, tools, 10, buildSystemPrompt(cfg, statuses))

	s := &server{cfg: cfg, store: store, agent: agent, mcp: manager, mcpInfo: statuses}

	mux := http.NewServeMux()
	mux.HandleFunc("GET /", s.index)
	mux.HandleFunc("GET /healthz", s.health)
	mux.HandleFunc("GET /api/state", s.state)
	mux.HandleFunc("POST /api/chat", s.chat)
	mux.HandleFunc("POST /api/chat/reset", s.reset)
	mux.HandleFunc("GET /api/mcp/status", s.mcpStatus)
	mux.HandleFunc("GET /api/weather/flags", s.getWeatherFlags)
	mux.HandleFunc("POST /api/weather/flags", s.setWeatherFlags)

	srv := &http.Server{
		Addr:              cfg.addr,
		Handler:           logRequests(mux),
		ReadHeaderTimeout: 10 * time.Second,
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	go func() {
		log.Printf("сервер запущен: http://localhost%s (модель: %s)", cfg.addr, cfg.model)
		if err := srv.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Fatalf("server: %v", err)
		}
	}()

	<-ctx.Done()
	log.Println("остановка...")

	shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := srv.Shutdown(shutdownCtx); err != nil {
		log.Printf("shutdown: %v", err)
	}
	manager.Close()
}

func buildMCPServerConfigs(exe, workDir string, cfg config) []MCPServerConfig {
	configs := []MCPServerConfig{
		{
			Name:    "weather",
			Command: exe,
			Args:    []string{"weather-mcp"},
			Env:     []string{"WEATHER_FLAGS_FILE=" + cfg.weatherFlagsPath},
			Dir:     workDir,
		},
		{Name: "finance", Command: exe, Args: []string{"finance-mcp"}, Dir: workDir},
	}
	if cfg.fsEnabled {
		command := cfg.fsCommand
		args := []string{"-y", cfg.fsPackage, cfg.fsRoot}
		env := []string(nil)
		if runtime.GOOS == "windows" && strings.EqualFold(filepath.Ext(command), ".cmd") {
			nodeDir := filepath.Dir(command)
			nodeExe := filepath.Join(nodeDir, "node.exe")
			npxCLI := filepath.Join(nodeDir, "node_modules", "npm", "bin", "npx-cli.js")
			if fileExists(nodeExe) && fileExists(npxCLI) {
				command = nodeExe
				args = append([]string{npxCLI}, args...)
			}
			env = append(env, "PATH="+nodeDir+string(os.PathListSeparator)+os.Getenv("PATH"))
		}
		configs = append(configs, MCPServerConfig{
			Name:    "filesystem",
			Command: command,
			Args:    args,
			Env:     env,
			Dir:     workDir,
		})
	}
	return configs
}

func buildSystemPrompt(cfg config, statuses []MCPStatus) string {
	var b strings.Builder
	b.WriteString("Ты — агент оркестрации MCP. Все инструменты имеют имя <server>__<tool>; префикс означает MCP-сервер, на который нужно отправить вызов.\n")
	b.WriteString("Сам выбирай инструменты по описанию. Для длинной задачи выполняй шаги последовательно и передавай данные из результата одного инструмента в аргументы следующего.\n")
	b.WriteString("Если инструмент вернул ошибку или MCP-сервер недоступен, сообщи пользователю точную причину. Категорически нельзя выдумывать успешный результат, путь к файлу или содержимое отчёта.\n")
	b.WriteString("Для отчёта о поездке используй цепочку: weather__search_weather, затем finance__calculate_trip_budget, затем finance__convert_currency, затем filesystem__write_file.\n")
	b.WriteString("Разрешённая папка для файлов: " + cfg.fsRoot + ". Сохраняй отчёт по абсолютному пути внутри неё, например " + cfg.reportPathPrompt + ".\n")
	unavailable := make([]string, 0)
	seen := map[string]bool{}
	addUnavailable := func(name string) {
		if !seen[name] {
			seen[name] = true
			unavailable = append(unavailable, name)
		}
	}
	if !cfg.fsEnabled {
		addUnavailable("filesystem")
	}
	for _, status := range statuses {
		if status.Status != "connected" {
			addUnavailable(status.Name)
		}
	}
	if len(unavailable) > 0 {
		b.WriteString("Недоступные MCP-серверы: " + strings.Join(unavailable, ", ") + ". Не утверждай, что их инструменты были выполнены.\n")
	}
	return b.String()
}

func (s *server) index(w http.ResponseWriter, r *http.Request) {
	if r.URL.Path != "/" {
		http.NotFound(w, r)
		return
	}
	data, err := webFS.ReadFile("web/index.html")
	if err != nil {
		http.Error(w, "index.html не найден", http.StatusInternalServerError)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write(data)
}

func (s *server) health(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"status":     "ok",
		"model":      s.cfg.model,
		"configured": s.cfg.apiKey != "",
	})
}

func (s *server) state(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"turns":          s.store.Get().Turns,
		"tools":          s.agent.Tools(),
		"mcps":           s.mcpInfo,
		"weatherFlags":   loadWeatherTestFlags(s.cfg.weatherFlagsPath),
		"filesystemRoot": s.cfg.fsRoot,
		"model":          s.cfg.model,
		"configured":     s.cfg.apiKey != "",
	})
}

func (s *server) mcpStatus(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{"mcps": s.mcp.Statuses()})
}

func (s *server) getWeatherFlags(w http.ResponseWriter, r *http.Request) {
	writeJSON(w, http.StatusOK, loadWeatherTestFlags(s.cfg.weatherFlagsPath))
}

func (s *server) setWeatherFlags(w http.ResponseWriter, r *http.Request) {
	var flags WeatherTestFlags
	if err := decodeJSON(w, r, &flags); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}
	if err := saveWeatherTestFlags(s.cfg.weatherFlagsPath, flags); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, flags)
}

func (s *server) chat(w http.ResponseWriter, r *http.Request) {
	var body struct {
		Message string `json:"message"`
	}
	if err := decodeJSON(w, r, &body); err != nil {
		writeError(w, http.StatusBadRequest, err.Error())
		return
	}

	message := strings.TrimSpace(body.Message)
	if message == "" {
		writeError(w, http.StatusBadRequest, "сообщение пустое")
		return
	}
	if len([]rune(message)) > 4000 {
		writeError(w, http.StatusBadRequest, "сообщение слишком длинное (максимум 4000 символов)")
		return
	}

	s.chatMu.Lock()
	defer s.chatMu.Unlock()

	state := s.store.Get()
	ctx, cancel := context.WithTimeout(r.Context(), 7*time.Minute)
	defer cancel()

	result, err := s.agent.Run(ctx, state.History(), message)

	turn := Turn{
		ID:        newID(),
		User:      message,
		Reply:     result.Reply,
		Steps:     result.Steps,
		Usage:     result.Usage,
		LatencyMs: result.LatencyMs,
		Calls:     result.Calls,
		CreatedAt: time.Now(),
	}
	if err != nil {
		turn.Error = err.Error()
	}

	state.Turns = append(state.Turns, turn)
	if saveErr := s.store.Save(state); saveErr != nil {
		writeError(w, http.StatusInternalServerError, saveErr.Error())
		return
	}

	writeJSON(w, http.StatusOK, turn)
}

func (s *server) reset(w http.ResponseWriter, r *http.Request) {
	s.chatMu.Lock()
	defer s.chatMu.Unlock()

	if err := s.store.Reset(); err != nil {
		writeError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
}

func loadConfig() config {
	baseURL := strings.TrimRight(envOr("DEEPSEEK_BASE_URL", "https://api.deepseek.com"), "/")
	model := envOr("DEEPSEEK_MODEL", "deepseek-flash")
	keyFile := envOr("DEEPSEEK_API_KEY_FILE", "api_key.txt")
	port := envOr("PORT", "8090")
	fsRoot := envOr("MCP_FILESYSTEM_ROOT", filepath.Join("data", "reports"))
	fsPackage := envOr("MCP_FILESYSTEM_PACKAGE", "@modelcontextprotocol/server-filesystem")
	fsCommand := envOr("MCP_FILESYSTEM_COMMAND", defaultNpxCommand())
	fsEnabled := envBool("MCP_FILESYSTEM_ENABLED", true)
	weatherFlagsPath := envOr("WEATHER_FLAGS_FILE", filepath.Join("data", "weather", "flags.json"))
	startSeconds := envInt("MCP_START_TIMEOUT_SECONDS", 180)
	if startSeconds < 10 {
		startSeconds = 10
	}

	return config{
		baseURL:          baseURL,
		model:            model,
		keyFile:          keyFile,
		apiKey:           readSecret(keyFile, "sk-your-key-here"),
		addr:             ":" + port,
		fsEnabled:        fsEnabled,
		fsCommand:        fsCommand,
		fsPackage:        fsPackage,
		fsRoot:           fsRoot,
		weatherFlagsPath: weatherFlagsPath,
		mcpStartTimeout:  time.Duration(startSeconds) * time.Second,
	}
}

func fileExists(path string) bool {
	info, err := os.Stat(path)
	return err == nil && !info.IsDir()
}

func defaultNpxCommand() string {
	if runtime.GOOS == "windows" {
		for _, path := range []string{
			`C:\Program Files\nodejs\npx.cmd`,
			`C:\Program Files (x86)\nodejs\npx.cmd`,
		} {
			if _, err := os.Stat(path); err == nil {
				return path
			}
		}
	}
	return "npx"
}

func readSecret(path, placeholder string) string {
	data, err := os.ReadFile(path)
	if err != nil {
		return ""
	}
	value := unquote(strings.TrimSpace(strings.TrimPrefix(string(data), "\ufeff")))
	if value == placeholder {
		return ""
	}
	return value
}

func envOr(key, fallback string) string {
	if value := strings.TrimSpace(os.Getenv(key)); value != "" {
		return value
	}
	return fallback
}

func envBool(key string, fallback bool) bool {
	value := strings.TrimSpace(os.Getenv(key))
	if value == "" {
		return fallback
	}
	parsed, err := strconv.ParseBool(value)
	if err != nil {
		return fallback
	}
	return parsed
}

func envInt(key string, fallback int) int {
	value := strings.TrimSpace(os.Getenv(key))
	if value == "" {
		return fallback
	}
	parsed, err := strconv.Atoi(value)
	if err != nil {
		return fallback
	}
	return parsed
}

func decodeJSON(w http.ResponseWriter, r *http.Request, dst any) error {
	r.Body = http.MaxBytesReader(w, r.Body, 1<<20)
	if err := json.NewDecoder(r.Body).Decode(dst); err != nil {
		return fmt.Errorf("неверный JSON: %w", err)
	}
	return nil
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}

func logRequests(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		start := time.Now()
		next.ServeHTTP(w, r)
		log.Printf("%s %s %s", r.Method, r.URL.Path, time.Since(start).Round(time.Millisecond))
	})
}

func loadDotEnv(path string) error {
	f, err := os.Open(path)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return fmt.Errorf("файл %s не найден, используем переменные окружения", path)
		}
		return err
	}
	defer f.Close()

	scanner := bufio.NewScanner(f)
	for scanner.Scan() {
		line := strings.TrimSpace(strings.TrimPrefix(scanner.Text(), "\ufeff"))
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		key, value, ok := strings.Cut(line, "=")
		if !ok {
			continue
		}
		key = strings.TrimSpace(strings.TrimPrefix(key, "export "))
		value = unquote(strings.TrimSpace(value))
		if key == "" {
			continue
		}
		if _, exists := os.LookupEnv(key); !exists {
			_ = os.Setenv(key, value)
		}
	}
	return scanner.Err()
}

func unquote(v string) string {
	if len(v) >= 2 {
		if (v[0] == '"' && v[len(v)-1] == '"') || (v[0] == '\'' && v[len(v)-1] == '\'') {
			return v[1 : len(v)-1]
		}
	}
	return v
}
