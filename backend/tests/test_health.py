from collections.abc import Iterator

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import get_db
from app.main import app


def test_health_reports_ok_when_database_answers(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "accounts": "on"}


def test_health_reports_503_when_database_is_unreachable(client: TestClient) -> None:
    # Nothing listens on port 1, so every query on this session fails to connect.
    unreachable = create_engine(
        "postgresql+psycopg://nobody:nobody@127.0.0.1:1/nothing",
        connect_args={"connect_timeout": 1},
    )

    def broken_db() -> Iterator[Session]:
        with Session(unreachable) as session:
            yield session

    app.dependency_overrides[get_db] = broken_db

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "database": "unavailable",
        "accounts": "on",
    }
