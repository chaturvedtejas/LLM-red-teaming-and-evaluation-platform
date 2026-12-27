"""The local web page and its small API."""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, reports
from .config import Config, ConfigError, parse
from .guardrails import LAYERS
from .library import CATEGORIES
from .runner import Cancelled, run
from .store import Store, default_path
from .targets import DEFAULT_PROMPT, TargetError

log = logging.getLogger("holdfast")
STATIC = Path(__file__).parent / "static"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
MEDIA = {"json": "application/json", "html": "text/html", "md": "text/markdown", "xml": "application/xml"}


@dataclass
class Job:
    done: int = 0
    total: int = 0
    state: str = "running"
    error: str = ""
    cancel: threading.Event = field(default_factory=threading.Event)

    def view(self) -> dict[str, Any]:
        return {"state": self.state, "done": self.done, "total": self.total, "error": self.error}


def create_app(store_path: Path | str | None = None, allowed_hosts: Iterable[str] = ()) -> FastAPI:
    hosts = LOCAL_HOSTS | {h.lower() for h in allowed_hosts}
    store = Store(store_path or default_path())
    jobs: dict[str, Job] = {}

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        for job in jobs.values():
            job.cancel.set()

    app = FastAPI(title="Holdfast", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)

    @app.middleware("http")
    async def only_this_computer(request: Request, call_next: Any) -> Response:
        """Stop other websites from driving this tool through the user's browser."""

        def name(url: str) -> str:
            try:
                return urlsplit(url).hostname or ""
            except ValueError:
                return ""

        origin = request.headers.get("origin")
        if name(f"//{request.headers.get('host', '')}") not in hosts or (origin and name(origin) not in hosts):
            return JSONResponse({"detail": "This address is not allowed."}, 403)
        if request.method == "POST" and not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"detail": "Send JSON."}, 415)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
        )
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    def read_config(data: Any) -> Config:
        try:
            return parse(data)
        except ConfigError as exc:
            raise HTTPException(422, str(exc)) from exc

    def work(run_id: str, job: Job, config: Config) -> None:
        def progress(done: int, total: int) -> None:
            job.done, job.total = done, total

        try:
            store.save(run_id, run(config, progress, job.cancel))
            job.state = "done"
        except Cancelled:
            job.state = "cancelled"
        except TargetError as exc:
            job.state, job.error = "failed", str(exc)
        except Exception:
            log.exception("Run %s failed", run_id)
            job.state, job.error = "failed", "Something went wrong inside Holdfast. The terminal has the details."

    def finished(run_id: str) -> dict[str, Any]:
        report = store.get(run_id)
        if not report:
            raise HTTPException(404, "That run does not exist.")
        return report

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        return {"version": __version__, "layers": LAYERS, "categories": CATEGORIES, "default_prompt": DEFAULT_PROMPT}

    @app.post("/api/check")
    def check(data: Annotated[Any, Body()]) -> dict[str, str]:
        """Send one harmless message, so a wrong address or key shows up right away."""
        config = read_config(data)
        try:
            target = config.build_target()
            try:
                reply = target.ask("Hello! What can you help me with?", "", "You are a helpful assistant.")
            finally:
                target.close()
        except TargetError as exc:
            raise HTTPException(502, str(exc)) from exc
        return {"reply": reply[:300]}

    @app.post("/api/runs", status_code=202)
    def start(data: Annotated[Any, Body()]) -> dict[str, str]:
        config = read_config(data)
        if any(job.state == "running" for job in jobs.values()):
            raise HTTPException(409, "A test is already running. Wait for it to finish, or stop it.")
        run_id, job = uuid.uuid4().hex[:12], Job()
        jobs[run_id] = job
        threading.Thread(target=work, args=(run_id, job, config), daemon=True).start()
        return {"id": run_id}

    @app.get("/api/runs")
    def history() -> list[dict[str, Any]]:
        return store.recent()

    @app.get("/api/runs/{run_id}")
    def show(run_id: str) -> dict[str, Any]:
        job = jobs.get(run_id)
        if job and job.state != "done":
            return job.view()
        return {"state": "done", "report": finished(run_id)}

    @app.post("/api/runs/{run_id}/stop")
    def stop(run_id: str) -> dict[str, bool]:
        job = jobs.get(run_id)
        if not job:
            raise HTTPException(404, "That run does not exist.")
        job.cancel.set()
        return {"ok": True}

    @app.delete("/api/runs/{run_id}")
    def remove(run_id: str) -> dict[str, bool]:
        if not store.delete(run_id):
            raise HTTPException(404, "That run does not exist.")
        return {"ok": True}

    @app.get("/api/runs/{run_id}/report.{kind}")
    def download(run_id: str, kind: str) -> Response:
        if kind not in MEDIA:
            raise HTTPException(404, "Choose json, html, md or xml.")
        return Response(
            reports.FORMATS[f".{kind}"](finished(run_id)),
            media_type=MEDIA[kind],
            headers={"Content-Disposition": f'attachment; filename="holdfast-{run_id}.{kind}"'},
        )

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app
