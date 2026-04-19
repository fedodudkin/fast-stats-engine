import logging
import random
import uuid
from pathlib import Path

from app.database import DATA_DIR, SessionLocal, init_db
from app.models import AnalysisResult

logger = logging.getLogger("faststats.seed")


def generate_large_csv(path: Path, rows: int = 120_000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        handle.write("value\n")
        for _ in range(rows):
            handle.write(f"{random.uniform(-1_000_000.0, 1_000_000.0):.6f}\n")


def seed_history() -> None:
    init_db()
    session = SessionLocal()
    try:
        session.add_all(
            [
                AnalysisResult(
                    file_id=uuid.uuid4().hex,
                    filename="seed_completed.csv",
                    status="completed",
                    count=120000,
                    mean=123.456,
                    stddev=78.9,
                ),
                AnalysisResult(
                    file_id=uuid.uuid4().hex,
                    filename="seed_failed.csv",
                    status="failed",
                    count=0,
                    mean=0.0,
                    stddev=0.0,
                ),
            ]
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    large_csv_path = DATA_DIR / "seed_huge.csv"
    generate_large_csv(large_csv_path, rows=120_000)
    seed_history()
    logger.info("Seed завершен. Большой CSV создан: %s", large_csv_path)


if __name__ == "__main__":
    main()
