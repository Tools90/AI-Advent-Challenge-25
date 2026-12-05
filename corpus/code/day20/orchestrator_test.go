package main

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

func TestToolNamesAreNamespacedAndRouteDuplicates(t *testing.T) {
	routes := map[string]mcpRoute{"weather__ping": {server: "weather", tool: "ping"}}

	if got := uniqueToolName(routes, "finance", "ping"); got != "finance__ping" {
		t.Fatalf("duplicate tool from another server: got %q", got)
	}
	if got := uniqueToolName(routes, "weather", "ping"); got != "weather__ping_2" {
		t.Fatalf("same server/tool collision: got %q", got)
	}
	if got := uniqueToolName(routes, "my server", "write file"); got != "my_server__write_file" {
		t.Fatalf("invalid characters must be sanitized: got %q", got)
	}
}

func TestUnavailableServerReturnsErrorInsteadOfResult(t *testing.T) {
	manager := NewMCPManager(nil)
	conn := &mcpConnection{name: "filesystem", err: errors.New("process exited")}
	manager.conns["filesystem"] = conn
	manager.routes["filesystem__write_file"] = mcpRoute{
		server: "filesystem",
		tool:   "write_file",
		conn:   conn,
	}

	_, err := manager.CallDirect(context.Background(), "filesystem__write_file", map[string]any{})
	if err == nil {
		t.Fatal("expected an error")
	}
	if !strings.Contains(err.Error(), "unavailable") || !strings.Contains(err.Error(), "process exited") {
		t.Fatalf("unexpected error: %v", err)
	}
}

func TestUnavailableServerIsNotRegistered(t *testing.T) {
	manager := NewMCPManager(nil)
	manager.conns["filesystem"] = &mcpConnection{
		name: "filesystem",
		err:  errors.New("connection closed"),
	}
	tools := map[string]Tool{}
	manager.AddTools(tools)
	if len(tools) != 0 {
		t.Fatalf("unavailable server must not add tools: %v", tools)
	}
}

func TestSystemPromptMentionsUnavailableFilesystem(t *testing.T) {
	prompt := buildSystemPrompt(config{fsEnabled: false, fsRoot: `C:\reports`, reportPathPrompt: `C:\reports\trip-report.md`}, nil)
	if !strings.Contains(prompt, "Недоступные MCP-серверы: filesystem") {
		t.Fatalf("unavailable filesystem missing from prompt: %s", prompt)
	}
	if !strings.Contains(prompt, "нельзя выдумывать") {
		t.Fatalf("no-fabrication rule missing from prompt: %s", prompt)
	}
}

func TestStatusesSeparateHealth(t *testing.T) {
	manager := NewMCPManager(nil)
	manager.conns["weather"] = &mcpConnection{name: "weather", client: &mcp.ClientSession{}}
	manager.conns["filesystem"] = &mcpConnection{name: "filesystem", err: errors.New("missing")}
	statuses := manager.Statuses()
	if len(statuses) != 2 {
		t.Fatalf("expected 2 statuses, got %d", len(statuses))
	}
	if statuses[0].Name != "filesystem" || statuses[0].Status != "unavailable" {
		t.Fatalf("unexpected first status: %+v", statuses[0])
	}
	if statuses[1].Name != "weather" || statuses[1].Status != "connected" {
		t.Fatalf("unexpected second status: %+v", statuses[1])
	}
}
