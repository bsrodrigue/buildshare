from __future__ import annotations

import os
from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.schema import CreateSchema, DropSchema

from app.database import Base, get_db
from app.dependencies import get_storage
from app.identity.application import create_access_token
from app.infrastructure.storage import LocalStorageBackend
from app.main import app as _app
from app.models.project import Project, UserProjectProfile
from app.models.user import User, UserProfile

postgres = os.getenv("BUILDSHARE_TEST_POSTGRES")
schema = "buildshare_test_" + uuid4().hex
if postgres:
    test_engine = create_engine(
        postgres, execution_options={"schema_translate_map": {None: schema}}
    )
    if test_engine.dialect.name != "postgresql":
        raise ValueError("BUILDSHARE_TEST_POSTGRES must be a PostgreSQL URL")
else:
    test_engine = create_engine(
        "sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )


@pytest.fixture(scope="session", autouse=True)
def test_schema():
    if postgres:
        with test_engine.begin() as conn:
            conn.execute(CreateSchema(schema))
    yield
    if postgres:
        with test_engine.begin() as conn:
            conn.execute(DropSchema(schema, cascade=True))


TestSessionLocal = sessionmaker(test_engine, expire_on_commit=False)


@pytest.fixture(autouse=True)
def setup_db(monkeypatch, tmp_path) -> Generator:
    monkeypatch.setattr("app.main.init_db", lambda: None)
    monkeypatch.setattr("app.config.settings.STORAGE_LOCAL_PATH", str(tmp_path))
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def db_session() -> Generator:
    session = TestSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


@pytest.fixture
def app(db_session: Session) -> Generator:
    _app.dependency_overrides[get_db] = lambda: db_session
    _app.dependency_overrides[get_storage] = LocalStorageBackend
    yield _app
    _app.dependency_overrides.clear()


@pytest.fixture
def client(app: FastAPI) -> Generator:
    with TestClient(app) as c:
        yield c


@pytest.fixture
def register_data() -> dict[str, str]:
    return {
        "email": "test@example.com",
        "password": "TestPass123!",
        "first_name": "Test",
        "last_name": "User",
    }


@pytest.fixture
def test_user(db_session: Session) -> User:
    user = User(
        email="existing@example.com",
        first_name="Existing",
        last_name="User",
        is_verified=True,
    )
    user.set_password("Password123!")
    db_session.add(user)
    db_session.flush()

    profile = UserProfile(user_id=user.id)
    db_session.add(profile)
    db_session.flush()

    db_session.refresh(user)
    return user


@pytest.fixture
def auth_headers(test_user: User) -> dict[str, str]:
    token = create_access_token(test_user.id)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def other_user(db_session: Session) -> User:
    user = User(
        email="other@example.com",
        first_name="Other",
        last_name="User",
        is_verified=True,
    )
    user.set_password("Password123!")
    db_session.add(user)
    db_session.flush()

    profile = UserProfile(user_id=user.id)
    db_session.add(profile)
    db_session.flush()

    db_session.refresh(user)
    return user


@pytest.fixture
def other_auth_headers(other_user: User) -> dict[str, str]:
    token = create_access_token(other_user.id)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def project(db_session: Session, test_user: User) -> Project:
    project = Project(title="Test Project", description="A test project")
    db_session.add(project)
    db_session.flush()

    profile = UserProjectProfile(
        user_id=test_user.id,
        project_id=project.id,
        role=UserProjectProfile.Role.ADMIN,
    )
    db_session.add(profile)
    db_session.flush()

    db_session.refresh(project)
    return project
