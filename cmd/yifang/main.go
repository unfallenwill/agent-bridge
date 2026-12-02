// Command yifang runs briefs on the mcode, codex, claude and qoder
// command line agents through one interface.
//
// It is a self contained Go binary: no Python or Node.js runtime is needed.
package main

import (
	"os"

	"github.com/unfallenwill/yifang/internal/agent"
	"github.com/unfallenwill/yifang/internal/cli"
	"github.com/unfallenwill/yifang/internal/config"
	"github.com/unfallenwill/yifang/internal/process"
	"github.com/unfallenwill/yifang/internal/run"
)

var version = "dev"

func main() {
	registry, err := agent.DefaultRegistry()
	if err != nil {
		panic(err)
	}
	store := config.NewFileStore(".", registry.RunnableNames(), run.EffortLevels)
	os.Exit(cli.Run(os.Args[1:], cli.Dependencies{
		Registry: registry,
		Store:    store,
		Runner:   process.NewRunner(),
		Version:  version,
		Stdout:   os.Stdout,
		Stderr:   os.Stderr,
	}))
}
