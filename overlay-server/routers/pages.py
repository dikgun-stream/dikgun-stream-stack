"""Page routes (dashboard / chatroom / overlays)

This module was split out of server.py. It imports server (safe: by the time
this runs, server.py has bound every global) and copies that namespace in, so
the handlers below run verbatim against the shared CONFIG/HUB/OBS/... state.
"""

import server  # noqa: F401  (namespace injection, then routers use its globals)

_globals = {k: getattr(server, k) for k in dir(server) if not k.startswith("__")}
globals().update(_globals)

from fastapi import APIRouter  # noqa: E402

router = APIRouter()


# ---------------------------------------------------------------------------- pages
@router.get("/")
async def dashboard() -> FileResponse:
    return FileResponse(PUBLIC / "dashboard.html")


@router.get("/chatroom")
async def chatroom() -> FileResponse:
    """Standalone chat window for a second monitor (not an overlay)."""
    return FileResponse(PUBLIC / "chatroom.html")


@router.get("/overlay/{name}")
async def overlay(name: str) -> FileResponse:
    path = PUBLIC / "overlays" / f"{name}.html"
    if not path.is_file():
        raise HTTPException(404, f"no overlay named '{name}'")
    return FileResponse(path)


