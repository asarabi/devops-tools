"""SQLAlchemy ORM models and SQLite engine configuration."""

import os
from sqlalchemy import (
    Column,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    event,
)
from sqlalchemy.orm import declarative_base, relationship, sessionmaker

from app.config import get_data_dir

DATA_DIR = get_data_dir()
DATABASE_URL = os.environ.get(
    "DATABASE_URL", f"sqlite:///{(DATA_DIR / 'repo_manager.db').as_posix()}"
)

engine = create_engine(
    DATABASE_URL,
    echo=False,
    connect_args={"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {},
)


@event.listens_for(engine, "connect")
def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    """Enforce foreign-key cascades and WAL concurrency on SQLite connections."""
    if DATABASE_URL.startswith("sqlite"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


SessionLocal = sessionmaker(bind=engine)
Base = declarative_base()


class Source(Base):
    __tablename__ = "sources"

    id = Column(Integer, primary_key=True)
    name = Column(String, unique=True, nullable=False)
    source_type = Column(String, nullable=False)  # gerrit or github
    url = Column(String, nullable=False)
    last_synced = Column(DateTime)
    repositories = relationship(
        "Repository", back_populates="source", cascade="all, delete-orphan", passive_deletes=True
    )


class Repository(Base):
    __tablename__ = "repositories"

    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    description = Column(Text, default="")
    state = Column(String, default="ACTIVE")  # ACTIVE, READ_ONLY, HIDDEN, ARCHIVED
    parent_project = Column(String, default="")  # Gerrit inheritance
    web_url = Column(String, default="")
    default_branch = Column(String, default="")

    source = relationship("Source", back_populates="repositories")
    branches = relationship(
        "Branch", back_populates="repository", cascade="all, delete-orphan", passive_deletes=True
    )
    permissions = relationship(
        "Permission", back_populates="repository", cascade="all, delete-orphan", passive_deletes=True
    )


class Branch(Base):
    __tablename__ = "branches"

    id = Column(Integer, primary_key=True)
    repository_id = Column(Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    name = Column(String, nullable=False)
    revision = Column(String, default="")

    repository = relationship("Repository", back_populates="branches")


class Permission(Base):
    __tablename__ = "permissions"

    id = Column(Integer, primary_key=True)
    repository_id = Column(Integer, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False)
    ref_pattern = Column(String, nullable=False)  # e.g., refs/heads/*
    permission_name = Column(String, nullable=False)  # e.g., push, read
    group_name = Column(String, nullable=False)
    action = Column(String, default="ALLOW")  # ALLOW, DENY, BLOCK

    repository = relationship("Repository", back_populates="permissions")


def init_db() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
