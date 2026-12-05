package main

import (
	"context"
	"fmt"
	"log"
	"math"
	"strings"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type BudgetArgs struct {
	Days        int     `json:"days" jsonschema:"количество дней поездки"`
	DailyBudget float64 `json:"dailyBudget" jsonschema:"бюджет на один день в рублях"`
}

type BudgetResult struct {
	Days           int     `json:"days"`
	DailyBudgetRUB float64 `json:"dailyBudgetRUB"`
	TotalRUB       float64 `json:"totalRUB"`
}

type ConvertArgs struct {
	Amount float64 `json:"amount" jsonschema:"сумма"`
	From   string  `json:"from" jsonschema:"валюта: RUB, USD, EUR или CNY"`
	To     string  `json:"to" jsonschema:"валюта: RUB, USD, EUR или CNY"`
}

type ConvertResult struct {
	Amount float64 `json:"amount"`
	From   string  `json:"from"`
	To     string  `json:"to"`
	Rate   float64 `json:"rate"`
	Result float64 `json:"result"`
}

var currencyRates = map[string]float64{
	"RUB": 1,
	"USD": 92.5,
	"EUR": 100,
	"CNY": 12.8,
}

func runFinanceMCPServer() {
	server := mcp.NewServer(&mcp.Implementation{Name: "finance", Version: "1.0.0"}, nil)
	mcp.AddTool(server, &mcp.Tool{
		Name:        "calculate_trip_budget",
		Description: "Считает общий бюджет поездки в рублях по дням и дневному лимиту",
	}, calculateTripBudgetTool)
	mcp.AddTool(server, &mcp.Tool{
		Name:        "convert_currency",
		Description: "Конвертирует сумму между RUB, USD, EUR и CNY по фиксированному курсу",
	}, convertCurrencyTool)
	mcp.AddTool(server, &mcp.Tool{
		Name:        "ping",
		Description: "Проверка доступности finance MCP",
	}, pingFinanceTool)
	if err := server.Run(context.Background(), &mcp.StdioTransport{}); err != nil {
		log.Printf("finance MCP: %v", err)
	}
}

func calculateTripBudgetTool(_ context.Context, _ *mcp.CallToolRequest, args BudgetArgs) (*mcp.CallToolResult, BudgetResult, error) {
	if args.Days <= 0 {
		return nil, BudgetResult{}, fmt.Errorf("days должен быть больше нуля")
	}
	if args.DailyBudget < 0 {
		return nil, BudgetResult{}, fmt.Errorf("dailyBudget не может быть отрицательным")
	}
	total := math.Round(float64(args.Days)*args.DailyBudget*100) / 100
	return nil, BudgetResult{
		Days:           args.Days,
		DailyBudgetRUB: args.DailyBudget,
		TotalRUB:       total,
	}, nil
}

func convertCurrencyTool(_ context.Context, _ *mcp.CallToolRequest, args ConvertArgs) (*mcp.CallToolResult, ConvertResult, error) {
	from := strings.ToUpper(strings.TrimSpace(args.From))
	to := strings.ToUpper(strings.TrimSpace(args.To))
	fromRate, ok := currencyRates[from]
	if !ok {
		return nil, ConvertResult{}, fmt.Errorf("неизвестная валюта %q", args.From)
	}
	toRate, ok := currencyRates[to]
	if !ok {
		return nil, ConvertResult{}, fmt.Errorf("неизвестная валюта %q", args.To)
	}
	if args.Amount < 0 {
		return nil, ConvertResult{}, fmt.Errorf("amount не может быть отрицательным")
	}
	rate := fromRate / toRate
	result := math.Round(args.Amount*rate*100) / 100
	return nil, ConvertResult{
		Amount: args.Amount,
		From:   from,
		To:     to,
		Rate:   rate,
		Result: result,
	}, nil
}

func pingFinanceTool(context.Context, *mcp.CallToolRequest, struct{}) (*mcp.CallToolResult, PingResult, error) {
	return nil, PingResult{Server: "finance", Status: "ok", UnixTime: time.Now().Unix()}, nil
}
