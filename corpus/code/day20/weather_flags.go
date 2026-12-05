package main

import (
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
)

type WeatherTestFlags struct {
	ErrorWeather bool `json:"errorWeather"`
}

func loadWeatherTestFlags(path string) WeatherTestFlags {
	data, err := os.ReadFile(path)
	if err != nil {
		return WeatherTestFlags{}
	}
	var flags WeatherTestFlags
	if err := json.Unmarshal(data, &flags); err != nil {
		return WeatherTestFlags{}
	}
	return flags
}

func saveWeatherTestFlags(path string, flags WeatherTestFlags) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	data, err := json.MarshalIndent(flags, "", "  ")
	if err != nil {
		return err
	}
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, data, 0o600); err != nil {
		return err
	}
	if err := os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
		_ = os.Remove(tmp)
		return err
	}
	return os.Rename(tmp, path)
}

func weatherTestFailure(path string) error {
	if loadWeatherTestFlags(path).ErrorWeather {
		return errors.New("weather MCP недоступен: включена тестовая ошибка weather")
	}
	return nil
}
