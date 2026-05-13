# FastStats Engine

[![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat&logo=docker&logoColor=white)](https://docker.com)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Mojo](https://img.shields.io/badge/Mojo-FF6F00?style=flat&logo=python&logoColor=white)](https://www.modular.com/mojo)
[![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=flat&logo=streamlit&logoColor=white)](https://streamlit.io)

A high-performance analytics service for rapid statistical analysis of large CSV datasets. It combines a Mojo compute core (SIMD-vectorized mean and stddev calculations) with a FastAPI orchestration layer, SQLite persistence, and a Streamlit frontend — all packaged in Docker.

The project solves a concrete problem: Python is convenient for APIs and I/O but slow for tight numerical loops. FastStats Engine delegates the math to a compiled Mojo binary while keeping the developer-friendly Python stack for everything else.

---

## Table of Contents

- [Features](#features)
- [Architecture](#architecture)
- [Tech Stack](#tech-stack)
- [Installation](#installation)
- [Usage](#usage)
- [Running Tests](#running-tests)
- [Makefile Commands](#makefile-commands)
- [Troubleshooting](#troubleshooting)
- [Contributing](#contributing)
- [License](#license)

---

## Features

- **SIMD Compute Core** — Mojo binary processes data in 8-lane `float64` vectors, compiled to native code with no interpreter overhead.
- **Async-safe I/O** — All blocking disk operations run in a `ThreadPoolExecutor` via `run_in_threadpool()`, keeping the asyncio event loop responsive.
- **Deadlock-free subprocess** — `stdout` and `stderr` are read concurrently with `asyncio.gather()` inside a single `asyncio.wait_for()`, eliminating the classic pipe-deadlock when buffers fill.
- **OOM protection** — A `_read_limited` helper caps subprocess output at 10 MB and drains the pipe to EOF without accumulating data in memory.
- **Atomic uploads** — Files are written to a temp buffer, fsynced, then renamed into place with `os.replace()`. UUID-based filenames are generated server-side.
- **Transactional DB** — SQLAlchemy sessions roll back on `BaseException` (including `asyncio.CancelledError` from timeouts), guaranteeing SQLite consistency.
- **Path traversal protection** — Server-generated UUID prefixes, `Path.name` sanitization, and explicit rejection of `""`, `"."`, `".."` prevent directory traversal.
- **Multi-stage Docker build** — A Pixi-based builder stage produces the Mojo binary; only the binary and its shared libraries are copied to the slim production image (~200 MB).

---

## Architecture

```
Streamlit (8501) ──HTTP POST──> FastAPI (8000)
                                     |
              ┌──────────────────────┼──────────────────────┐
              |                      |                      |
        ThreadPoolExecutor     /app/data volume      async subprocess
        (fsync, os.replace)   (UUID-named CSVs)    asyncio.gather()
                                     |                      |
                               CSV_PATH env var             |
                                     └──────> Mojo Binary <─┘
                                              (SIMD 8 lanes)
                                                   |
                                             SQLite (analyses.db)
```

Data flow:

1. FastAPI receives multipart upload, validates MIME type and file extension.
2. File is written atomically to `/app/data/` via temp buffer + `os.replace()`.
3. Mojo binary is launched with `asyncio.create_subprocess_exec`; CSV path is passed via `CSV_PATH` env var.
4. JSON result is parsed from stdout; errors fall back to diagnostic responses.
5. Result is persisted to SQLite with timezone-aware UTC timestamps.
6. Streamlit polls the REST API and renders analysis history.

---

## Tech Stack

| Component | Technology | Version |
|-----------|------------|---------|
| Backend API | Python + FastAPI | 3.10+ |
| Compute Engine | Mojo SDK | 0.26.x |
| Database | SQLite + SQLAlchemy | 3.39+ |
| Frontend | Streamlit | 1.30+ |
| Infrastructure | Docker + Docker Compose | 24.x |
| Package Manager | Pixi (Mojo deps) | 0.20+ |
| Testing | pytest + pytest-asyncio + httpx | 8.x |

---

## Installation

### Prerequisites

- Docker 24.x and Docker Compose
- Git
- 4 GB RAM (required for the Mojo build stage)

> **Windows users:** Use WSL2 or PowerShell. Docker Desktop must be configured to use the WSL2 backend to ensure path compatibility with Makefile Unix utilities.

### Steps

```bash
# 1. Clone the repository
git clone https://github.com/yourusername/fast-stats-engine.git
cd fast-stats-engine

# 2. (Optional) Copy and edit environment variables
cp .env.example .env

# 3. Build images and start all services
docker-compose up --build
```

Once running, the following services are available:

| Service | URL |
|---------|-----|
| FastAPI Swagger UI | http://localhost:8000/docs |
| Streamlit UI | http://localhost:8501 |
| Health check | http://localhost:8000/health |

---

## Usage

### Upload a CSV and trigger analysis

```bash
curl -X POST http://localhost:8000/upload \
  -F "file=@path/to/your/data.csv"
```

### Generate a large test dataset

```bash
make seed   # Creates a CSV with 100,000+ rows in ./data/
```

### Retrieve analysis history

```bash
curl http://localhost:8000/analyses
```

The Streamlit UI at `http://localhost:8501` provides the same workflow through a browser interface.

---

## Running Tests

```bash
# Run the full pytest suite inside the backend container
make test
```

The test suite covers async endpoints, file upload validation, subprocess communication, and database rollback behavior.

---

## Makefile Commands

| Command | Description |
|---------|-------------|
| `make build` | Rebuild Docker images from scratch |
| `make up` | Start all services in detached mode |
| `make down` | Stop and remove containers (volumes preserved) |
| `make test` | Run pytest inside the backend container |
| `make logs` | Stream logs from all services |
| `make logs-backend` | Stream logs from the backend only |
| `make shell` | Open a shell inside the backend container |
| `make seed` | Generate a 100,000+ row CSV for load testing |
| `make stats` | Show DB size, uploaded files, and container status |
| `make clean` | Full reset: DB, uploads, Python cache, Docker volumes |

---

## Troubleshooting

**Build fails with "out of memory" during the Mojo compile step**
Increase Docker's memory limit to at least 4 GB in Docker Desktop settings.

**`libKGENCompilerRTShared.so` not found at runtime**
The multi-stage build copies shared libraries via `ldd` into `/app/core/libs/`. If you modified the Dockerfile, verify that the `LD_LIBRARY_PATH` export in the final stage still points to that directory.

**`CancelledError` logged during file upload**
This is expected behavior when a client disconnects mid-upload. The `except BaseException` guard in `get_db()` ensures the SQLite session is rolled back cleanly.

**Mojo binary returns non-zero exit code but analysis still succeeds**
The orchestration layer parses JSON from stdout regardless of exit code. A non-zero exit with valid JSON output is treated as a successful analysis with a warning log entry.

---

## Contributing

Pull requests are welcome. Areas of particular interest:

- SIMD kernel optimizations (lane tuning, parallel chunking)
- Additional input formats (Parquet, JSON Lines)
- Extended statistics (median, percentiles, correlation)

---

## License

[MIT License](https://github.com/fedodudkin/fast-stats-engine?tab=MIT-1-ov-file#)