package config

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

const (
	dirName  = ".yifang"
	fileName = "config.json"
)

// Config is the persisted project configuration.
type Config struct {
	Agent  string `json:"agent"`
	Effort string `json:"effort"`
}

// ValidationError reports one or more reasons a config is unusable.
type ValidationError struct {
	Messages []string
}

func (e *ValidationError) Error() string {
	return strings.Join(e.Messages, "; ")
}

// Messages returns the individual validation messages.
func Messages(err error) []string {
	var validation *ValidationError
	if errors.As(err, &validation) {
		out := make([]string, len(validation.Messages))
		copy(out, validation.Messages)
		return out
	}
	if err == nil {
		return nil
	}
	return []string{err.Error()}
}

// Store loads and saves the project configuration.
type Store interface {
	Path() string
	Load() (Config, error)
	Save(Config) error
}

// FileStore stores config as JSON under <Dir>/.yifang/config.json.
type FileStore struct {
	Dir            string
	AllowedAgents  []string
	AllowedEfforts []string
}

// NewFileStore creates a file-backed store for one project directory.
func NewFileStore(dir string, agents, efforts []string) *FileStore {
	if dir == "" {
		dir, _ = os.Getwd()
	}
	if absolute, err := filepath.Abs(dir); err == nil {
		dir = absolute
	}
	return &FileStore{
		Dir:            dir,
		AllowedAgents:  append([]string(nil), agents...),
		AllowedEfforts: append([]string(nil), efforts...),
	}
}

// Path returns the absolute config path when Dir is absolute.
func (s *FileStore) Path() string {
	dir := s.Dir
	if dir == "" {
		dir, _ = os.Getwd()
	}
	if absolute, err := filepath.Abs(dir); err == nil {
		dir = absolute
	}
	return filepath.Join(dir, dirName, fileName)
}

// Load reads and validates the config file.
func (s *FileStore) Load() (Config, error) {
	path := s.Path()
	raw, err := os.ReadFile(path)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return Config{}, &ValidationError{Messages: []string{"config file not found: " + path}}
		}
		return Config{}, &ValidationError{Messages: []string{"cannot read config file: " + err.Error()}}
	}

	var value any
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	if err := decoder.Decode(&value); err != nil {
		return Config{}, &ValidationError{Messages: []string{"invalid JSON in config file: " + err.Error()}}
	}
	var trailing any
	if err := decoder.Decode(&trailing); err != io.EOF {
		if err == nil {
			err = errors.New("unexpected data after JSON value")
		}
		return Config{}, &ValidationError{Messages: []string{"invalid JSON in config file: " + err.Error()}}
	}

	object, ok := value.(map[string]any)
	if !ok {
		return Config{}, &ValidationError{Messages: []string{"config file must contain a JSON object"}}
	}

	var messages []string
	for _, field := range []string{"agent", "effort"} {
		if _, present := object[field]; !present {
			messages = append(messages, "missing field '"+field+"' in config file")
		}
	}
	if value, present := object["agent"]; present {
		if text, ok := value.(string); !ok || !contains(s.AllowedAgents, text) {
			messages = append(messages, "invalid agent value "+repr(value)+
				"; expected one of "+strings.Join(s.AllowedAgents, ", "))
		}
	}
	if value, present := object["effort"]; present {
		if text, ok := value.(string); !ok || !contains(s.AllowedEfforts, text) {
			messages = append(messages, "invalid effort value "+repr(value)+
				"; expected one of "+strings.Join(s.AllowedEfforts, ", "))
		}
	}
	if len(messages) > 0 {
		return Config{}, &ValidationError{Messages: messages}
	}
	return Config{Agent: object["agent"].(string), Effort: object["effort"].(string)}, nil
}

// Save validates and atomically writes the config file.
func (s *FileStore) Save(cfg Config) error {
	if err := s.validate(cfg); err != nil {
		return err
	}
	path := s.Path()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return fmt.Errorf("create config directory: %w", err)
	}
	raw, err := json.MarshalIndent(cfg, "", "  ")
	if err != nil {
		return fmt.Errorf("encode config: %w", err)
	}
	raw = append(raw, '\n')
	temp, err := os.CreateTemp(filepath.Dir(path), ".config.*.tmp")
	if err != nil {
		return fmt.Errorf("create temporary config: %w", err)
	}
	tempPath := temp.Name()
	defer os.Remove(tempPath)
	if err := temp.Chmod(0o644); err != nil {
		temp.Close()
		return fmt.Errorf("set config permissions: %w", err)
	}
	if _, err := temp.Write(raw); err != nil {
		temp.Close()
		return fmt.Errorf("write config: %w", err)
	}
	if err := temp.Sync(); err != nil {
		temp.Close()
		return fmt.Errorf("sync config: %w", err)
	}
	if err := temp.Close(); err != nil {
		return fmt.Errorf("close config: %w", err)
	}
	if err := os.Rename(tempPath, path); err != nil {
		return fmt.Errorf("replace config: %w", err)
	}
	return nil
}

func (s *FileStore) validate(cfg Config) error {
	var messages []string
	if !contains(s.AllowedAgents, cfg.Agent) {
		messages = append(messages, "invalid agent value "+repr(cfg.Agent)+
			"; expected one of "+strings.Join(s.AllowedAgents, ", "))
	}
	if !contains(s.AllowedEfforts, cfg.Effort) {
		messages = append(messages, "invalid effort value "+repr(cfg.Effort)+
			"; expected one of "+strings.Join(s.AllowedEfforts, ", "))
	}
	if len(messages) > 0 {
		return &ValidationError{Messages: messages}
	}
	return nil
}

func contains(values []string, target string) bool {
	for _, value := range values {
		if value == target {
			return true
		}
	}
	return false
}

func repr(value any) string {
	switch typed := value.(type) {
	case string:
		return "'" + typed + "'"
	case nil:
		return "None"
	default:
		return fmt.Sprint(value)
	}
}
