package main

import (
	"context"
	"path/filepath"
	"strings"
	"testing"
)

func TestTripBudgetAndCurrencyFlow(t *testing.T) {
	_, budget, err := calculateTripBudgetTool(context.Background(), nil, BudgetArgs{Days: 3, DailyBudget: 8000})
	if err != nil {
		t.Fatal(err)
	}
	if budget.TotalRUB != 24000 {
		t.Fatalf("budget = %v, want 24000", budget.TotalRUB)
	}

	_, converted, err := convertCurrencyTool(context.Background(), nil, ConvertArgs{
		Amount: budget.TotalRUB,
		From:   "RUB",
		To:     "USD",
	})
	if err != nil {
		t.Fatal(err)
	}
	if converted.Result != 259.46 {
		t.Fatalf("converted = %v, want 259.46", converted.Result)
	}
}

func TestFinanceRejectsInvalidInput(t *testing.T) {
	_, _, err := calculateTripBudgetTool(context.Background(), nil, BudgetArgs{Days: 0, DailyBudget: 100})
	if err == nil || !strings.Contains(err.Error(), "days") {
		t.Fatalf("expected days error, got %v", err)
	}

	_, _, err = convertCurrencyTool(context.Background(), nil, ConvertArgs{Amount: 10, From: "GBP", To: "RUB"})
	if err == nil || !strings.Contains(err.Error(), "GBP") {
		t.Fatalf("expected currency error, got %v", err)
	}
}

func TestWeatherErrorFlagFailsWeatherToolsOnly(t *testing.T) {
	path := filepath.Join(t.TempDir(), "flags.json")
	if err := saveWeatherTestFlags(path, WeatherTestFlags{ErrorWeather: true}); err != nil {
		t.Fatal(err)
	}

	_, _, err := searchWeatherTool(path)(context.Background(), nil, WeatherArgs{City: "Москва"})
	if err == nil || !strings.Contains(err.Error(), "weather MCP недоступен") {
		t.Fatalf("search_weather must fail: %v", err)
	}
	_, _, err = pingWeatherTool(path)(context.Background(), nil, struct{}{})
	if err == nil || !strings.Contains(err.Error(), "weather MCP недоступен") {
		t.Fatalf("weather ping must fail: %v", err)
	}

	_, financePing, err := pingFinanceTool(context.Background(), nil, struct{}{})
	if err != nil || financePing.Server != "finance" {
		t.Fatalf("finance must stay healthy: %+v %v", financePing, err)
	}
}

func TestDuplicatePingToolsReportOwnServer(t *testing.T) {
	_, weatherPing, err := pingWeatherTool("")(context.Background(), nil, struct{}{})
	if err != nil {
		t.Fatal(err)
	}
	_, financePing, err := pingFinanceTool(context.Background(), nil, struct{}{})
	if err != nil {
		t.Fatal(err)
	}
	if weatherPing.Server != "weather" || financePing.Server != "finance" {
		t.Fatalf("ping routed to wrong server: weather=%q finance=%q", weatherPing.Server, financePing.Server)
	}
}
