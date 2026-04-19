from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

DATA_DIR = Path("/app/data")
DB_PATH = DATA_DIR / "faststats.db"
DATABASE_URL = f"sqlite:///{DB_PATH}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def init_db() -> None:
    """Создает директорию БД и все ORM-таблицы."""

    # Взаимодействие с SQLite происходит через SQLAlchemy ORM:
    # параметры запросов передаются безопасно, что защищает от SQL-инъекций.
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
