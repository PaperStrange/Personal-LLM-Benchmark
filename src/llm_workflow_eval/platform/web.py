"""Loopback-only browser interface for the shared benchmark application service."""
from __future__ import annotations

import hmac
import json
import secrets
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .bundles import MAX_BUNDLE_BYTES

MAX_IMPORT_BYTES = MAX_BUNDLE_BYTES
ASSETS = Path(__file__).parent


def create_app(service: Any = None, data_dir: str | Path | None = None, *,
               allowed_hosts: list[str] | None = None) -> FastAPI:
    """Create the local app. Explicit host overrides are for controlled local proxies.

    Mutations require a per-process random token and a matching Origin when supplied.
    The token is only exposed through same-origin HTML; no CORS permission is granted.
    Provider credentials remain in the application service, never in page context.
    """
    owns_service = service is None
    if service is None:
        from .service import BenchmarkService
        service = BenchmarkService(data_dir=data_dir)
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            yield
        finally:
            if owns_service:
                await run_in_threadpool(service.close)

    app = FastAPI(title="Local Benchmark", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.service = service

    def temporary_root() -> Path:
        # 导入、导出的临时文件放在 DATA_DIR/tmp/，不使用系统临时目录
        root = Path(service.data_dir) / "tmp"
        root.mkdir(parents=True, exist_ok=True)
        return root
    csrf_token = secrets.token_urlsafe(32)
    hostnames = set(allowed_hosts or ["localhost", "127.0.0.1", "::1"])
    templates = Jinja2Templates(directory=str(ASSETS / "templates"))

    @app.middleware("http")
    async def local_access(request: Request, call_next):
        host = request.headers.get("host", "")
        try:
            parsed = urlsplit("//" + host)
            hostname = parsed.hostname
            parsed.port  # Reject malformed ports as well as malformed hosts.
        except ValueError:
            return JSONResponse({"detail": "Invalid Host header"}, status_code=400)
        if hostname not in hostnames or parsed.username or parsed.password or parsed.path:
            return JSONResponse({"detail": "This application only accepts configured local hosts"}, status_code=400)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            supplied_token = request.headers.get("x-csrf-token", "")
            if not hmac.compare_digest(supplied_token.encode(), csrf_token.encode()):
                return JSONResponse({"detail": "Missing or invalid request token; reload the page"}, status_code=403)
            origin = request.headers.get("origin")
            if origin and origin != f"{request.url.scheme}://{host}":
                return JSONResponse({"detail": "Cross-origin mutation rejected"}, status_code=403)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
            "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    def safe_profiles() -> list[dict]:
        # Allowlist display fields: references and resolved credentials never reach HTML.
        fields = {"id", "name", "model", "kind", "offline", "description"}
        return [{k: v for k, v in jsonable_encoder(item).items() if k in fields}
                for item in service.list_profiles()]

    def render(request: Request, name: str, **context):
        return templates.TemplateResponse(request=request, name=name, context={
            "csrf_token": csrf_token, **context,
        })

    def get_run(run_id: str):
        try:
            run = service.get_run(run_id)
        except (KeyError, FileNotFoundError):
            raise HTTPException(404, "Run not found") from None
        if not run:
            raise HTTPException(404, "Run not found")
        return jsonable_encoder(run)

    async def payload(request: Request) -> dict:
        if int(request.headers.get("content-length", "0") or 0) > 65536:
            raise HTTPException(413, "Request too large")
        body = await bounded_body(request, 65536)
        try:
            value = json.loads(body)
        except (ValueError, UnicodeDecodeError):
            raise HTTPException(400, "Expected a JSON object") from None
        if not isinstance(value, dict):
            raise HTTPException(400, "Expected a JSON object")
        return value

    async def run_config(request: Request) -> dict:
        value = await payload(request)
        allowed = {"pack_id", "provider_id", "judge_profile_id", "mode", "sample_ids",
                   "repeats", "max_tokens", "timeout_seconds", "budget_usd"}
        if set(value) - allowed:
            raise HTTPException(400, "Browser runs only accept registered components and generation limits")
        packs = {item.get("id", item.get("pack_id")) for item in jsonable_encoder(service.list_packs())}
        profiles = {item["id"] for item in safe_profiles()}
        if value.get("pack_id") not in packs or value.get("provider_id") not in profiles:
            raise HTTPException(400, "Select a registered task pack and provider")
        if value.get("judge_profile_id") is not None and value["judge_profile_id"] not in profiles:
            raise HTTPException(400, "Select a registered judge profile")
        from .contracts import RunConfig
        RunConfig.model_validate(value)
        return value

    async def bounded_body(request: Request, limit: int) -> bytes:
        result = bytearray()
        async for chunk in request.stream():
            if len(result) + len(chunk) > limit:
                raise HTTPException(413, "Request too large")
            result.extend(chunk)
        return bytes(result)

    @app.exception_handler(ValueError)
    async def invalid_value(request: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    @app.exception_handler(RuntimeError)
    async def unavailable(request: Request, exc: RuntimeError):
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.get("/", response_class=HTMLResponse)
    def index(request: Request):
        return render(request, "index.html", runs=jsonable_encoder(service.list_runs()), page="runs")

    @app.get("/new", response_class=HTMLResponse)
    def new(request: Request):
        return render(request, "new.html", packs=jsonable_encoder(service.list_packs()),
                      profiles=safe_profiles(), page="new")

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def detail(request: Request, run_id: str):
        return render(request, "run.html", run=get_run(run_id), profiles=safe_profiles(), page="detail")

    @app.get("/api/runs")
    def list_runs():
        return jsonable_encoder(service.list_runs())

    @app.get("/api/runs/{run_id}")
    def read_run(run_id: str):
        return get_run(run_id)

    @app.post("/api/preflight")
    async def preflight(request: Request):
        return jsonable_encoder(await run_in_threadpool(service.preflight, await run_config(request)))

    @app.post("/api/runs", status_code=201)
    async def start(request: Request):
        return jsonable_encoder(await run_in_threadpool(service.start, await run_config(request), background=True))

    @app.post("/api/runs/{run_id}/cancel")
    def cancel(run_id: str):
        get_run(run_id)
        return jsonable_encoder(service.cancel(run_id))

    @app.post("/api/runs/{run_id}/resume")
    def resume(run_id: str):
        get_run(run_id)
        return jsonable_encoder(service.resume(run_id, background=True))

    @app.post("/api/runs/{run_id}/grade")
    async def grade(request: Request, run_id: str):
        get_run(run_id)
        body = await payload(request)
        if set(body) - {"judge_profile"}:
            raise HTTPException(400, "Only a registered judge profile can be selected")
        profile = body.get("judge_profile")
        if profile is not None and profile not in {p["id"] for p in safe_profiles()}:
            raise HTTPException(400, "Unknown judge profile")
        return jsonable_encoder(await run_in_threadpool(service.grade, run_id, judge_profile=profile, background=True))

    @app.post("/api/import", status_code=201)
    async def import_run(request: Request):
        body = await bounded_body(request, MAX_IMPORT_BYTES)
        if not body:
            raise HTTPException(400, "Select an exported JSON bundle")
        with tempfile.TemporaryDirectory(prefix="llm-bench-import-", dir=temporary_root()) as directory:
            path = Path(directory) / "bundle.json"
            path.write_bytes(body)
            result = await run_in_threadpool(service.import_bundle, path)
        return jsonable_encoder(result)

    @app.get("/api/runs/{run_id}/export")
    def export_run(run_id: str):
        get_run(run_id)
        directory = tempfile.TemporaryDirectory(prefix="llm-bench-export-", dir=temporary_root())
        try:
            path = Path(directory.name) / "benchmark-bundle.json"
            result = service.export_bundle(run_id, path)
            return FileResponse(result or path, media_type="application/json", filename="benchmark-bundle.json",
                                background=BackgroundTask(directory.cleanup))
        except BaseException:
            directory.cleanup()
            raise

    app.mount("/static", StaticFiles(directory=ASSETS / "static"), name="static")
    return app
