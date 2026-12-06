"""Every write route (POST/PUT/DELETE) and the sensitive GETs need the demo access code (guard.require_code)."""
from __future__ import annotations

from fastapi.routing import APIRoute

from app import guard, main

SENSITIVE_GETS = {"/api/calls", "/api/calls/{call_id}", "/api/calls/{call_id}/recording", "/api/audit", "/api/approvals"}


def _routes(routes=None):
    """APIRoutes of the app, including routers mounted with include_router (FastAPI 0.165 wraps those)."""
    for r in main.app.routes if routes is None else routes:
        if isinstance(r, APIRoute):
            yield r
        elif getattr(r, "original_router", None) is not None:
            yield from _routes(r.original_router.routes)


def _guarded(route: APIRoute) -> bool:
    def walk(dep) -> bool:
        return dep.call is guard.require_code or any(walk(d) for d in dep.dependencies)
    return walk(route.dependant)


def test_every_write_route_needs_the_code():
    routes = list(_routes())
    writes = [r for r in routes if r.methods & {"POST", "PUT", "DELETE", "PATCH"}]
    assert len(writes) >= 20  # sanity: the routers are mounted
    missing = [f"{sorted(r.methods)} {r.path}" for r in writes if not _guarded(r)]
    assert not missing, f"write routes without Depends(guard.require_code): {missing}"


def test_sensitive_gets_need_the_code():
    routes = {r.path: r for r in _routes() if "GET" in r.methods}
    missing = [p for p in SENSITIVE_GETS if p not in routes or not _guarded(routes[p])]
    assert not missing, missing
