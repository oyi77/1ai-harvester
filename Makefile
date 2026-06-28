.PHONY: build build-all clean test install

# Build for current platform
build:
	python build.py

# Build for all platforms (requires Docker for cross-compilation)
build-all:
	@echo "=== Linux x86_64 ==="
	python build.py
	@echo "=== Done. Cross-compile macOS/Windows from their native platforms. ==="

# Run tests
test:
	PYTHONPATH=. python -m pytest tests/ -v

# Install in dev mode
install:
	pip install -e ".[dev]"

# Clean build artifacts
clean:
	rm -rf dist/ build/ *.spec __pycache__/

# Show binary size
size:
	@ls -lh dist/harvester* 2>/dev/null || echo "No binary found. Run: make build"
