.PHONY: help install dev test lint type-check clean deploy

# Colors
COLOR_RESET := \033[0m
COLOR_GREEN := \033[32m
COLOR_BLUE := \033[34m

help:
	@echo "$(COLOR_GREEN)Trendcord - Monolith$(COLOR_RESET)"
	@echo ""
	@echo "$(COLOR_BLUE)Kurulum:$(COLOR_RESET)"
	@echo "  make install        - Python bagimliliklarini kur"
	@echo ""
	@echo "$(COLOR_BLUE)Gelistirme:$(COLOR_RESET)"
	@echo "  make dev            - Bot + web'i baslat"
	@echo "  make dev-web        - Sadece web'i baslat"
	@echo ""
	@echo "$(COLOR_BLUE)Test:$(COLOR_RESET)"
	@echo "  make test           - Tum testleri calistir"
	@echo ""
	@echo "$(COLOR_BLUE)Kalite:$(COLOR_RESET)"
	@echo "  make lint           - ruff lint"
	@echo "  make format         - ruff format"
	@echo "  make type-check     - mypy"
	@echo ""
	@echo "$(COLOR_BLUE)Temizlik:$(COLOR_RESET)"
	@echo "  make clean          - Gecici dosyalari temizle"

install:
	pip install -r requirements.txt

dev:
	python main.py

dev-web:
	uvicorn web.app:app --host 127.0.0.1 --port 8000 --reload

test:
	python -m pytest tests/ -v

lint:
	ruff check .

format:
	ruff format .

type-check:
	mypy main.py database.py scraper.py web/ cogs/ provisioner/

clean:
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete