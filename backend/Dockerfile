# Этап 1: Сборка Mojo‑бинарника
FROM ubuntu:22.04 AS builder

ENV DEBIAN_FRONTEND=noninteractive
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /build

# Установка зависимостей и pixi
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN curl -fsSL https://pixi.sh/install.sh | sh
ENV PATH="/root/.pixi/bin:${PATH}"

# Проверка установки pixi
RUN pixi --version

# Инициализация проекта и установка Mojo
RUN pixi init mojo-project -c https://conda.modular.com/max/ -c conda-forge \
    && cd mojo-project \
    && pixi add mojo

# Активация окружения pixi
RUN cd mojo-project && pixi shell-hook >> /etc/profile.d/pixi.sh

WORKDIR /build/mojo-project

# Копирование исправленного кода Mojo
COPY backend/core/src ./core/src

# Сборка бинарника (без --static)
RUN set -eux; \
    pixi run mojo --version; \
    mkdir -p core; \
    # Динамическая сборка
    pixi run mojo build core/src/main.mojo -o core/stats_core; \
    chmod +x core/stats_core; \
    # Проверка зависимостей бинарника и копирование .so файлов
    ldd core/stats_core 2>/dev/null | tee /tmp/ldd_output.txt || echo "Binary check complete"; \
    mkdir -p /build/mojo-project/core/libs; \
    # Копируем все shared libraries, которые не являются системными
    for lib in $(ldd core/stats_core 2>/dev/null | grep "=>" | grep -v "not found" | grep -v "libc.so" | grep -v "ld-linux" | grep -v "linux-vdso" | awk '{print $3}' | sort -u); do \
        if [ -f "$lib" ]; then \
            echo "Copying: $lib"; \
            cp -v "$lib" /build/mojo-project/core/libs/; \
        fi; \
    done; \
    # Также ищем библиотеки в .pixi
    for lib in $(find /root/.pixi -name "*.so*" -type f 2>/dev/null | head -20); do \
        cp -v "$lib" /build/mojo-project/core/libs/ 2>/dev/null || true; \
    done; \
    ls -la /build/mojo-project/core/libs/ || echo "No extra libs to copy"

# Этап 2: Финальный образ (на базе Ubuntu)
FROM ubuntu:22.04

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    APP_HOME=/app \
    LD_LIBRARY_PATH=/app/core/libs:/usr/lib/x86_64-linux-gnu

WORKDIR ${APP_HOME}

# Системные зависимости (включая библиотеки для Mojo)
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-dev \
    python3-pip \
    ca-certificates \
    libstdc++6 \
    libgcc1 \
    libedit2 \
    libncurses6 \
    && rm -rf /var/lib/apt/lists/*

# Создание непривилегированного пользователя
RUN groupadd -r appuser && useradd -r -g appuser appuser

# Копирование бинарника и библиотек из этапа сборки
RUN mkdir -p ${APP_HOME}/core/libs
COPY --from=builder /build/mojo-project/core/stats_core ${APP_HOME}/core/stats_core
COPY --from=builder /build/mojo-project/core/libs/ ${APP_HOME}/core/libs/
RUN chmod +x ${APP_HOME}/core/stats_core

# Python‑зависимости
COPY backend/requirements.txt .
RUN pip3 install --no-cache-dir -r requirements.txt

# Конфигурация pytest
COPY backend/pytest.ini ${APP_HOME}/pytest.ini

# Исходный код приложения
COPY backend/app ${APP_HOME}/app

# Подготовка директории данных и установка прав
RUN mkdir -p ${APP_HOME}/data && \
    mkdir -p ${APP_HOME}/.pytest_cache && \
    chmod -R +x ${APP_HOME}/core/libs/*.so* 2>/dev/null || true && \
    chown -R appuser:appuser ${APP_HOME}/data && \
    chown -R appuser:appuser ${APP_HOME}/core && \
    chown -R appuser:appuser ${APP_HOME}/.pytest_cache && \
    chown appuser:appuser ${APP_HOME}/pytest.ini
USER appuser

EXPOSE 8000

# Health check с проверкой ldd ошибок
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
  CMD sh -c 'ldd /app/core/stats_core 2>&1 | grep -q "not found" && exit 1 || /app/core/stats_core --version 2>/dev/null || echo "test" && exit 0'

# Запуск FastAPI
CMD ["sh", "-c", "\
    echo 'Mojo binary version: $(/app/core/stats_core --version 2>/dev/null || echo 'unknown')' && \
    python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000"]
