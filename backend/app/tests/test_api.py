import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.main import app, get_db
from app.models import AnalysisResult


def create_stream_reader(data: bytes) -> asyncio.StreamReader:
    """Создает StreamReader с предзагруженными данными."""
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    return reader


@pytest.fixture()
def test_db_session():
    """Создает in-memory SQLite БД для тестов API."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestingSessionLocal
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


@pytest.fixture()
async def client(test_db_session):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest.fixture(autouse=True)
def reset_registry():
    from app import main as main_module

    main_module.UPLOAD_REGISTRY.clear()
    yield
    main_module.UPLOAD_REGISTRY.clear()


@pytest.mark.asyncio
async def test_upload_valid_csv(client, monkeypatch, tmp_path: Path):
    from app import main as main_module

    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)
    files = {"file": ("metrics.csv", b"1\n2\n3\n", "text/csv")}
    response = await client.post("/upload", files=files)

    assert response.status_code == 200
    payload = response.json()
    assert "file_id" in payload
    assert payload["filename"] == "metrics.csv"
    saved_file = tmp_path / f"{payload['file_id']}_metrics.csv"
    assert saved_file.exists()


@pytest.mark.asyncio
async def test_upload_rejects_non_csv(client):
    files = {"file": ("notes.txt", b"not,a,csv", "text/plain")}
    response = await client.post("/upload", files=files)

    assert response.status_code == 400
    assert response.json()["detail"] == "Поддерживаются только CSV-файлы."


@pytest.mark.asyncio
async def test_analyze_success(client, monkeypatch, tmp_path: Path):
    import asyncio
    from app import main as main_module

    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)
    fake_binary = tmp_path / "stats_core"
    fake_binary.write_text("stub")
    fake_binary.chmod(0o755)
    monkeypatch.setattr(main_module, "CORE_BINARY_PATH", fake_binary)

    class FakeProcess:
        returncode = 0

        def __init__(self):
            self.stdout = create_stream_reader(
                json.dumps({"count": 3, "mean": 2.0, "stddev": 0.8165}).encode()
            )
            self.stderr = create_stream_reader(b"")

        async def wait(self):
            return self.returncode

    async def fake_create_subprocess_exec(*args, **kwargs):
        return FakeProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    upload_resp = await client.post(
        "/upload",
        files={"file": ("metrics.csv", b"1\n2\n3\n", "text/csv")},
    )
    file_id = upload_resp.json()["file_id"]

    analyze_resp = await client.post(f"/analyze/{file_id}")
    assert analyze_resp.status_code == 200
    data = analyze_resp.json()
    assert set(data.keys()) == {
        "id",
        "file_id",
        "filename",
        "status",
        "count",
        "mean",
        "stddev",
        "created_at",
        "detail",
    }
    assert data["file_id"] == file_id
    assert data["status"] == "completed"
    assert data["count"] == 3


@pytest.mark.asyncio
async def test_analyze_unknown_file_id(client, monkeypatch, tmp_path: Path):
    from app import main as main_module

    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)
    response = await client.post("/analyze/missing-id")
    assert response.status_code == 404
    assert response.json()["detail"] == "Загруженный файл не найден."


@pytest.mark.asyncio
async def test_analyze_empty_csv_returns_400(client, monkeypatch, tmp_path: Path):
    from app import main as main_module

    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)
    fake_binary = tmp_path / "stats_core"
    fake_binary.write_text("stub")
    fake_binary.chmod(0o755)
    monkeypatch.setattr(main_module, "CORE_BINARY_PATH", fake_binary)

    class FakeProcess:
        returncode = 3

        def __init__(self):
            self.stdout = create_stream_reader(b"")
            self.stderr = create_stream_reader(
                "Пустой CSV: отсутствуют числовые значения.".encode()
            )

        async def wait(self):
            return self.returncode

    async def fake_create_subprocess_exec(*args, **kwargs):
        return FakeProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    upload_resp = await client.post(
        "/upload",
        files={"file": ("empty.csv", b"value\n", "text/csv")},
    )
    file_id = upload_resp.json()["file_id"]
    analyze_resp = await client.post(f"/analyze/{file_id}")
    assert analyze_resp.status_code == 200
    assert analyze_resp.json()["status"].startswith("failed:")


@pytest.mark.asyncio
async def test_analyze_parses_json_with_warnings(client, monkeypatch, tmp_path: Path):
    from app import main as main_module

    monkeypatch.setattr(main_module, "DATA_DIR", tmp_path)
    fake_binary = tmp_path / "stats_core"
    fake_binary.write_text("stub")
    fake_binary.chmod(0o755)
    monkeypatch.setattr(main_module, "CORE_BINARY_PATH", fake_binary)

    class FakeProcess:
        returncode = 0

        def __init__(self):
            self.stdout = create_stream_reader(
                "warning: sdk msg\n{\"count\":2,\"mean\":5.0,\"stddev\":1.0}\n".encode()
            )
            self.stderr = create_stream_reader(b"")

        async def wait(self):
            return self.returncode

    async def fake_create_subprocess_exec(*args, **kwargs):
        return FakeProcess()

    monkeypatch.setattr(asyncio, "create_subprocess_exec", fake_create_subprocess_exec)

    upload_resp = await client.post(
        "/upload",
        files={"file": ("warn.csv", b"4\n6\n", "text/csv")},
    )
    file_id = upload_resp.json()["file_id"]
    analyze_resp = await client.post(f"/analyze/{file_id}")
    assert analyze_resp.status_code == 200
    assert analyze_resp.json()["count"] == 2


@pytest.mark.asyncio
async def test_get_analyses_returns_sorted_desc(client, test_db_session):
    session = test_db_session()
    try:
        older = AnalysisResult(
            file_id="old",
            filename="old.csv",
            status="completed",
            count=1,
            mean=1.0,
            stddev=0.0,
            created_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        newer = AnalysisResult(
            file_id="new",
            filename="new.csv",
            status="completed",
            count=2,
            mean=2.0,
            stddev=0.5,
            created_at=datetime.now(timezone.utc),
        )
        session.add_all([older, newer])
        session.commit()
    finally:
        session.close()

    response = await client.get("/analyses")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload) >= 2
    assert payload[0]["file_id"] == "new"
    assert payload[1]["file_id"] == "old"
