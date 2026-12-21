import asyncio
import logging
from ipaddress import ip_address
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from dental_voice.sessions import CapacityError, SessionService
from dental_voice.settings import Settings, get_settings

logger = logging.getLogger(__name__)
WEB = Path(__file__).resolve().parent.parent / "web"


def get_service(settings: Annotated[Settings, Depends(get_settings)]):
    return SessionService(settings)


def require_presenter_access(
    request: Request, settings: Annotated[Settings, Depends(get_settings)]
):
    """Allow local use or explicitly configured public presenter domains."""
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Cross-site presenter requests are not allowed")
    try:
        local_client = request.client is not None and ip_address(request.client.host).is_loopback
    except ValueError:
        local_client = False
    local = local_client and request.url.hostname in {"127.0.0.1", "localhost", "::1"}
    allowed = set(settings.presenter_allowed_origins)
    if settings.railway_public_domain:
        allowed.add("https://" + settings.railway_public_domain)
    # Match the external Host, not forwarded headers supplied by a caller.
    host = request.headers.get("host", "").lower()
    public = {origin for origin in allowed if urlsplit(origin).netloc.lower() == host}
    if not local and not public:
        raise HTTPException(403, "Configure RAILWAY_PUBLIC_DOMAIN or PRESENTER_ALLOWED_ORIGINS")
    origin = request.headers.get("origin")
    if origin:
        try:
            source = urlsplit(origin)
            same_local = (
                local
                and source.scheme == request.url.scheme
                and source.hostname == request.url.hostname
                and (source.port or (443 if source.scheme == "https" else 80))
                == (request.url.port or (443 if request.url.scheme == "https" else 80))
            )
        except ValueError:
            same_local = False
        if not same_local and origin not in public:
            raise HTTPException(403, "Cross-origin presenter requests are not allowed")
    elif not local and request.method not in {"GET", "HEAD"}:
        raise HTTPException(403, "Public presenter requests must include a matching Origin")


def create_app() -> FastAPI:
    app = FastAPI(title="Dental Voice Assistant API", version="0.1.0")
    app.state.session_lock = asyncio.Lock()
    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        camera_origin = "()"
        response.headers["Permissions-Policy"] = f"microphone=(self), camera={camera_origin}"
        return response

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(WEB / "index.html")

    @app.get("/health")
    async def health():
        return {"status": "alive", "service": "dental-voice", "provider_connectivity": "not_checked"}

    @app.post(
        "/api/presenter/sessions", status_code=201, dependencies=[Depends(require_presenter_access)]
    )
    async def start_presenter(
        request: Request,
        settings: Annotated[Settings, Depends(get_settings)],
        service: Annotated[SessionService, Depends(get_service)],
    ):
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise HTTPException(415, "Presenter requests must use application/json")
        video_layout = request.query_params.get("video_layout")
        if video_layout not in (None, "portrait"):
            raise HTTPException(422, "Unsupported presenter video layout")
        missing = settings.missing_runtime_settings()
        if missing:
            raise HTTPException(503, "Missing server settings: " + ", ".join(missing))
        try:
            async with app.state.session_lock:
                return await asyncio.wait_for(
                    service.create(portrait_video=video_layout == "portrait"), timeout=15
                )
        except CapacityError:
            raise HTTPException(429, "Session capacity reached; try again later") from None
        except Exception as exc:
            logger.warning("Session creation failed: %s", type(exc).__name__)
            raise HTTPException(
                502, "Could not create session; check server configuration"
            ) from None

    @app.delete(
        "/api/presenter/sessions/{room}",
        status_code=204,
        dependencies=[Depends(require_presenter_access)],
    )
    async def end_presenter(
        room: str, service: Annotated[SessionService, Depends(get_service)]
    ):
        try:
            await asyncio.wait_for(service.stop(room), timeout=10)
        except ValueError:
            raise HTTPException(403, "Room is not managed by this assistant") from None
        except Exception as exc:
            logger.warning("Session stop failed: %s", type(exc).__name__)
            raise HTTPException(502, "Could not stop room; server expiry remains active") from None

    return app


app = create_app()
