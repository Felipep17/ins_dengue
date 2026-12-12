# Atajos para Mac/Linux (en Windows usa los comandos del README directamente).
.PHONY: setup test lint docs db load all
setup: ; uv sync --extra clima
test: ; uv run pytest
lint: ; uv run ruff check src tests scripts && uv run ruff format --check src tests scripts
docs: ; uv run ins-dengue docs && uv run ins-dengue erd
db: ; docker compose up -d db
load: ; uv run ins-dengue load-db
all: ; uv run ins-dengue run
