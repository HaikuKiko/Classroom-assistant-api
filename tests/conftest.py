import httpx
import pytest

import core.auth
import core.rate_limit
import core.supabase
from main import create_app
from tests.fake_supabase import FakeSupabase


@pytest.fixture
def supabase() -> FakeSupabase:
    fake = FakeSupabase()
    core.supabase.use_transport(fake.transport())
    core.auth._cache.clear()
    core.rate_limit.reset_all()
    return fake


@pytest.fixture
async def client(supabase: FakeSupabase):
    """Talks to a fresh copy of our app in memory (no real network)."""
    app = create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        c.app = app  # the MCP tests start its lifespan inside the test itself
        yield c


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
