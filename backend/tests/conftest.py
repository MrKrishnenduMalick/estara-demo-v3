"""Test setup: a real PostgreSQL database (TEST_DATABASE_URL), migrated once, wiped between
tests. Uses a one-market slice of the real dataset (Kolkata + Howrah) for speed."""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "dataset" / "ESTARA_DEMO_DATA"
_slice = Path(tempfile.mkdtemp(prefix="estara-data-"))
(_slice / "properties_india").mkdir()
shutil.copy(DATA / "properties_india" / "properties_kolkata.json", _slice / "properties_india")

TEST_DB = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://estara:estara@localhost:5432/estara_new_test"
)
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "DATABASE_URL": TEST_DB,
        "DEMO_MODE": "true",
        "SESSION_SECRET": "test-session-secret-0123456789abcdef-xyz",
        "VAPI_WEBHOOK_SECRET": "test-vapi-secret",
        "INTERNAL_SECRET": "test-internal-secret",
        "DATASET_DIR": str(_slice),
        "CORS_ORIGINS": "http://localhost:3000",
        "SEED_ADMIN_PASSWORD": "Owner-Password-123",
        "DEMO_PASSWORD": "Demo-Password-123",
        "VAPI_PUBLIC_KEY": "",
        "VAPI_ASSISTANT_ID": "",
        "PUBLIC_BASE_URL": "",
    }
)

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from alembic import command  # noqa: E402
from app import db as dbmod  # noqa: E402
from app.main import create_app  # noqa: E402

ADMIN = ("owner@estara-demo.com", "Owner-Password-123")
MANAGER = ("manager@estara-demo.com", "Demo-Password-123")
AGENT = ("agent@estara-demo.com", "Demo-Password-123")
VAPI = {"Authorization": "Bearer test-vapi-secret"}


@pytest.fixture(scope="session")
def migrated() -> str:
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    cfg.attributes["url"] = TEST_DB
    command.upgrade(cfg, "head")
    return TEST_DB


@pytest.fixture(scope="session")
async def engine(migrated: str):  # noqa: ANN201
    eng = dbmod.make_engine(migrated)
    dbmod.set_engine(eng)
    yield eng
    await eng.dispose()


TABLES = (
    "buyer_requirements, transfer_events, notifications, knowledge_verifications, "
    "knowledge_chunks, knowledge_documents, integration_runs, integration_configs, "
    "tool_calls, call_summaries, calls, site_visits, visit_slots, follow_ups, "
    "lead_properties, lead_events, buyer_preferences, leads, property_media, import_rows, "
    "properties, import_batches, projects, developers, settings, audit_log, vapi_tools, "
    "team_members, roles"
)


@pytest.fixture
async def db(engine):  # noqa: ANN001, ANN201
    async with engine.begin() as conn:
        await conn.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    from app.properties.engine import reset_medians
    from app.sim import engine as sim

    reset_medians()
    sim._places = (0.0, [], [])
    async with dbmod.sessionmaker()() as session:
        yield session


@pytest.fixture
async def seeded(db):  # noqa: ANN001, ANN201
    """Roles, sign-ins, FAQs and the Kolkata dataset slice (no CRM history)."""
    from app.demo import seed

    await seed.seed_all(db, crm_history=False)
    return db


@pytest.fixture
async def client(engine):  # noqa: ANN001, ANN201
    from app.auth import _attempts
    from app.routers.public import _hits
    from app.vapi.gateway import _rate

    _attempts.clear()
    _hits.clear()
    _rate.clear()
    app = create_app()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        c.app = app  # type: ignore[attr-defined]
        yield c


async def login(client: AsyncClient, who: tuple[str, str]) -> dict[str, str]:
    r = await client.post("/api/auth/login", json={"email": who[0], "password": who[1]})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def vapi_message(call_id: str, *calls: tuple[str, str, dict], number: str | None = None) -> dict:
    call = {"id": call_id, "type": "inboundPhoneCall" if number else "webCall"}
    if number:
        call["customer"] = {"number": number}
    return {
        "message": {
            "type": "tool-calls",
            "call": call,
            "toolCallList": [
                {"id": cid, "type": "function", "function": {"name": name, "arguments": args}}
                for cid, name, args in calls
            ],
        }
    }
