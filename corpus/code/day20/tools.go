package main

import (
	"context"
	"encoding/json"
)

type ToolSchema struct {
	Type     string       `json:"type"`
	Function ToolFunction `json:"function"`
}

type ToolFunction struct {
	Name        string         `json:"name"`
	Description string         `json:"description"`
	Parameters  map[string]any `json:"parameters"`
}

type Tool struct {
	Schema ToolSchema
	Run    func(ctx context.Context, args json.RawMessage) (any, error)
}
