from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from app.analysis.analyzer import AnalysisResult, analyze_directory
from app.db import Base, SessionLocal

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def fullstack_result() -> AnalysisResult:
    """Analyse the fullstack fixture repo once and share the result between tests."""
    return analyze_directory(FIXTURES / "fullstack", "fixture/fullstack")


@pytest.fixture()
def db():
    """A fresh in-memory SQLite database, wired into the app's SessionLocal."""
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    SessionLocal.configure(bind=engine)
    yield engine
    engine.dispose()
