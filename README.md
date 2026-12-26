# Twiggy Genie

Twiggy Genie is an AI-powered food ordering assistant for Twiggy. It will connect a conversational web experience to the Twiggy food delivery platform, helping users discover restaurants and dishes, get recommendations and manage their orders through natural conversation.

## Planned components

- **Twiggy Commerce API** – Backend service for restaurants, dishes, carts and orders.
- **Twiggy MCP Server** – Model Context Protocol server that exposes commerce capabilities as tools for the AI assistant.
- **Genie Web Application** – Chat-based web interface for interacting with Genie.

## Status

Under development. The backend currently provides only its FastAPI foundation and a health endpoint; the components above are not implemented yet.

## Backend

Commands are for PowerShell.

### Prerequisites

- Python 3.12 (uv downloads it if it is missing)
- [uv](https://docs.astral.sh/uv/)

### Setup

From the repository root:

```powershell
cd backend
uv venv --python 3.12
uv pip install -r requirements.txt
```

The defaults work without any configuration. To override them, copy the example file and edit it:

```powershell
Copy-Item .env.example .env
```

### Run

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

- Health endpoint: http://127.0.0.1:8000/health
- Swagger documentation: http://127.0.0.1:8000/docs
- OpenAPI schema: http://127.0.0.1:8000/openapi.json

### Test

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## AI usage log

| Date | Tool | Used for |
| --- | --- | --- |
| 2026-12-23 | Claude Opus 5.5 | Dataset validation script, data instructions and dataset ignore rules (commit `5ad1047`). |
| 2026-12-24 | Claude Code (Claude Opus 5.6) | FastAPI backend foundation, configuration, health endpoint, tests, ignore rules and this README. |
| 2026-12-26 | Claude Code (Claude Opus 5.6) | Python 3.12 alignment: version pin, setup instructions, and test runs on Python 3.12. |
