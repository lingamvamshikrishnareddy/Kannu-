import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text

from .api import auth, devices, entry, gateway, monitor, settings
from .core.config import get_settings
from .core.db import SessionLocal
from .services import jobs
from .services.hub import hub

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    hub.loop = asyncio.get_running_loop()
    tasks = jobs.start()
    yield
    for t in tasks:
        t.cancel()


conf = get_settings()
prod = conf.environment == "production"
app = FastAPI(
    title="Pehrio",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None if prod else "/api/docs",
    redoc_url=None,
    openapi_url=None if prod else "/api/openapi.json",
)


@app.middleware("http")
async def headers(request: Request, call_next):
    r = await call_next(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["X-Frame-Options"] = "DENY"
    r.headers["Referrer-Policy"] = "same-origin"
    r.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    if request.url.path.startswith("/api/"):
        r.headers.setdefault("Cache-Control", "no-store")
    elif prod or conf.static_dir:
        r.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self' ws: wss:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
        )
    if conf.cookie_secure:
        r.headers["Strict-Transport-Security"] = "max-age=31536000"
    return r


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    """One readable sentence instead of a list of internals. Never echoes what was typed (passwords)."""
    e = exc.errors()[0]
    field = str(e["loc"][-1]).replace("_", " ") if e.get("loc") else "Input"
    msg = str(e.get("msg", "is not valid")).removeprefix("Value error, ")
    return JSONResponse({"detail": f"{field.capitalize()}: {msg}"}, status_code=422)


api = APIRouter(prefix="/api")
for r in (auth.router, settings.router, devices.router, monitor.router, entry.router, gateway.router):
    api.include_router(r)


@api.get("/health")
def health():
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok"}


@api.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def missing(path: str):
    return JSONResponse({"detail": "Not found"}, status_code=404)


app.include_router(api)

if conf.static_dir:
    root = conf.static_dir.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    def web(path: str):
        file = (root / path).resolve()
        if path and file.is_relative_to(root) and file.is_file():
            cache = "public, max-age=31536000, immutable" if path.startswith("assets/") else "no-cache"
            return FileResponse(file, headers={"Cache-Control": cache})
        return FileResponse(root / "index.html", headers={"Cache-Control": "no-cache"})
