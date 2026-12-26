import os
import sys
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
from typing import Generator
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.core.security import hash_password
from app.db.models.user import User
from app.db.models.location import Location
from app.db.models.category import Category

# Tests must always use an isolated test database (default: in-memory SQLite)
TEST_DB_URL = os.getenv("TEST_DATABASE_URL", "sqlite:///:memory:")

def is_safe_test_db(url: str) -> bool:
    if not url:
        return False
    u = url.lower()
    # Explicitly refuse any production indicators
    forbidden = ["supabase", "pooler", "tradecall.in", "66.116.254.122"]
    if any(f in u for f in forbidden):
        return False
    # Allow only sqlite or hosts exactly localhost / 127.0.0.1
    if u.startswith("sqlite"):
        return True
    from urllib.parse import urlparse
    try:
        parsed = urlparse(u)
        hostname = (parsed.hostname or "").lower()
        if hostname in ("localhost", "127.0.0.1"):
            return True
    except Exception:
        pass
    return False

# Absolute Safety guard: refuse to run if database points to production or remote host
if not is_safe_test_db(TEST_DB_URL):
    raise RuntimeError(
        f"CRITICAL SAFETY ERROR: Refusing to run tests against non-test database: {TEST_DB_URL}. "
        "Tests must use in-memory SQLite ('sqlite:///:memory:') or a host strictly localhost/127.0.0.1 without remote indicators."
    )

settings.DATABASE_URL = TEST_DB_URL
settings.COOKIE_SECURE = False
settings.COOKIE_DOMAIN = None

if TEST_DB_URL.startswith("sqlite"):
    engine = create_engine(
        TEST_DB_URL,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool
    )
    from sqlalchemy import event
    @event.listens_for(engine, "connect")
    def _sqlite_json_compat(dbapi_connection, connection_record):
        import json
        def json_extract_path_text(json_val, *paths):
            if not json_val:
                return None
            if isinstance(json_val, str):
                try:
                    data = json.loads(json_val)
                except Exception:
                    return None
            elif isinstance(json_val, dict):
                data = json_val
            else:
                return None
            cur = data
            for p in paths:
                if isinstance(cur, dict):
                    cur = cur.get(p)
                else:
                    return None
            return str(cur) if cur is not None else None
        dbapi_connection.create_function("json_extract_path_text", -1, json_extract_path_text)
else:
    engine = create_engine(TEST_DB_URL)

from app.core.audit import setup_audit_logging

TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
setup_audit_logging(TestingSessionLocal)



@pytest.fixture(scope="session", autouse=True)
def setup_test_environment():
    # Set test upload dir
    test_upload = "./test_uploads"
    settings.UPLOAD_DIR = test_upload
    settings.MEDIA_BASE_URL = "/uploads"
    settings.SMTP_MOCK = True
    settings.CASHFREE_MOCK = True
    settings.BREVO_API_KEY = ""  # tests must never send real email
    settings.OTP_CHANNEL = "email"
    settings.WHATSAPP_MOCK = True
    settings.WHATSAPP_ACCESS_TOKEN = ""  # tests must never call Meta Cloud API
    settings.COOKIE_SECURE = False
    settings.COOKIE_DOMAIN = None
    os.makedirs(os.path.join(test_upload, "listings"), exist_ok=True)
    yield
    import shutil
    if os.path.exists(test_upload):
        shutil.rmtree(test_upload)


@pytest.fixture(scope="function")
def db_session() -> Generator[Session, None, None]:
    from app.routers.sitemap import clear_sitemap_cache
    from app.core.type_hubs import clear_type_hub_cache

    clear_sitemap_cache()
    clear_type_hub_cache()
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def client(db_session: Session) -> Generator[TestClient, None, None]:
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def test_user(db_session: Session) -> User:
    user = User(
        name="John Doe",
        phone="9876543210",
        email="john@example.com",
        password_hash=hash_password("password123"),
        role="Owner",
        status="active"
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def inactive_user(db_session: Session) -> User:
    user = User(
        name="Banned User",
        phone="9876543211",
        email="banned@example.com",
        password_hash=hash_password("password123"),
        role="Owner",
        status="inactive"
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture
def admin_user(db_session: Session) -> User:
    admin = User(
        name="Admin Boss",
        phone="9999999999",
        email="admin@example.com",
        password_hash=hash_password("adminpass123"),
        role="Admin",
        status="active"
    )
    db_session.add(admin)
    db_session.commit()
    db_session.refresh(admin)
    return admin
