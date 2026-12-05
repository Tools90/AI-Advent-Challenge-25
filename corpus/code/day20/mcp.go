package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"runtime"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type MCPServerConfig struct {
	Name    string
	Command string
	Args    []string
	Env     []string
	Dir     string
}

type MCPStatus struct {
	Name   string   `json:"name"`
	Status string   `json:"status"`
	Tools  []string `json:"tools"`
	Error  string   `json:"error,omitempty"`
}

type mcpConnection struct {
	name   string
	config MCPServerConfig
	client *mcp.ClientSession
	tools  []*mcp.Tool
	err    error
	cancel context.CancelFunc
}

type mcpRoute struct {
	server string
	tool   string
	conn   *mcpConnection
}

type MCPManager struct {
	mu           sync.RWMutex
	configs      []MCPServerConfig
	conns        map[string]*mcpConnection
	routes       map[string]mcpRoute
	startTimeout time.Duration
}

func NewMCPManager(configs []MCPServerConfig, startTimeout ...time.Duration) *MCPManager {
	timeout := 90 * time.Second
	if len(startTimeout) > 0 && startTimeout[0] > 0 {
		timeout = startTimeout[0]
	}
	return &MCPManager{
		configs:      configs,
		conns:        map[string]*mcpConnection{},
		routes:       map[string]mcpRoute{},
		startTimeout: timeout,
	}
}

func (m *MCPManager) Start(ctx context.Context) {
	var wg sync.WaitGroup
	for _, cfg := range m.configs {
		cfg := cfg
		wg.Add(1)
		go func() {
			defer wg.Done()
			m.startOne(ctx, cfg)
		}()
	}
	wg.Wait()
}

func (m *MCPManager) startOne(ctx context.Context, cfg MCPServerConfig) {
	connCtx, cancel := context.WithCancel(ctx)
	conn := &mcpConnection{name: cfg.Name, config: cfg, cancel: cancel}
	finished := make(chan struct{})
	defer close(finished)
	go func() {
		timer := time.NewTimer(m.startTimeout)
		defer timer.Stop()
		select {
		case <-timer.C:
			cancel()
		case <-finished:
		}
	}()

	client := mcp.NewClient(&mcp.Implementation{Name: "day20-orchestrator", Version: "1.0.0"}, nil)
	session, err := client.Connect(connCtx, &mcp.CommandTransport{Command: buildCommand(connCtx, cfg)}, nil)
	if err != nil {
		conn.err = fmt.Errorf("MCP server %q unavailable: %w", cfg.Name, err)
		cancel()
		m.mu.Lock()
		m.conns[cfg.Name] = conn
		m.mu.Unlock()
		return
	}

	toolsResult, err := session.ListTools(connCtx, &mcp.ListToolsParams{})
	if err != nil {
		_ = session.Close()
		cancel()
		conn.err = fmt.Errorf("MCP server %q tools/list failed: %w", cfg.Name, err)
		m.mu.Lock()
		m.conns[cfg.Name] = conn
		m.mu.Unlock()
		return
	}

	conn.client = session
	conn.tools = toolsResult.Tools
	m.mu.Lock()
	m.conns[cfg.Name] = conn
	m.mu.Unlock()
}

func buildCommand(ctx context.Context, cfg MCPServerConfig) *exec.Cmd {
	var cmd *exec.Cmd
	ext := strings.ToLower(filepathExt(cfg.Command))
	if runtime.GOOS == "windows" && (ext == ".cmd" || ext == ".bat") {
		args := append([]string{"/c", cfg.Command}, cfg.Args...)
		cmd = exec.CommandContext(ctx, "cmd", args...)
	} else {
		cmd = exec.CommandContext(ctx, cfg.Command, cfg.Args...)
	}
	cmd.Dir = cfg.Dir
	if len(cfg.Env) > 0 {
		cmd.Env = append(os.Environ(), cfg.Env...)
	}
	return cmd
}

func filepathExt(path string) string {
	index := strings.LastIndexAny(path, `/\`)
	if index >= 0 {
		path = path[index+1:]
	}
	dot := strings.LastIndex(path, ".")
	if dot < 0 {
		return ""
	}
	return path[dot:]
}

func (m *MCPManager) AddTools(tools map[string]Tool) {
	m.mu.Lock()
	defer m.mu.Unlock()

	names := make([]string, 0, len(m.conns))
	for name := range m.conns {
		names = append(names, name)
	}
	sort.Strings(names)

	for _, serverName := range names {
		conn := m.conns[serverName]
		if conn == nil || conn.err != nil || conn.client == nil {
			continue
		}

		serverTools := append([]*mcp.Tool{}, conn.tools...)
		sort.Slice(serverTools, func(i, j int) bool { return serverTools[i].Name < serverTools[j].Name })
		for _, mcpTool := range serverTools {
			exposed := uniqueToolName(m.routes, serverName, mcpTool.Name)
			route := mcpRoute{server: serverName, tool: mcpTool.Name, conn: conn}
			m.routes[exposed] = route
			tools[exposed] = Tool{
				Schema: ToolSchema{
					Type: "function",
					Function: ToolFunction{
						Name:        exposed,
						Description: "[" + serverName + "] " + mcpTool.Description,
						Parameters:  schemaMap(mcpTool.InputSchema),
					},
				},
				Run: func(ctx context.Context, raw json.RawMessage) (any, error) {
					args := map[string]any{}
					if len(raw) > 0 && string(raw) != "null" {
						if err := json.Unmarshal(raw, &args); err != nil {
							return nil, fmt.Errorf("MCP arguments for %s: %w", exposed, err)
						}
					}
					return m.callRoute(ctx, exposed, args)
				},
			}
		}
	}
}

func uniqueToolName(routes map[string]mcpRoute, server, tool string) string {
	base := sanitizeToolName(server) + "__" + sanitizeToolName(tool)
	if len(base) > 64 {
		base = strings.TrimRight(base[:64], "_")
	}
	name := base
	for i := 2; ; i++ {
		if _, exists := routes[name]; !exists {
			return name
		}
		name = fmt.Sprintf("%s_%d", base, i)
	}
}

func sanitizeToolName(value string) string {
	var b strings.Builder
	for _, r := range value {
		switch {
		case r >= 'a' && r <= 'z', r >= 'A' && r <= 'Z', r >= '0' && r <= '9', r == '_', r == '-':
			b.WriteRune(r)
		default:
			b.WriteByte('_')
		}
	}
	out := strings.Trim(b.String(), "_")
	if out == "" {
		return "tool"
	}
	if len(out) > 48 {
		out = out[:48]
	}
	return out
}

func (m *MCPManager) callRoute(ctx context.Context, exposed string, args map[string]any) (any, error) {
	m.mu.RLock()
	route, ok := m.routes[exposed]
	m.mu.RUnlock()
	if !ok {
		return nil, fmt.Errorf("MCP tool %q is not registered", exposed)
	}
	if route.conn == nil || route.conn.client == nil {
		message := "connection is not established"
		if route.conn != nil && route.conn.err != nil {
			message = route.conn.err.Error()
		}
		return nil, fmt.Errorf("MCP server %q is unavailable: %s", route.server, message)
	}

	callCtx, cancel := context.WithTimeout(ctx, 90*time.Second)
	defer cancel()
	result, err := route.conn.client.CallTool(callCtx, &mcp.CallToolParams{Name: route.tool, Arguments: args})
	if err != nil {
		return nil, fmt.Errorf("MCP server %q call %q failed: %w", route.server, route.tool, err)
	}
	if result.IsError {
		return nil, fmt.Errorf("MCP server %q tool %q returned an error: %s", route.server, route.tool, toolContentText(result))
	}
	if result.StructuredContent != nil {
		return result.StructuredContent, nil
	}
	texts := make([]string, 0, len(result.Content))
	for _, content := range result.Content {
		if text, ok := content.(*mcp.TextContent); ok {
			texts = append(texts, text.Text)
		}
	}
	return map[string]any{"content": texts}, nil
}

func toolContentText(result *mcp.CallToolResult) string {
	texts := make([]string, 0, len(result.Content))
	for _, content := range result.Content {
		if text, ok := content.(*mcp.TextContent); ok {
			texts = append(texts, text.Text)
		}
	}
	if len(texts) == 0 {
		return "unknown error"
	}
	return strings.Join(texts, "\n")
}

func (m *MCPManager) Statuses() []MCPStatus {
	m.mu.RLock()
	defer m.mu.RUnlock()

	out := make([]MCPStatus, 0, len(m.conns))
	for _, conn := range m.conns {
		status := MCPStatus{Name: conn.name, Status: "connected", Tools: []string{}}
		if conn.err != nil || conn.client == nil {
			status.Status = "unavailable"
			if conn.err != nil {
				status.Error = conn.err.Error()
			}
		} else {
			for _, tool := range conn.tools {
				status.Tools = append(status.Tools, tool.Name)
			}
			sort.Strings(status.Tools)
		}
		out = append(out, status)
	}
	sort.Slice(out, func(i, j int) bool { return out[i].Name < out[j].Name })
	return out
}

func (m *MCPManager) UnavailableServers() []string {
	statuses := m.Statuses()
	out := make([]string, 0)
	for _, status := range statuses {
		if status.Status != "connected" {
			out = append(out, status.Name)
		}
	}
	return out
}

func (m *MCPManager) Close() {
	m.mu.Lock()
	defer m.mu.Unlock()
	for _, conn := range m.conns {
		if conn.cancel != nil {
			conn.cancel()
		}
		if conn.client != nil {
			_ = conn.client.Close()
		}
	}
}

func schemaMap(value any) map[string]any {
	if schema, ok := value.(map[string]any); ok {
		return schema
	}
	data, err := json.Marshal(value)
	if err == nil {
		var schema map[string]any
		if json.Unmarshal(data, &schema) == nil && schema != nil {
			return schema
		}
	}
	return map[string]any{"type": "object", "properties": map[string]any{}}
}

func (m *MCPManager) CallDirect(ctx context.Context, exposed string, args map[string]any) (any, error) {
	if ctx == nil {
		ctx = context.Background()
	}
	return m.callRoute(ctx, exposed, args)
}

func errorString(err error) string {
	if err == nil {
		return ""
	}
	return err.Error()
}
