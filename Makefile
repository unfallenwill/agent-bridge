# Yifang build and install.
#
# The binary needs no runtime: no Python, no Node.js.

BINARY   := yifang
BIN_DIR  := bin
CMD      := ./cmd/yifang
GOOS     ?= $(shell go env GOOS)
EXE      := $(if $(filter windows,$(GOOS)),.exe,)
PREFIX   ?= /usr/local
BINDIR   ?= $(PREFIX)/bin

# Supported platforms: GOOS/GOARCH pairs that can be cross-compiled.
PLATFORMS := linux/amd64 linux/arm64 darwin/amd64 darwin/arm64 windows/amd64 windows/arm64

.PHONY: all build build-all install uninstall test fmt vet clean help

all: build

## build: compile the executable for the current platform into bin/
build:
	@mkdir -p $(BIN_DIR)
	go build -trimpath -ldflags "-s -w" -o $(BIN_DIR)/$(BINARY)$(EXE) $(CMD)
	@echo "built $(BIN_DIR)/$(BINARY)$(EXE)"

## build-all: cross-compile one executable per supported platform into dist/
build-all:
	@mkdir -p dist
	@set -e; for platform in $(PLATFORMS); do \
		os=$${platform%/*}; arch=$${platform#*/}; suffix=; \
		if [ "$$os" = windows ]; then suffix=.exe; fi; \
		echo "building $$os/$$arch"; \
		GOOS=$$os GOARCH=$$arch go build -trimpath -ldflags "-s -w" \
			-o dist/$(BINARY)-$$os-$$arch$$suffix $(CMD); \
	done
	@echo "binaries are in dist/"

## install: install the executable into $(BINDIR)
install: build
	install -d $(BINDIR)
	install -m 0755 $(BIN_DIR)/$(BINARY)$(EXE) $(BINDIR)/$(BINARY)$(EXE)
	@echo "installed $(BINDIR)/$(BINARY)$(EXE)"

## uninstall: remove the installed executable
uninstall:
	rm -f $(BINDIR)/$(BINARY)$(EXE)

## test: run the Go test suite
test:
	go test ./...

## fmt: format the Go sources
fmt:
	go fmt ./...

## vet: run the Go vet checks
vet:
	go vet ./...

## clean: remove build output
clean:
	rm -rf $(BIN_DIR) dist

## help: list the available targets
help:
	@grep -E '^## ' $(MAKEFILE_LIST) | sed 's/^## /  /'
