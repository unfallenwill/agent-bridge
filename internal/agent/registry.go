package agent

import "fmt"

// Registry is an ordered, immutable collection of agent adapters.
type Registry struct {
	adapters []Adapter
	byName   map[string]Adapter
}

// NewRegistry builds a registry from adapters in display order.
func NewRegistry(adapters ...Adapter) (*Registry, error) {
	registry := &Registry{byName: make(map[string]Adapter, len(adapters))}
	for _, adapter := range adapters {
		if adapter == nil {
			return nil, fmt.Errorf("nil agent adapter")
		}
		name := adapter.Name()
		if name == "" {
			return nil, fmt.Errorf("agent adapter has empty name")
		}
		if _, exists := registry.byName[name]; exists {
			return nil, fmt.Errorf("duplicate agent adapter %q", name)
		}
		registry.adapters = append(registry.adapters, adapter)
		registry.byName[name] = adapter
	}
	return registry, nil
}

// DefaultRegistry builds the built-in registry.
func DefaultRegistry() (*Registry, error) {
	return NewRegistry(DefaultAdapters()...)
}

// All returns adapters in registry order.
func (r *Registry) All() []Adapter {
	out := make([]Adapter, len(r.adapters))
	copy(out, r.adapters)
	return out
}

// Lookup returns one adapter by name.
func (r *Registry) Lookup(name string) (Adapter, bool) {
	adapter, ok := r.byName[name]
	return adapter, ok
}

// Runnable returns an executable adapter by name.
func (r *Registry) Runnable(name string) (ExecutableAdapter, bool) {
	adapter, ok := r.byName[name]
	if !ok {
		return nil, false
	}
	executable, ok := adapter.(ExecutableAdapter)
	return executable, ok && executable.Runnable()
}

// RunnableNames returns executable agent names in display order.
func (r *Registry) RunnableNames() []string {
	names := make([]string, 0, len(r.adapters))
	for _, adapter := range r.adapters {
		if adapter.Runnable() {
			names = append(names, adapter.Name())
		}
	}
	return names
}

// Names returns every discovered agent name in display order.
func (r *Registry) Names() []string {
	names := make([]string, 0, len(r.adapters))
	for _, adapter := range r.adapters {
		names = append(names, adapter.Name())
	}
	return names
}
