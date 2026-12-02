"""The whole service: one Python program that answers people (web API) and AI assistants (MCP).

    /                 a short "it works" page
    /docs             interactive web API docs (FastAPI makes them from rest.py)
    /api/v1/...       the web API (rest.py)
    /mcp              the MCP server (mcp_server.py)
    /.well-known/oauth-protected-resource/mcp   tells assistants where to sign in

Run it on your own computer (see server/README.md):
    uv run uvicorn main:app --reload
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from core.errors import ServiceError, TooManyRequests
from core.rate_limit import AddressRateLimit
from mcp_server import mcp
from rest import router


def create_app() -> FastAPI:
    """Build the service. (A function, so tests can build a fresh one each time.)"""
    # The MCP part is a small web app of its own. Build it first.
    # - stateless_http: every request stands alone (no memory between calls), which keeps
    #   hosting simple and lets the host restart us any time.
    # - json_response: answer with plain JSON instead of a stream; our tools are quick.
    # - host="0.0.0.0": we run on a server, not only on this computer (sign-in protects us).
    mcp_app = mcp.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")
    session_manager = mcp.session_manager

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # The MCP part needs its "session manager" running while the service is up.
        async with session_manager.run():
            yield

    app = FastAPI(
        title="Classroom tools API",
        description="Make grammar quizzes and GPS tours, and save marked writing, in your own teacher account. "
                    "Sign in with a teacher's Supabase token (Authorize button).",
        version="0.1.0",
        lifespan=lifespan,
    )

    # Rate limit per internet address, before anything else runs.
    app.add_middleware(AddressRateLimit)

    @app.exception_handler(ServiceError)
    async def service_error(_: Request, error: ServiceError) -> JSONResponse:
        headers = {"Retry-After": str(error.retry_after_s)} if isinstance(error, TooManyRequests) else None
        return JSONResponse({"error": error.message}, status_code=error.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def bad_input(_: Request, error: RequestValidationError) -> JSONResponse:
        # Pydantic's checks failed (missing field, too long, a question with a wrong answer index ...).
        problems = [f"{'.'.join(str(p) for p in e['loc'][1:])}: {e['msg']}" for e in error.errors()]
        return JSONResponse({"error": "Some of what you sent isn't right.", "problems": problems}, status_code=422)

    @app.get("/", include_in_schema=False)
    async def home() -> dict:
        return {"ok": True, "web_api_docs": "/docs", "mcp": "/mcp"}

    @app.get("/health", include_in_schema=False)
    async def health() -> dict:
        # Cheap "are you awake?" for the host's health check and the keep-awake ping.
        return {"ok": True}

    app.include_router(router)

    # Everything FastAPI doesn't answer itself (/mcp and the sign-in discovery page) goes
    # to the MCP app. This must come last, after all other routes.
    app.mount("/", mcp_app)
    return app


app = create_app()
