# obsbot-tiny2 Makefile

.PHONY: all setup lint test test-cov docs-cli docs-serve docs-build clean build build-python check-plugin update-plugin publish publish-python publish-test publish-dry-run sync-version help

all: help

# Install all packages and all extras (uv makes .venv)
setup:
	uv sync --all-packages --all-extras

# Lint and compile-check the Python sources
lint:
	uv run ruff check .
	uv run python -m compileall -q src packages/obsbot-tiny2-mcp/src plugin scripts tests

# Run pytest
test:
	uv run pytest -v

# Run pytest with coverage
test-cov:
	uv run --with pytest-cov pytest -v --cov=obsbot_tiny2 --cov=obsbot_tiny2_mcp --cov-report=term-missing

# Generate docs/content/reference/cli.md from the argparse parsers.
# The Python version is fixed because the --help layout of argparse changes between versions.
# CI uses the same version.
docs-cli:
	uv run --no-project --python 3.13 python scripts/gen_cli_docs.py

# Preview the docs site (Hugo 0.158 or later and Go are necessary). See docs/README.md.
docs-serve:
	cd docs && hugo server

# Build the docs site as CI does, then check its links and anchors.
docs-build:
	cd docs && hugo --cleanDestinationDir --minify --printPathWarnings --panicOnWarning
	uv run --no-project --python 3.13 python scripts/check-docs-links.py docs/public --hugo-config docs/hugo.toml --published-urls docs/published-urls.txt

# Remove the build files
clean:
	rm -rf build/ dist/ src/*.egg-info/ packages/*/build/ packages/*/src/*.egg-info/ .coverage
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete

# Build a wheel and an sdist for each package
build: build-python

build-python:
	./scripts/build-python.sh

# Publish to PyPI (the release workflow is the usual way)
publish: publish-python

publish-python:
	./scripts/publish-python.sh

# Publish to TestPyPI
publish-test:
	./scripts/publish-python.sh --test

# Examine dist/ without an upload
publish-dry-run:
	./scripts/publish-python.sh --dry-run

# Set the version. Usage: make sync-version VERSION=0.2.0
sync-version:
	@test -n "$(VERSION)" || (echo "Usage: make sync-version VERSION=x.y.z" && exit 1)
	./scripts/sync-version.sh $(VERSION)

# Start the server of the Claude Code plugin from its lock file
check-plugin:
	./scripts/check-plugin.sh

# Set the released version that the plugin runs. Usage: make update-plugin VERSION=0.1.0
update-plugin:
	@test -n "$(VERSION)" || (echo "Usage: make update-plugin VERSION=x.y.z" && exit 1)
	./scripts/update-plugin.sh $(VERSION)

help:
	@echo "obsbot-tiny2 Makefile"
	@echo ""
	@echo "Setup and checks:"
	@echo "  setup            Install all packages and extras"
	@echo "  lint             Lint and compile-check the Python sources"
	@echo "  test             Run pytest"
	@echo "  test-cov         Run pytest with coverage"
	@echo "  clean            Remove the build files"
	@echo ""
	@echo "Docs:"
	@echo "  docs-cli         Generate the command reference from the CLI parsers"
	@echo "  docs-serve       Preview the docs site (Hugo and Go)"
	@echo "  docs-build       Build the docs site and check its links"
	@echo ""
	@echo "Build and publish:"
	@echo "  build            Build both packages into dist/"
	@echo "  publish          Upload dist/ to PyPI"
	@echo "  publish-test     Upload dist/ to TestPyPI"
	@echo "  publish-dry-run  Examine dist/ without an upload"
	@echo ""
	@echo "Version:"
	@echo "  sync-version VERSION=x.y.z   Set the version of both packages"
	@echo "  check-plugin                 Start the server of the plugin from its lock file"
	@echo "  update-plugin VERSION=x.y.z  Set the released version that the plugin runs"
