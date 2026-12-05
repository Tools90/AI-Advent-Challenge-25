package main

import (
	"context"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"path/filepath"
	"strings"
	"time"

	"github.com/modelcontextprotocol/go-sdk/mcp"
)

type WeatherArgs struct {
	City string `json:"city" jsonschema:"город, например Москва или Moscow"`
}

type WeatherResult struct {
	City         string  `json:"city"`
	Country      string  `json:"country"`
	TemperatureC float64 `json:"temperatureC"`
	Humidity     int     `json:"humidity"`
	WindKmh      float64 `json:"windKmh"`
	Condition    string  `json:"condition"`
	ObservedAt   string  `json:"observedAt"`
}

type PingResult struct {
	Server   string `json:"server"`
	Status   string `json:"status"`
	UnixTime int64  `json:"unixTime"`
}

var weatherHTTP = &http.Client{Timeout: 20 * time.Second}

func runWeatherMCPServer() {
	flagsPath := envOr("WEATHER_FLAGS_FILE", filepath.Join("data", "weather", "flags.json"))
	server := mcp.NewServer(&mcp.Implementation{Name: "weather", Version: "1.0.0"}, nil)
	mcp.AddTool(server, &mcp.Tool{
		Name:        "search_weather",
		Description: "Текущая погода в городе через Open-Meteo",
	}, searchWeatherTool(flagsPath))
	mcp.AddTool(server, &mcp.Tool{
		Name:        "ping",
		Description: "Проверка доступности weather MCP",
	}, pingWeatherTool(flagsPath))
	if err := server.Run(context.Background(), &mcp.StdioTransport{}); err != nil {
		log.Printf("weather MCP: %v", err)
	}
}

func searchWeatherTool(flagsPath string) func(context.Context, *mcp.CallToolRequest, WeatherArgs) (*mcp.CallToolResult, WeatherResult, error) {
	return func(ctx context.Context, _ *mcp.CallToolRequest, args WeatherArgs) (*mcp.CallToolResult, WeatherResult, error) {
		if err := weatherTestFailure(flagsPath); err != nil {
			return nil, WeatherResult{}, err
		}
		city := strings.TrimSpace(args.City)
		if city == "" {
			return nil, WeatherResult{}, fmt.Errorf("city обязателен")
		}
		location, err := geocodeCity(ctx, city)
		if err != nil {
			return nil, WeatherResult{}, err
		}
		result, err := currentWeather(ctx, location)
		if err != nil {
			return nil, WeatherResult{}, err
		}
		return nil, result, nil
	}
}

func pingWeatherTool(flagsPath string) func(context.Context, *mcp.CallToolRequest, struct{}) (*mcp.CallToolResult, PingResult, error) {
	return func(context.Context, *mcp.CallToolRequest, struct{}) (*mcp.CallToolResult, PingResult, error) {
		if err := weatherTestFailure(flagsPath); err != nil {
			return nil, PingResult{}, err
		}
		return nil, PingResult{Server: "weather", Status: "ok", UnixTime: time.Now().Unix()}, nil
	}
}

type geoLocation struct {
	Name      string  `json:"name"`
	Country   string  `json:"country"`
	Latitude  float64 `json:"latitude"`
	Longitude float64 `json:"longitude"`
}

type geoResponse struct {
	Results []geoLocation `json:"results"`
}

func geocodeCity(ctx context.Context, city string) (geoLocation, error) {
	endpoint := "https://geocoding-api.open-meteo.com/v1/search?name=" + url.QueryEscape(city) + "&count=1&language=ru&format=json"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return geoLocation{}, err
	}
	resp, err := weatherHTTP.Do(req)
	if err != nil {
		return geoLocation{}, fmt.Errorf("Open-Meteo geocoding: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return geoLocation{}, fmt.Errorf("Open-Meteo geocoding: HTTP %d", resp.StatusCode)
	}
	var data geoResponse
	if err := json.NewDecoder(resp.Body).Decode(&data); err != nil {
		return geoLocation{}, fmt.Errorf("Open-Meteo geocoding JSON: %w", err)
	}
	if len(data.Results) == 0 {
		return geoLocation{}, fmt.Errorf("город %q не найден", city)
	}
	return data.Results[0], nil
}

type forecastResponse struct {
	Current struct {
		Time        string  `json:"time"`
		Temperature float64 `json:"temperature_2m"`
		Humidity    int     `json:"relative_humidity_2m"`
		WindSpeed   float64 `json:"wind_speed_10m"`
		WeatherCode int     `json:"weather_code"`
	} `json:"current"`
}

func currentWeather(ctx context.Context, location geoLocation) (WeatherResult, error) {
	endpoint := fmt.Sprintf(
		"https://api.open-meteo.com/v1/forecast?latitude=%.4f&longitude=%.4f&current=temperature_2m,relative_humidity_2m,wind_speed_10m,weather_code&timezone=auto",
		location.Latitude, location.Longitude,
	)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return WeatherResult{}, err
	}
	resp, err := weatherHTTP.Do(req)
	if err != nil {
		return WeatherResult{}, fmt.Errorf("Open-Meteo forecast: %w", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return WeatherResult{}, fmt.Errorf("Open-Meteo forecast: HTTP %d", resp.StatusCode)
	}
	var data forecastResponse
	if err := json.NewDecoder(resp.Body).Decode(&data); err != nil {
		return WeatherResult{}, fmt.Errorf("Open-Meteo forecast JSON: %w", err)
	}
	return WeatherResult{
		City:         location.Name,
		Country:      location.Country,
		TemperatureC: data.Current.Temperature,
		Humidity:     data.Current.Humidity,
		WindKmh:      data.Current.WindSpeed,
		Condition:    weatherCondition(data.Current.WeatherCode),
		ObservedAt:   data.Current.Time,
	}, nil
}

func weatherCondition(code int) string {
	switch {
	case code == 0:
		return "ясно"
	case code == 1:
		return "преимущественно ясно"
	case code == 2:
		return "переменная облачность"
	case code == 3:
		return "облачно"
	case code == 45 || code == 48:
		return "туман"
	case code >= 51 && code <= 57:
		return "морось"
	case code >= 61 && code <= 67:
		return "дождь"
	case code >= 71 && code <= 77:
		return "снег"
	case code >= 80 && code <= 82:
		return "ливень"
	case code >= 85 && code <= 86:
		return "снегопад"
	case code >= 95:
		return "гроза"
	default:
		return fmt.Sprintf("код погоды %d", code)
	}
}
