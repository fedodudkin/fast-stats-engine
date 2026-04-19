# 🚀 FastStats Engine: Python + Mojo Hybrid Analytics

[![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat&logo=docker&logoColor=white)](https://docker.com)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Mojo](https://img.shields.io/badge/Mojo-FF6F00?style=flat&logo=python&logoColor=white)](https://www.modular.com/mojo)
[![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=flat&logo=streamlit&logoColor=white)](https://streamlit.io)

> **Высокопроизводительный сервис для экспресс-анализа больших CSV-данных**, использующий мощь Mojo 🔥 для вычислений и гибкость FastAPI для API.

FastStats Engine демонстрирует **гибридную архитектуру** — тяжёлые вычисления статистики (mean, stddev) выполняются на оптимизированном Mojo-бинарнике с SIMD-векторизацией, а оркестрация, хранение и API реализованы на привычном Python-стеке.

---

## ✨ Ключевые особенности

### 🔥 Mojo Compute Core
- **SIMD-оптимизация**: Векторизованные вычисления с использованием `SIMD[DType.float64, 8]` обрабатывают данные блоками по 8 значений за итерацию
- **Статическая типизация**: Компиляция в нативный бинарник со скоростью C++ без overhead интерпретатора
- **Python interoperability**: Прозрачная работа с CSV через Python-модули `csv` и `os` внутри Mojo

### 🏗️ Hybrid Architecture
- **Разделение ответственности**: FastAPI принимает файлы и управляет состоянием → Mojo выполняет математику → SQLite хранит результаты
- **Передача данных через ENV**: Надёжная передача пути к файлу через переменную окружения `CSV_PATH` (обход ограничений argv в Docker)
- **Subprocess isolation**: Полный захват stdout/stderr с парсингом JSON-результатов

### ⚡ Async Orchestration (Event Loop Safety)
- **Non-blocking I/O via ThreadPoolExecutor**: Все блокирующие операции ввода-вывода (`os.fsync`, записи на диск, атомарные rename) вынесены в `run_in_threadpool()`. Это гарантирует, что Event Loop остаётся отзывчивым даже при тяжёлых файловых операциях
- **asyncio.create_subprocess_exec**: Асинхронный запуск Mojo-бинарника без блокировки основного потока — тяжёлые вычисления выполняются в отдельном процессе
- **Deadlock Prevention via asyncio.gather**: Параллельное чтение `stdout` и `stderr` через `asyncio.gather()` внутри единого `asyncio.wait_for()` — это **полностью исключает риск Pipe Deadlock**, который возникает при последовательном чтении переполненных системных пайпов
- **Asyncio.Lock**: Потокобезопасный доступ к реестру загруженных файлов (`UPLOAD_REGISTRY`) в конкурентной среде предотвращает Race Conditions
- **Timeout Management**: 60-секундный таймаут на весь цикл анализа с корректной обработкой через `asyncio.wait_for` и graceful termination

### 🛡️ Resilience & Resource Protection
- **OOM Protection**: Функция `_read_limited` с жёстким лимитом 10 МБ защищает сервер от переполнения памяти при чтении stdout/stderr из Mojo-процесса. При превышении лимита данные обрезаются, но процесс продолжает работать стабильно
- **Pipe Drainage (Очистка пайпов)**: Автоматический drain-алгоритм — если Mojo-бинарник выдаёт избыточный вывод, системный пайп автоматически «прочищается» чтением до EOF без накопления данных в памяти. Это предотвращает зависание процессов при pipe blockage
- **Transactional Integrity (DB Stability)**: Строгая атомарность транзакций через `except BaseException` — сессии SQLAlchemy гарантированно откатываются (`rollback`) при любых исключениях, включая `CancelledError` от асинхронных таймаутов. Это критично для консистентности данных в асинхронной среде
- **Non-blocking File I/O**: Двухфазная обработка — асинхронное чтение файла в память (`await file.read()`) + синхронная запись в thread pool через `run_in_threadpool()`. Event Loop никогда не блокируется дисковыми операциями
- **Атомарная загрузка**: UUID-based имена файлов + временные буферы + атомарный `os.replace()` исключают race conditions при конкурентной загрузке
- **Адаптивная обработка CSV**:
  - Автоопределение и пропуск заголовков
  - Валидация числовых значений (отбрасывание NaN/None/Inf)
  - Fallback-ответы при ошибках анализа с детальной диагностикой

### 🔒 Security & Validation
- **Path Traversal Protection**: Многоуровневая защита от directory traversal:
  - UUID-префиксы генерируются сервером (не клиентом)
  - Очистка имён через `Path.name` (отбрасывание путей)
  - Явная валидация запрещённых имён (`"", ".", ".."`)
  - Атомарная запись через временные файлы предотвращает partial writes
- **Input Validation**:
  - Проверка длины имени файла (максимум 180 байт UTF-8)
  - Запрет на пустые файлы (zero-byte CSV)
  - Строгая валидация MIME-type и расширения `.csv`
- **Error Masking**: Внутренние пути (`/app/data/...`) и системные ошибки никогда не возвращаются клиенту — только безопасные сообщения

### 🐳 Modern DevOps
- **Multi-stage Docker Build**: Оптимизированная сборка с использованием Pixi — современного менеджера пакетов для Mojo, обеспечивающего воспроизводимость среды через lock-файлы. Отдельный builder-контейнер с полным Mojo SDK → минимальный production-образ (~200MB) с только необходимыми shared libraries
- **LD_LIBRARY_PATH Management**: Автоматическое копирование shared libraries (`libKGENCompilerRTShared.so`, `libpython3.x.so`) через `ldd` и размещение в `/app/core/libs/` для гарантированной работы в минимальном образе
- **Healthchecks**: Проверка работоспособности API, базы данных и Mojo-бинарника через endpoint `/health`

---

## 🛠️ Технологический стек

| Компонент | Технология | Версия |
|-----------|-----------|--------|
| **Backend API** | Python + FastAPI | 3.10+ |
| **Compute Engine** | Mojo SDK | 0.26.x |
| **Database** | SQLite + SQLAlchemy | 3.39+ |
| **Frontend** | Streamlit | 1.30+ |
| **Infrastructure** | Docker + Docker Compose | 24.x |
| **Package Manager** | Pixi (Mojo deps) | 0.20+ |
| **Testing** | pytest + pytest-asyncio + httpx | 8.x |

---

## 📐 Архитектура данных (Async Flow)

```
┌─────────────────┐     HTTP POST    ┌──────────────────────────┐
│   Streamlit     │ ────────────────>│   FastAPI (Python 3.10)  │
│   Frontend      │   Upload CSV     │   (Port 8000)            │
│   (Port 8501)   │                  │   Non-blocking I/O       │
└─────────────────┘                  └───────────┬──────────────┘
                                                 │
                    ┌────────────────────────────┼────────────────────────────┐
                    │                            │                            │
                    ▼                            ▼                            ▼
         ┌─────────────────────┐  ┌────────────────────────┐  ┌──────────────────────┐
         │  ThreadPoolExecutor │  │   /app/data (Volume)   │  │  async subprocess    │
         │  (fsync, os.replace)│  │   UUID-based files     │  │  asyncio.gather()    │
         │                     │  │                        │  │  stdout + stderr     │
         └─────────────────────┘  └───────────┬────────────┘  └──────────┬───────────┘
                                              │                          │
                                              │    ENV[CSV_PATH]         │
                                              ▼                          │
                                     ┌──────────────────┐                │
                                     │   Mojo Binary    │                │
                                     │   /app/core/     │────────────────┘
                                     │   stats_core     │  JSON stdout
                                     │   (SIMD 8 LANES) │
                                     └────────┬─────────┘
                                              │
                                              ▼
                                     ┌──────────────────┐
                                     │   SQLite DB      │
                                     │   /app/data/     │
                                     │   analyses.db    │
                                     │   (Transactional)│
                                     └──────────────────┘
```

**Ключевые асинхронные потоки:**
- **Upload**: `file.read()` → `run_in_threadpool(_write_file_sync)` — Event Loop не блокируется
- **Analysis**: `create_subprocess_exec` → `asyncio.gather(stdout, stderr)` — deadlock-safe чтение пайпов
- **Database**: `BaseException` rollback — гарантированная атомарность даже при таймаутах

### Поток обработки:
1. **Upload** → FastAPI принимает multipart/form-data, валидирует CSV, атомарно сохраняет с UUID-именем через временный буфер
2. **Storage** → Файл атомарно перемещается из буфера в `/app/data/` (rename syscall)
3. **Compute** → FastAPI асинхронно вызывает Mojo-бинарник через `asyncio.create_subprocess_exec`, передавая путь через `CSV_PATH`
4. **Parse** → JSON-результат парсится независимо от exit code (resilience к Mojo quirks)
5. **Persist** → SQLAlchemy сохраняет результат в SQLite с полной транзакционностью (timezone-aware UTC)
6. **Display** → Streamlit отображает историю анализов из REST API

---

## 🚀 Quick Start

### Предварительные требования
- Docker 24.x и Docker Compose
- Git
- 4GB RAM (для сборки Mojo-бинарника)

> **💡 Windows-пользователям:** Для работы с проектом рекомендуется использовать **WSL2** (Windows Subsystem for Linux) или **PowerShell**. Это позволит избежать проблем с путями (path translation) и обеспечит совместимость с Unix-утилитами в Makefile. Docker Desktop должен быть настроен на использование WSL2 backend.

### Установка и запуск

```bash
# 1. Клонируем репозиторий
git clone https://github.com/yourusername/fast-stats-engine.git
cd fast-stats-engine

# 2. Настраиваем окружение (опционально)
cp .env.example .env

# 3. Собираем и запускаем контейнеры
docker-compose up --build

# 4. Генерируем тестовые данные (в отдельном терминале)
make seed  # Создаст CSV на 100,000+ строк для нагрузочных тестов
```

### Доступ к сервисам
| Сервис | URL | Описание |
|--------|-----|----------|
| FastAPI Docs | http://localhost:8000/docs | Swagger UI с интерактивным тестированием |
| Streamlit UI | http://localhost:8501 | Веб-интерфейс для загрузки и анализа |
| Healthcheck | http://localhost:8000/health | Проверка состояния API и Mojo Core |

### Полезные команды Makefile
| Команда | Описание |
|---------|----------|
| `make build` | Пересобрать Docker-образы backend и frontend с нуля |
| `make up` | Запустить все сервисы в фоновом режиме (`docker-compose up -d`) |
| `make down` | Остановить и удалить контейнеры, сохранив volumes |
| `make test` | Запустить полный набор pytest внутри backend-контейнера (включая async-тесты) |
| `make logs` | Показать логи всех сервисов в режиме follow |
| `make logs-backend` | Показать только логи backend-сервиса |
| `make shell` | Открыть интерактивную shell внутри backend-контейнера для отладки |
| `make seed` | Сгенерировать тестовые данные (CSV на 100,000+ строк) для нагрузочных тестов |
| `make stats` | Показать статус данных (размер БД, загруженные файлы) и состояние контейнеров |
| `make clean` | **Полная очистка**: БД, загруженные файлы, кэш Python, Docker volumes — состояние «как после git clone` |

---

## 🧠 Development Insights

### Проблема: Blocking I/O в Event Loop
**Решение**: Внедрён двухфазный подход — асинхронное чтение + запись в thread pool:

```python
# backend/app/main.py — non-blocking file upload
file_data = await file.read()  # Асинхронно читаем в память
await file.close()

# Запускаем синхронные IO-операции в thread pool
await run_in_threadpool(
    _write_file_sync,
    file_data,
    destination,
    f"{file_id}_",
    DATA_DIR,
)
```

Функция `_write_file_sync` выполняет атомарную запись (tempfile + fsync + os.replace) в отдельном потоке, не блокируя Event Loop.

### Проблема: Deadlock при чтении stdout/stderr из subprocess
**Решение**: Классическая проблема — последовательное чтение `stdout`, затем `stderr` вызывает deadlock, когда пайп заполняется. Решение: параллельное чтение через `asyncio.gather()` внутри единого таймаута:

```python
# backend/app/main.py — deadlock-safe subprocess communication
proc = await asyncio.create_subprocess_exec(
    *command,
    stdout=asyncio.subprocess.PIPE,
    stderr=asyncio.subprocess.PIPE,
)

# asyncio.gather предотвращает deadlock при одновременном чтении
stdout_data, stderr_data = await asyncio.wait_for(
    asyncio.gather(
        _read_limited(proc.stdout, collect_data=True),
        _read_limited(proc.stderr, collect_data=True),
    ),
    timeout=60.0,
)
```

**Почему это работает:** Если читать `stdout` и `stderr` последовательно, заполнение второго пайпа блокирует процесс, который ждёт записи в первый. `asyncio.gather()` запускает корутины конкурентно, освобождая оба пайпа параллельно.

### Проблема: OOM и pipe blockage при огромном выводе процесса
**Решение**: Функция `_read_limited` с параметром `collect_data` — при превышении лимита 10 МБ продолжает читать поток до EOF без сохранения данных (drain), освобождая системный пайп и предотвращая блокировку процесса:

```python
# backend/app/main.py — OOM & pipe protection
async def _read_limited(
    stream: asyncio.StreamReader | None,
    limit: int = MAX_OUTPUT_SIZE,  # 10 MB
    collect_data: bool = True,
) -> bytes:
    chunks = []
    total = 0
    limit_reached = False
    while True:
        chunk = await stream.read(65536)  # 64KB chunks
        if not chunk:
            break
        if collect_data and not limit_reached:
            chunks.append(chunk)
            total += len(chunk)
            if total >= limit:
                limit_reached = True
                logger.warning("Вывод превысил лимит %d байт", limit)
                # Drain: читаем до EOF без сохранения
                while await stream.read(65536):
                    pass
                break
        # При collect_data=False просто дрейнуем поток
    return b"".join(chunks)[:limit]
```

### Проблема: DB rollback при прерывании запроса (CancelledError)
**Решение**: Переход от `except Exception` к `except BaseException` гарантирует rollback при любых исключениях, включая `CancelledError` от таймаутов:

```python
# backend/app/main.py — корректная обработка транзакций
def get_db():
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except BaseException:  # Ловит также CancelledError
        db.rollback()
        raise
    finally:
        db.close()
```

---

## 📁 Структура проекта

```
fast-stats-engine/
├── backend/
│   ├── app/
│   │   ├── main.py           # FastAPI endpoints + Mojo orchestration
│   │   ├── database.py       # SQLAlchemy models + SQLite setup
│   │   └── tests/            # pytest suite
│   ├── core/
│   │   └── src/
│   │       ├── main.mojo     # Entry point + CSV parsing
│   │       └── stats.mojo    # SIMD-optimized statistics
│   ├── Dockerfile            # Multi-stage build
│   └── requirements.txt      # Python deps
├── frontend/
│   └── app.py                # Streamlit UI
├── data/                     # Local mount → /app/data (Docker volume)
├── docker-compose.yml        # Services orchestration
└── Makefile                  # Common commands
```

---

## 🤝 Contributing

PR приветствуются! Особенно интересны:
- Оптимизации SIMD-ядра (LANES tuning, parallel chunks)
- Поддержка дополнительных форматов (Parquet, JSON Lines)
- Расширенная статистика (median, percentiles, correlation)

---

## 📄 License

MIT License — см. [LICENSE](https://github.com/fedodudkin/fast-stats-engine?tab=MIT-1-ov-file#)

---

<p align="center">
  Сделано с 🔥 Mojo и 🐍 Python | 2026
</p>