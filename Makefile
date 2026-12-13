.PHONY: help setup dev test build clean

PYTHON := .venv/bin/python
PIP := .venv/bin/pip
PYTEST := .venv/bin/pytest
UVICORN := .venv/bin/uvicorn

help:
	@echo "HirePilot Local AI — Available Targets:"
	@echo "  make setup   - Create .venv, install Python packages & frontend dependencies"
	@echo "  make dev     - Launch backend (127.0.0.1:8000) and frontend (Vite)"
	@echo "  make test    - Run pytest test suites & extension syntax checks"
	@echo "  make build   - Build frontend production bundle"
	@echo "  make clean   - Remove caches and build artifacts (preserves .venv and backend/data)"

setup:
	python3 -m venv .venv
	$(PIP) install --upgrade pip fastapi "uvicorn[standard]" sqlalchemy pydantic python-multipart httpx beautifulsoup4 pypdf python-docx fpdf2 jinja2 pytest pytest-asyncio playwright
	npm --prefix frontend install

dev:
	./start.sh

test:
	$(PYTEST) backend/tests ai_engine/tests -v
	node --check extension/popup.js
	node --check extension/content.js
	node --check extension/background.js

build:
	npm --prefix frontend run build

clean:
	rm -rf .pytest_cache backend/__pycache__ ai_engine/__pycache__ frontend/dist
