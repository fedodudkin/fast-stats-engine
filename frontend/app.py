import os
from typing import Any

import requests
import streamlit as st

# ── Конфигурация ────────────────────────────────────────────────────────────
BACKEND_URL = os.getenv("BACKEND_URL", "http://backend:8000").rstrip("/")
UPLOAD_TIMEOUT = 60  # сек — загрузка большого CSV
ANALYZE_TIMEOUT = 65  # сек — чуть больше таймаута Mojo (60 с) на бэкенде
HISTORY_TIMEOUT = 10  # сек — лёгкий GET-запрос

st.set_page_config(page_title="FastStats Engine", layout="centered")
st.title("FastStats Engine")
st.caption("Загрузите CSV, запустите анализ через Mojo и получите статистику")

# ── Инициализация session state ──────────────────────────────────────────────
if "running" not in st.session_state:
    st.session_state.running = False  # блокировка кнопки во время запроса


# ── Вспомогательные функции API ──────────────────────────────────────────────


def _extract_error(response: requests.Response) -> str:
    """Извлекает человекочитаемое сообщение из ответа бэкенда."""
    try:
        payload = response.json()
        return payload.get("detail") or f"HTTP {response.status_code}"
    except ValueError:
        return response.text or f"HTTP {response.status_code}"


def _api_post(
    path: str,
    timeout: int,
    **kwargs: Any,
) -> dict | None:
    """
    POST-запрос к бэкенду. При любой ошибке выводит st.error и возвращает None.
    Вызывающий код проверяет None и прерывает выполнение через st.stop().
    """
    url = f"{BACKEND_URL}{path}"
    try:
        resp = requests.post(url, timeout=timeout, **kwargs)
        resp.raise_for_status()
        try:
            return resp.json()
        except requests.exceptions.JSONDecodeError:
            st.error("Получен некорректный ответ от сервера. Попробуйте позже.")
            return None
    except requests.Timeout:
        st.error(
            f"Сервер не ответил за {timeout} секунд. "
            "Попробуйте позже или обратитесь к администратору."
        )
    except requests.ConnectionError:
        st.error("Не удалось подключиться к серверу. Проверьте, запущен ли бэкенд.")
    except requests.HTTPError as exc:
        if exc.response is not None:
            st.error(_extract_error(exc.response))
        else:
            st.error("Сервер вернул неожиданный ответ.")
    return None


def _api_get(path: str, timeout: int) -> list | dict | None:
    """GET-запрос к бэкенду. При ошибке выводит st.error и возвращает None."""
    url = f"{BACKEND_URL}{path}"
    try:
        resp = requests.get(url, timeout=timeout)
        resp.raise_for_status()
        try:
            return resp.json()
        except requests.exceptions.JSONDecodeError:
            st.error("Получен некорректный ответ от сервера. Попробуйте позже.")
            return None
    except requests.Timeout:
        st.error("История анализов временно недоступна — сервер не отвечает.")
    except requests.ConnectionError:
        st.error("Не удалось подключиться к серверу. Проверьте, запущен ли бэкенд.")
    except requests.HTTPError as exc:
        if exc.response is not None:
            st.error(_extract_error(exc.response))
        else:
            st.error("Сервер вернул неожиданный ответ.")
    return None


# ── Форматирование таблицы истории ───────────────────────────────────────────

_STATUS_LABEL: dict[str, str] = {
    "completed": "✅ выполнен",
    "completed:not_saved": "⚠️ не сохранён",
}


def _status_label(raw: str | None) -> str:
    if raw is None:
        return "—"
    if raw.startswith("failed"):
        return f"❌ {raw}"
    return _STATUS_LABEL.get(raw, raw)


def _format_history(items: list[dict]) -> list[dict]:
    """
    Преобразует сырые записи бэкенда в строки для st.dataframe.
    Технические поля (file_id, id) скрыты — аналитику они не нужны.
    Сортировка: бэкенд возвращает DESC по created_at, явно стабилизируем порядок.
    """
    rows = []
    for item in items:
        mean_val = item.get("mean")
        stddev_val = item.get("stddev")
        rows.append(
            {
                "Файл": item.get("filename") or "—",
                "Кол-во значений": item.get("count"),
                "Среднее": round(mean_val, 6) if mean_val is not None else None,
                "Станд. отклонение": round(stddev_val, 6)
                if stddev_val is not None
                else None,
                "Статус": _status_label(item.get("status")),
                "Комментарий": item.get("detail") or "",
                "Время (UTC)": item.get("created_at") or "",
            }
        )
    return rows


# ── Блок загрузки и запуска анализа ─────────────────────────────────────────

uploaded_file = st.file_uploader("Выберите CSV-файл", type=["csv"])

if uploaded_file is not None:
    # Ранняя проверка нулевого размера — не гонять до бэкенда пустышку
    file_bytes = uploaded_file.getvalue()
    if len(file_bytes) == 0:
        st.error("Загруженный файл пуст. Выберите CSV с данными.")
    else:
        btn_label = (
            "⏳ Выполняется анализ…" if st.session_state.running else "Запустить анализ"
        )
        btn_clicked = st.button(
            btn_label,
            type="primary",
            disabled=st.session_state.running,  # блокировка двойного клика
        )

        if btn_clicked:
            st.session_state.running = True
            st.rerun()  # перерисовать с заблокированной кнопкой немедленно

if st.session_state.running and uploaded_file is not None:
    with st.spinner("Загрузка файла на сервер…"):
        upload_data = _api_post(
            "/upload",
            timeout=UPLOAD_TIMEOUT,
            files={
                "file": (
                    uploaded_file.name,
                    uploaded_file.getvalue(),
                    "text/csv",
                )
            },
        )
    if upload_data is None:
        st.session_state.running = False
        st.stop()

    file_id = upload_data.get("file_id")
    if not file_id:
        st.error("Бэкенд не вернул file_id. Попробуйте снова.")
        st.session_state.running = False
        st.stop()

    with st.spinner("Запускается Mojo-анализ…"):
        result = _api_post(f"/analyze/{file_id}", timeout=ANALYZE_TIMEOUT)

    st.session_state.running = False  # разблокировать кнопку

    if result is None:
        st.stop()

    # Визуальная индикация статуса результата
    status_raw = result.get("status", "")
    if status_raw.startswith("failed"):
        st.error(f"Анализ завершился с ошибкой: {result.get('detail') or status_raw}")
    elif status_raw == "completed:not_saved":
        st.warning("Расчёт выполнен, но запись в базу данных не удалась.")
        st.warning(result.get("detail") or "")
    else:
        st.success("Анализ успешно завершён ✅")
        if result.get("detail"):
            st.warning(result["detail"])

    # Перезагрузить страницу — таблица истории обновится автоматически
    st.rerun()


# ── История анализов ─────────────────────────────────────────────────────────

st.subheader("История анализов")

raw_history = _api_get("/analyses", timeout=HISTORY_TIMEOUT)
history: list[dict] = raw_history if isinstance(raw_history, list) else []

if not history:
    st.info("История анализов пока пуста. Загрузите первый файл!")
else:
    st.dataframe(
        _format_history(history),
        use_container_width=True,
        hide_index=True,
        column_config={
            "Среднее": st.column_config.NumberColumn(format="%.6f"),
            "Станд. отклонение": st.column_config.NumberColumn(format="%.6f"),
            "Кол-во значений": st.column_config.NumberColumn(format="%d"),
        },
    )
    st.caption(f"Всего записей: {len(history)}")
