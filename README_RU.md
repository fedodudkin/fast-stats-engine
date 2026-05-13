# FastStats Engine

[![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat&logo=docker&logoColor=white)](https://docker.com)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Mojo](https://img.shields.io/badge/Mojo-FF6F00?style=flat&logo=python&logoColor=white)](https://www.modular.com/mojo)
[![Streamlit](https://img.shields.io/badge/Streamlit-FF4B4B?style=flat&logo=streamlit&logoColor=white)](https://streamlit.io)

Высокопроизводительный сервис для экспресс-анализа больших CSV-файлов. Вычислительное ядро написано на Mojo с SIMD-векторизацией (mean, stddev), оркестрация реализована на FastAPI, результаты сохраняются в SQLite, а интерфейс построен на Streamlit. Всё упаковано в Docker.

Проект решает конкретную задачу: Python удобен для API и ввода-вывода, но медленен в численных вычислениях. FastStats Engine делегирует математику скомпилированному Mojo-бинарнику, сохраняя привычный Python-стек для всего остального.

---

## Содержание

- [Возможности](#возможности)
- [Архитектура](#архитектура)
- [Стек технологий](#стек-технологий)
- [Установка](#установка)
- [Использование](#использование)
- [Запуск тестов](#запуск-тестов)
- [Команды Makefile](#команды-makefile)
- [Устранение неполадок](#устранение-неполадок)
- [Участие в разработке](#участие-в-разработке)
- [Лицензия](#лицензия)

---

## Возможности

- **SIMD-ядро** — Mojo-бинарник обрабатывает данные векторами из 8 значений `float64`, скомпилированными в нативный код без накладных расходов интерпретатора.
- **Безопасный асинхронный ввод-вывод** — все блокирующие дисковые операции выполняются в `ThreadPoolExecutor` через `run_in_threadpool()`, не блокируя Event Loop.
- **Защита от deadlock в subprocess** — `stdout` и `stderr` читаются параллельно через `asyncio.gather()` внутри единого `asyncio.wait_for()`, исключая классический deadlock при переполнении буферов.
- **Защита от OOM** — вспомогательная функция `_read_limited` ограничивает вывод subprocess до 10 МБ и дрейнует пайп до EOF без накопления данных в памяти.
- **Атомарная загрузка файлов** — файлы записываются во временный буфер, синхронизируются через `fsync`, затем атомарно переименовываются с помощью `os.replace()`. UUID-имена генерируются на стороне сервера.
- **Транзакционная БД** — SQLAlchemy-сессии откатываются при `BaseException` (включая `asyncio.CancelledError` от таймаутов), гарантируя консистентность SQLite.
- **Защита от path traversal** — серверные UUID-префиксы, санитизация через `Path.name` и явное отклонение значений `""`, `"."`, `".."` предотвращают обход директорий.
- **Многоэтапная Docker-сборка** — Pixi-based builder создаёт Mojo-бинарник; в финальный образ (~200 МБ) копируются только бинарник и его shared libraries.

---

## Архитектура

```
Streamlit (8501) ──HTTP POST──> FastAPI (8000)
                                     |
              ┌──────────────────────┼──────────────────────┐
              |                      |                      |
        ThreadPoolExecutor     том /app/data          async subprocess
        (fsync, os.replace)   (UUID-именные CSV)    asyncio.gather()
                                     |                      |
                               переменная CSV_PATH          |
                                     └──────> Mojo Binary <─┘
                                              (SIMD 8 lanes)
                                                   |
                                             SQLite (analyses.db)
```

Поток обработки:

1. FastAPI принимает multipart-загрузку, проверяет MIME-тип и расширение файла.
2. Файл атомарно записывается в `/app/data/` через временный буфер + `os.replace()`.
3. Mojo-бинарник запускается через `asyncio.create_subprocess_exec`; путь к CSV передаётся в переменной окружения `CSV_PATH`.
4. JSON-результат парсится из stdout; при ошибках возвращается диагностический ответ.
5. Результат сохраняется в SQLite с timezone-aware UTC-временными метками.
6. Streamlit опрашивает REST API и отображает историю анализов.

---

## Стек технологий

| Компонент | Технология | Версия |
|-----------|-----------|--------|
| Backend API | Python + FastAPI | 3.10+ |
| Вычислительное ядро | Mojo SDK | 0.26.x |
| База данных | SQLite + SQLAlchemy | 3.39+ |
| Фронтенд | Streamlit | 1.30+ |
| Инфраструктура | Docker + Docker Compose | 24.x |
| Менеджер пакетов | Pixi (зависимости Mojo) | 0.20+ |
| Тестирование | pytest + pytest-asyncio + httpx | 8.x |

---

## Установка

### Требования

- Docker 24.x и Docker Compose
- Git
- 4 ГБ RAM (необходимо для этапа компиляции Mojo)

> **Пользователям Windows:** рекомендуется использовать WSL2 или PowerShell. Docker Desktop должен быть настроен на WSL2-backend для корректной работы путей и Unix-утилит в Makefile.

### Шаги

```bash
# 1. Клонируем репозиторий
git clone https://github.com/yourusername/fast-stats-engine.git
cd fast-stats-engine

# 2. (Опционально) Копируем и редактируем переменные окружения
cp .env.example .env

# 3. Собираем образы и запускаем все сервисы
docker-compose up --build
```

После запуска доступны следующие сервисы:

| Сервис | URL |
|--------|-----|
| FastAPI Swagger UI | http://localhost:8000/docs |
| Streamlit UI | http://localhost:8501 |
| Healthcheck | http://localhost:8000/health |

---

## Использование

### Загрузка CSV и запуск анализа

```bash
curl -X POST http://localhost:8000/upload \
  -F "file=@path/to/your/data.csv"
```

### Генерация тестового датасета

```bash
make seed   # Создаёт CSV с 100 000+ строками в ./data/
```

### Получение истории анализов

```bash
curl http://localhost:8000/analyses
```

Streamlit-интерфейс по адресу `http://localhost:8501` предоставляет тот же функционал через браузер.

---

## Запуск тестов

```bash
# Запустить полный pytest-набор внутри backend-контейнера
make test
```

Тесты покрывают асинхронные эндпоинты, валидацию загрузки файлов, взаимодействие с subprocess и откат транзакций базы данных.

---

## Команды Makefile

| Команда | Описание |
|---------|----------|
| `make build` | Пересобрать Docker-образы с нуля |
| `make up` | Запустить все сервисы в фоновом режиме |
| `make down` | Остановить контейнеры (тома сохраняются) |
| `make test` | Запустить pytest внутри backend-контейнера |
| `make logs` | Стриминг логов всех сервисов |
| `make logs-backend` | Стриминг логов только backend |
| `make shell` | Открыть shell внутри backend-контейнера |
| `make seed` | Сгенерировать CSV с 100 000+ строками для нагрузочных тестов |
| `make stats` | Показать размер БД, загруженные файлы и статус контейнеров |
| `make clean` | Полный сброс: БД, загрузки, кэш Python, Docker-тома |

---

## Устранение неполадок

**Сборка завершается ошибкой "out of memory" при компиляции Mojo**
Увеличьте лимит памяти Docker до минимум 4 ГБ в настройках Docker Desktop.

**`libKGENCompilerRTShared.so` не найдена при запуске**
Многоэтапная сборка копирует shared libraries через `ldd` в `/app/core/libs/`. Если вы изменяли Dockerfile, убедитесь, что переменная `LD_LIBRARY_PATH` в финальном этапе по-прежнему указывает на эту директорию.

**`CancelledError` в логах при загрузке файла**
Это ожидаемое поведение при разрыве соединения клиентом в процессе загрузки. Блок `except BaseException` в `get_db()` гарантирует корректный откат SQLite-сессии.

**Mojo-бинарник возвращает ненулевой код завершения, но анализ всё равно успешен**
Слой оркестрации парсит JSON из stdout независимо от кода завершения. Ненулевой exit с валидным JSON трактуется как успешный анализ с предупреждением в логе.

---

## Участие в разработке

PR приветствуются. Особенно интересны следующие направления:

- Оптимизация SIMD-ядра (настройка количества lanes, параллельная обработка чанков)
- Поддержка дополнительных форматов (Parquet, JSON Lines)
- Расширенная статистика (медиана, перцентили, корреляция)

---

## Лицензия

[Лицензия MIT](https://github.com/fedodudkin/fast-stats-engine?tab=MIT-1-ov-file#)