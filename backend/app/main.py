import asyncio
import contextlib
import json
import logging
import os
import re
import tempfile
import uuid
from pathlib import Path

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.database import DATA_DIR, SessionLocal, init_db
from app.models import AnalysisResult


CORE_BINARY_PATH = Path("/app/core/stats_core")
UPLOAD_REGISTRY: dict[str, str] = {}
logger = logging.getLogger("faststats.backend")

# Lock для асинхронного доступа к UPLOAD_REGISTRY
UPLOAD_REGISTRY_LOCK = asyncio.Lock()

# Максимальный размер stdout/stderr (10 МБ) для защиты от OOM
MAX_OUTPUT_SIZE = 10 * 1024 * 1024


async def _read_limited(
    stream: asyncio.StreamReader | None,
    limit: int = MAX_OUTPUT_SIZE,
    collect_data: bool = True,
) -> bytes:
    """
    Читает данные из stdout/stderr с лимитом для защиты от OOM.

    Если collect_data=False — функция просто вычитывает поток до конца (drain),
    не сохраняя данные в памяти. Это освобождает системный пайп.
    """
    if stream is None:
        return b""

    chunks = []
    total = 0
    limit_reached = False

    while True:
        chunk = await stream.read(65536)  # Читаем блоками по 64KB
        if not chunk:
            break

        if collect_data and not limit_reached:
            chunks.append(chunk)
            total += len(chunk)
            if total >= limit:
                limit_reached = True
                logger.warning("Вывод процесса превысил лимит %d байт, обрезаем", limit)
                # Drain: продолжаем читать до EOF, но не сохраняем
                while await stream.read(65536):
                    pass
                break
        # Если не collect_data или limit_reached, просто продолжаем читать (не сохраняем)

    return b"".join(chunks)[:limit]


class UploadResponse(BaseModel):
    file_id: str = Field(..., examples=["8f3b30f9653d44df9e20d2433d82f66c"])
    filename: str = Field(..., examples=["sample.csv"])


class AnalyzeResponse(BaseModel):
    id: int = Field(..., examples=[1])
    file_id: str = Field(..., examples=["8f3b30f9653d44df9e20d2433d82f66c"])
    filename: str = Field(..., examples=["sample.csv"])
    status: str = Field(..., examples=["completed"])
    count: int = Field(..., examples=[1000])
    mean: float = Field(..., examples=[42.5])
    stddev: float = Field(..., examples=[3.14])
    created_at: str = Field(..., examples=["2026-04-16T12:00:00"])
    detail: str | None = Field(default=None, examples=["Результат не сохранен в БД."])


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan context manager для startup/shutdown событий."""
    # Startup
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    init_db()
    logger.info("FastStats Engine API запущен")
    yield
    # Shutdown (при необходимости)
    logger.info("FastStats Engine API остановлен")


app = FastAPI(
    title="FastStats Engine API",
    description=(
        "API для загрузки CSV, запуска Mojo-анализа и хранения результатов в SQLite."
    ),
    lifespan=lifespan,
)


def get_db():
    """Генератор для SQLAlchemy сессий с явным commit/rollback."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except BaseException:
        # BaseException ловит также CancelledError для корректного отката
        db.rollback()
        raise
    finally:
        db.close()


def parse_mojo_json(stdout_text: str) -> dict:
    """Парсит JSON из stdout Mojo даже при наличии служебных предупреждений."""
    try:
        return json.loads(stdout_text)
    except json.JSONDecodeError:
        pass

    candidates = re.findall(r"\{[^\{\}]*\}", stdout_text, flags=re.DOTALL)
    for candidate in reversed(candidates):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            continue
    raise ValueError("Не найден корректный JSON в stdout анализатора.")


def to_analyze_response(record: AnalysisResult, detail: str | None = None) -> AnalyzeResponse:
    return AnalyzeResponse(
        id=record.id,
        file_id=record.file_id,
        filename=record.filename,
        status=record.status,
        count=record.count,
        mean=record.mean,
        stddev=record.stddev,
        created_at=record.created_at.isoformat(),
        detail=detail,
    )


def _create_analysis_response(
    file_id: str,
    filename: str,
    status: str,
    count: int,
    mean: float,
    stddev: float,
    record: AnalysisResult | None = None,
    warning: str | None = None,
) -> AnalyzeResponse:
    """Вспомогательная функция для создания AnalyzeResponse (DRY)."""
    detail = warning
    created_at = ""
    record_id = 0
    
    if record is not None:
        created_at = record.created_at.isoformat()
        record_id = record.id
    
    return AnalyzeResponse(
        id=record_id,
        file_id=file_id,
        filename=filename,
        status=status[:32],  # Ограничиваем длину статуса
        count=count,
        mean=mean,
        stddev=stddev,
        created_at=created_at,
        detail=detail,
    )


def persist_analysis_record(
    db: Session,
    *,
    file_id: str,
    filename: str,
    status: str,
    count: int,
    mean: float,
    stddev: float,
) -> tuple[AnalysisResult | None, str | None]:
    """Атомарно сохраняет финальный результат анализа; промежуточный статус не пишется."""
    # Ограничиваем длину статуса до 32 символов (размер поля в БД)
    truncated_status = status[:32]
    record = AnalysisResult(
        file_id=file_id,
        filename=filename,
        status=truncated_status,
        count=count,
        mean=mean,
        stddev=stddev,
    )
    try:
        db.add(record)
        db.flush()
        db.refresh(record)
        return record, None
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Не удалось сохранить результат анализа в БД: %s", exc)
        return None, "Результат не сохранен в БД, но расчет выполнен."


def failed_fallback_response(
    db: Session,
    *,
    file_id: str,
    filename: str,
    reason: str,
) -> AnalyzeResponse:
    """Формирует fallback-ответ и пытается записать failed-статус в БД."""
    record, warning = persist_analysis_record(
        db,
        file_id=file_id,
        filename=filename,
        status=f"failed: {reason}",
        count=0,
        mean=0.0,
        stddev=0.0,
    )
    return _create_analysis_response(
        file_id=file_id,
        filename=filename,
        status=f"failed: {reason}",
        count=0,
        mean=0.0,
        stddev=0.0,
        record=record,
        warning=warning or reason,
    )


def _write_file_sync(
    file_data: bytes,
    destination: Path,
    temp_prefix: str,
    data_dir: Path,
) -> None:
    """
    Синхронная функция для атомарной записи файла.
    Записывает данные во временный файл, вызывает fsync и атомарно перемещает.
    """
    temp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            delete=False,
            dir=data_dir,
            prefix=temp_prefix,
            suffix=".uploading",
        ) as buffer:
            temp_path = buffer.name
            buffer.write(file_data)
            buffer.flush()
            os.fsync(buffer.fileno())
        os.replace(temp_path, destination)
    except OSError:
        if temp_path:
            try:
                Path(temp_path).unlink(missing_ok=True)
            except OSError:
                pass
        raise


MAX_FILENAME_LENGTH = 180


@app.post(
    "/upload",
    tags=["Files"],
    summary="Загрузить CSV-файл",
    description=(
        "Принимает CSV-файл и сохраняет его во внутреннюю директорию `/data`. "
        "Ограничения: только файлы с расширением .csv, непустые файлы. "
        "Возвращает file_id для последующего анализа."
    ),
    response_model=UploadResponse,
    responses={
        400: {
            "description": "Некорректный файл (не CSV, пустое имя)",
            "content": {"application/json": {"example": {"detail": "Поддерживаются только CSV-файлы."}}},
        },
        500: {
            "description": "Ошибка записи файла на сервер",
            "content": {"application/json": {"example": {"detail": "Не удалось сохранить файл на сервере"}}},
        },
    },
)
async def upload_csv(file: UploadFile = File(description="CSV-файл для анализа")) -> UploadResponse:
    if not file.filename or not file.filename.lower().endswith(".csv"):
        raise HTTPException(status_code=400, detail="Поддерживаются только CSV-файлы.")

    file_id = uuid.uuid4().hex
    safe_name = Path(file.filename).name
    if safe_name in {"", ".", ".."}:
        raise HTTPException(status_code=400, detail="Некорректное имя файла.")

    # Проверка длины имени файла (макс 180 байт)
    if len(safe_name.encode("utf-8")) > MAX_FILENAME_LENGTH:
        raise HTTPException(
            status_code=400,
            detail=f"Имя файла слишком длинное (максимум {MAX_FILENAME_LENGTH} байт)."
        )
    saved_filename = f"{file_id}_{safe_name}"
    destination = DATA_DIR / saved_filename

    # Асинхронно читаем данные файла в память
    file_data = await file.read()
    await file.close()

    if len(file_data) == 0:
        raise HTTPException(status_code=400, detail="CSV-файл пустой.")

    # Запускаем синхронные IO-операции в thread pool
    try:
        await run_in_threadpool(
            _write_file_sync,
            file_data,
            destination,
            f"{file_id}_",
            DATA_DIR,
        )
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Не удалось сохранить файл на сервере") from exc

    async with UPLOAD_REGISTRY_LOCK:
        UPLOAD_REGISTRY[file_id] = saved_filename
    return UploadResponse(file_id=file_id, filename=safe_name)


@app.get(
    "/analyses",
    tags=["Analysis"],
    summary="Получить историю анализов",
    description=(
        "Возвращает список всех выполненных анализов, отсортированных по дате создания "
        "в порядке убывания (новые записи первыми). Каждая запись содержит статус "
        "(completed/failed), статистические показатели (count, mean, stddev) и метаданные."
    ),
    response_model=list[AnalyzeResponse],
    responses={
        500: {
            "description": "Ошибка чтения из базы данных",
            "content": {"application/json": {"example": {"detail": "Не удалось получить историю анализов."}}},
        }
    },
)
def list_analyses(db: Session = Depends(get_db)) -> list[AnalyzeResponse]:
    try:
        records = (
            db.query(AnalysisResult)
            .order_by(AnalysisResult.created_at.desc())
            .all()
        )
    except SQLAlchemyError as exc:
        logger.exception("Ошибка чтения истории анализов: %s", exc)
        raise HTTPException(status_code=500, detail="Не удалось получить историю анализов.") from exc
    return [to_analyze_response(record) for record in records]


@app.post(
    "/analyze/{file_id}",
    tags=["Analysis"],
    summary="Запустить анализ CSV",
    description=(
        "Запускает анализ ранее загруженного CSV-файла с использованием Mojo-бинарника. "
        "Возможные статусы ответа:\n"
        "- **completed**: Анализ успешно завершен, статистика сохранена в БД\n"
        "- **failed**: Анализ не удался (пустой CSV, нечисловые данные, segfault, таймаут)\n\n"
        "Даже при ненулевом exit code бинарника, если JSON содержит корректные данные, "
        "результат считается успешным. Все ошибки логируются, пользователю возвращается "
        "безопасное сообщение без внутренних путей."
    ),
    response_model=AnalyzeResponse,
    responses={
        200: {
            "description": "Анализ завершен (успешно или с ошибкой). Статус в поле 'status'.",
            "content": {
                "application/json": {
                    "examples": {
                        "success": {
                            "summary": "Успешный анализ",
                            "value": {
                                "id": 1,
                                "file_id": "abc123",
                                "filename": "data.csv",
                                "status": "completed",
                                "count": 1000,
                                "mean": 42.5,
                                "stddev": 3.14,
                                "created_at": "2026-04-18T20:00:00",
                                "detail": None
                            }
                        },
                        "failed": {
                            "summary": "Ошибка анализа",
                            "value": {
                                "id": 2,
                                "file_id": "abc123",
                                "filename": "data.csv",
                                "status": "failed: CSV не содержит числовых данных",
                                "count": 0,
                                "mean": 0.0,
                                "stddev": 0.0,
                                "created_at": "2026-04-18T20:00:00",
                                "detail": "CSV не содержит числовых данных для анализа."
                            }
                        }
                    }
                }
            }
        },
        400: {
            "description": "Пустой CSV-файл",
            "content": {"application/json": {"example": {"detail": "CSV-файл пустой."}}},
        },
        404: {
            "description": "Файл с указанным file_id не найден",
            "content": {"application/json": {"example": {"detail": "Загруженный файл не найден."}}},
        },
        500: {
            "description": "Внутренняя ошибка сервера или анализатора",
            "content": {"application/json": {"example": {"detail": "Ошибка выполнения анализатора Mojo."}}},
        },
        504: {
            "description": "Анализ превысил 60-секундный таймаут",
            "content": {"application/json": {"example": {"detail": "Превышено время ожидания анализатора Mojo."}}},
        },
    },
)
async def analyze_file(file_id: str, db: Session = Depends(get_db)) -> AnalyzeResponse:
    async with UPLOAD_REGISTRY_LOCK:
        saved_filename = UPLOAD_REGISTRY.get(file_id)
    if saved_filename is None:
        matches = sorted(DATA_DIR.glob(f"{file_id}_*.csv"))
        if matches:
            saved_filename = matches[0].name
        else:
            raise HTTPException(status_code=404, detail="Загруженный файл не найден.")

    file_path = DATA_DIR / saved_filename
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="CSV-файл отсутствует на диске.")
    
    # Проверка на пустой файл
    if file_path.stat().st_size == 0:
        raise HTTPException(status_code=400, detail="CSV-файл пустой.")

    original_filename = saved_filename.split("_", 1)[-1]

    # Финальный статус попадает в БД только после завершения вызова Mojo и транзакции SQLAlchemy.
    # Промежуточный статус processing не сохраняется, поэтому зависших записей не остается.
    if not CORE_BINARY_PATH.exists():
        return failed_fallback_response(
            db,
            file_id=file_id,
            filename=original_filename,
            reason="Бинарный файл Mojo отсутствует.",
        )

    # Вызываем внешний процесс с Mojo-бинарником (асинхронно, чтобы не блокировать сервер).
    # Важно: stdout ожидается только в JSON-формате, stderr используется для диагностики.
    command = [str(CORE_BINARY_PATH)]
    env = os.environ.copy()
    env["CSV_PATH"] = str(file_path)
    logger.info("Запуск анализа: file_id=%s cmd=%s CSV_PATH=%s", file_id, ' '.join(command), env["CSV_PATH"])
    
    proc: asyncio.subprocess.Process | None = None
    try:
        proc = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
        # Таймаут оборачивает gather() для параллельного чтения stdout/stderr
        # asyncio.gather предотвращает deadlock при одновременном чтении
        stdout_data, stderr_data = await asyncio.wait_for(
            asyncio.gather(
                _read_limited(proc.stdout, collect_data=True),
                _read_limited(proc.stderr, collect_data=True),
            ),
            timeout=60.0,
        )
        # Ждём завершения процесса
        returncode = await proc.wait()
    except asyncio.TimeoutError as exc:
        if proc is not None:
            try:
                proc.kill()
                await proc.wait()
            except OSError:
                pass  # Процесс уже завершился
        raise HTTPException(
            status_code=504,
            detail="Превышено время ожидания анализатора Mojo.",
        ) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="Не удалось запустить бинарный файл Mojo.",
        ) from exc
    
    stdout_text = stdout_data.decode('utf-8', errors='replace')
    stderr_text = stderr_data.decode('utf-8', errors='replace')
    logger.info("Завершение анализа: file_id=%s returncode=%s", file_id, returncode)

    # Сначала пытаемся распарсить JSON в любом случае, даже если returncode != 0
    stdout_text = stdout_text.strip()
    if stdout_text:
        try:
            payload = parse_mojo_json(stdout_text)
            # Если JSON валиден и содержит mean — считаем анализ УСПЕШНЫМ
            if "mean" in payload:
                required = {"count", "mean", "stddev"}
                if required.issubset(payload.keys()):
                    count = int(payload["count"])
                    mean = float(payload["mean"])
                    stddev = float(payload["stddev"])
                    record, warning = persist_analysis_record(
                        db,
                        file_id=file_id,
                        filename=original_filename,
                        status="completed",
                        count=count,
                        mean=mean,
                        stddev=stddev,
                    )
                    return _create_analysis_response(
                        file_id=file_id,
                        filename=original_filename,
                        status="completed",
                        count=count,
                        mean=mean,
                        stddev=stddev,
                        record=record,
                        warning=warning,
                    )
        except ValueError:
            pass

    # Если распарсить не удалось и код не 0 — тогда уже обрабатываем ошибку
    if returncode != 0:
        # Логируем полный вывод для отладки
        logger.error("Mojo stdout: %s", stdout_text)
        logger.error("Mojo stderr: %s", stderr_text)
        stderr_clean = stderr_text.strip() or "Неизвестная ошибка выполнения Mojo."
        lowered = stderr_clean.lower()
        if returncode in (139, -11):
            return failed_fallback_response(
                db,
                file_id=file_id,
                filename=original_filename,
                reason="Сбой сегментации (segfault) в Mojo-анализаторе.",
            )
        if "no such file" in lowered or "not found" in lowered:
            return failed_fallback_response(
                db,
                file_id=file_id,
                filename=original_filename,
                reason="CSV-файл удален или недоступен во время анализа.",
            )
        if "пустой csv" in lowered:
            return failed_fallback_response(
                db,
                file_id=file_id,
                filename=original_filename,
                reason="CSV не содержит числовых данных для анализа.",
            )
        if "нечисловые" in lowered or "nan" in lowered or "none" in lowered:
            return failed_fallback_response(
                db,
                file_id=file_id,
                filename=original_filename,
                reason="CSV содержит нечисловые данные (например NaN/None).",
            )
        if "переполн" in lowered or "overflow" in lowered:
            return failed_fallback_response(
                db,
                file_id=file_id,
                filename=original_filename,
                reason="Обнаружено переполнение при расчете статистики.",
            )
        return failed_fallback_response(
            db,
            file_id=file_id,
            filename=original_filename,
            reason=f"Ошибка выполнения анализатора Mojo: {stderr_text}",
        )

    # Если дошли сюда - значит JSON невалиден или не содержит нужных полей
    if not stdout_text:
        raise HTTPException(status_code=500, detail="Анализатор Mojo вернул пустой ответ.")

    return failed_fallback_response(
        db,
        file_id=file_id,
        filename=original_filename,
        reason="Некорректный JSON от бинарного файла Mojo.",
    )


@app.get(
    "/health",
    tags=["Health"],
    summary="Проверка работоспособности API",
    description=(
        "Возвращает статус API и доступность компонентов системы. "
        "Используется для health checks в Docker/Kubernetes."
    ),
    responses={
        200: {
            "description": "API работает нормально",
            "content": {
                "application/json": {
                    "example": {
                        "status": "healthy",
                        "mojo_binary": True,
                        "database": True
                    }
                }
            }
        }
    },
)
def health_check() -> dict[str, str | bool]:
    """Проверка работоспособности API и компонентов."""
    mojo_available = CORE_BINARY_PATH.exists()

    db_status = True
    try:
        db = SessionLocal()
        db.execute(text("SELECT 1"))
        db.close()
    except Exception:
        db_status = False

    return {
        "status": "healthy" if mojo_available and db_status else "degraded",
        "mojo_binary": mojo_available,
        "database": db_status,
    }
