"""Sign-in, tokens, rate limit, and the guard on every staff route."""

from conftest import ADMIN, AGENT, MANAGER, login
from fastapi.routing import APIRoute

OPEN_PREFIXES = (
    "/api/public",
    "/api/health",
    "/api/auth/login",
    "/api/vapi",
    "/api/internal",
    "/api/docs",
    "/api/openapi",
)


async def test_login_and_me(client, seeded) -> None:  # noqa: ANN001
    h = await login(client, MANAGER)
    me = (await client.get("/api/auth/me", headers=h)).json()
    assert me["role"] == "manager" and "leads.read" in me["permissions"]
    assert "tools.manage" not in me["permissions"]
    bad = await client.post("/api/auth/login", json={"email": MANAGER[0], "password": "nope"})
    assert bad.status_code == 401 and bad.json()["detail"] == "Wrong email or password"
    assert (
        await client.get("/api/auth/me", headers={"Authorization": "Bearer junk"})
    ).status_code == 401


async def test_login_is_rate_limited(client, seeded) -> None:  # noqa: ANN001
    codes = [
        (
            await client.post("/api/auth/login", json={"email": AGENT[0], "password": "wrong"})
        ).status_code
        for _ in range(12)
    ]
    assert codes[-1] == 429


def all_routes(routes):  # noqa: ANN001, ANN201
    """FastAPI 0.16x wraps included routers; walk into them."""
    for r in routes:
        if isinstance(r, APIRoute):
            yield r
        elif getattr(r, "original_router", None) is not None:
            yield from all_routes(r.original_router.routes)


async def test_every_staff_route_requires_sign_in(client, seeded) -> None:  # noqa: ANN001
    checked = 0
    for route in all_routes(client.app.routes):
        if route.path.startswith(OPEN_PREFIXES):
            continue
        path = route.path.replace("{", "").replace("}", "")
        path = "/".join(
            "00000000-0000-0000-0000-000000000000" if seg.endswith("id") else seg
            for seg in path.split("/")
        )
        for method in route.methods - {"HEAD", "OPTIONS"}:
            r = await client.request(method, path)
            assert r.status_code == 401, f"{method} {route.path} answered {r.status_code}"
            checked += 1
    assert checked >= 30


async def test_roles_limit_actions(client, seeded) -> None:  # noqa: ANN001
    agent = await login(client, AGENT)
    for method, path in (
        ("POST", "/api/tools/sync"),
        ("PUT", "/api/settings/faqs"),
        ("POST", "/api/team"),
        ("POST", "/api/demo/reset"),
        ("GET", "/api/audit"),
    ):
        r = await client.request(method, path, headers=agent, json={"value": []})
        assert r.status_code in (403, 422), (path, r.status_code)
        if r.status_code == 422:
            raise AssertionError(f"{path} validated input before checking the role")
    admin = await login(client, ADMIN)
    assert (await client.get("/api/audit", headers=admin)).status_code == 200


async def test_cors_allows_only_the_site(client, seeded) -> None:  # noqa: ANN001
    ok = await client.options(
        "/api/public/config",
        headers={"Origin": "http://localhost:3000", "Access-Control-Request-Method": "GET"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    bad = await client.options(
        "/api/public/config",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in bad.headers
