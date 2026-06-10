"""Create all database tables and seed the default config row."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.database import Base, engine, SessionLocal
from backend.models import Config


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    print("All tables created.")

    with SessionLocal() as db:
        existing = db.query(Config).first()
        if not existing:
            db.add(Config())
            db.commit()
            print("Default config row seeded.")
        else:
            print("Config row already exists — skipped.")

    print("Database initialized successfully.")


if __name__ == "__main__":
    init_db()
