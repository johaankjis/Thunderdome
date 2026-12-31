import asyncio
import json
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal

from fastapi import FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException

from .exports import register_exports
from .live import LiveController
from .patches import parse_patch, ungraded_files
from .records import scoreboard
from .remote import FILES, MAX_CHUNK, NO_STORE, WORKER_MODES, Claim, Finish, Heartbeat, RemoteController
from .storage import TERMINAL, Database, Problem, database_path, require_public

Kind = Literal["official", "experiment", "sample"]
Status = Literal["pending", "running", "grading", "finished", "no_contest"]
BugType = Literal["python", "frontend", "data", "config", "other"]
Cursor = Annotated[int, Query(ge=0)]
StandinScript = Literal["good", "wrong", "crash", "slow", "login", "usage_limit", "setup_failure", "review"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class BugInput(Input):
    title: str = Field(min_length=1, max_length=200)
    type: BugType
    report: str = Field(min_length=1, max_length=20000)


class FighterInput(Input):
    tool: str = Field(pattern=r"^[a-z0-9-]{1,40}$")
    tool_name: str = Field(min_length=1, max_length=60)


class StandinInput(Input):
    a: StandinScript
    b: StandinScript


class FightInput(Input):
    bug_id: str
    kind: Kind
    limit_ms: int = Field(ge=1000, le=600000)
    a: FighterInput
    b: FighterInput
    standin: StandinInput | None = None


class ReviewInput(Input):
    corner: Literal["a", "b"]
    review: int = Field(ge=0, le=100)
    ruling: Literal["foul", "allowed"]
    patch_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    note: str | None = Field(default=None, max_length=500)


class NoContestInput(Input):
    reason: str = Field(min_length=1, max_length=500)


def error(status, code, message, **details):
    return JSONResponse({"error": {"code": code, "message": message, **details}}, status_code=status)


def stream_cursor(request, after):
    value = request.headers.get("last-event-id")
    if value is None or value == "":
        return after
    if not re.fullmatch(r"[0-9]+", value):
        raise Problem(422, "validation_error", "Last-Event-ID must be a nonnegative integer")
    # SQLite row IDs are signed 64-bit. A larger cursor matches no events.
    value = value.lstrip("0") or "0"
    return max(after, int(value[:20]))


def static_response(directory, raw_path):
    path = PurePosixPath(raw_path)
    if directory is None or path.is_absolute() or ".." in path.parts or "\\" in raw_path:
        raise Problem(404, "not_found", "No page with that path")
    for candidate in (directory / path, directory / "index.html"):
        try:
            candidate = candidate.resolve()
        except (OSError, RuntimeError, ValueError):
            continue
        if not candidate.is_relative_to(directory):
            raise Problem(404, "not_found", "No page with that path")
        if candidate.is_file():
            return FileResponse(candidate)
    raise Problem(404, "not_found", "No page with that path")


def create_app(*, live_directory=None, live_command=None, live_timing=None, worker_timing=None):
    database = Database(database_path())
    token = os.environ.get("TD_OWNER_TOKEN", "")
    key = os.environ.get("TD_WORKER_KEY", "")
    mode = os.environ.get("TD_LIVE_FIGHTS")
    remote = mode in WORKER_MODES
    if remote:
        if len(key) < 32 or secrets.compare_digest(key.encode(), token.encode()):
            raise RuntimeError("Worker mode requires a separate TD_WORKER_KEY of at least 32 characters")
        live = RemoteController(database, WORKER_MODES[mode], timing=worker_timing)
    else:
        live = LiveController(database, mode, directory=live_directory, command=live_command, timing=live_timing)
    static = os.environ.get("TD_STATIC_DIR")
    directory = Path(static).resolve() if static else None

    @asynccontextmanager
    async def lifespan(_app):
        await run_in_threadpool(live.initialize)
        exports.start()
        try:
            yield
        finally:
            await run_in_threadpool(live.shutdown)
            await run_in_threadpool(exports.stop)

    app = FastAPI(
        lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False,
    )
    app.state.database = database

    @app.middleware("http")
    async def owner_auth(request, call_next):
        path = request.url.path
        under_api = path == "/api" or path.startswith("/api/")
        under_worker = path == "/api/worker" or path.startswith("/api/worker/")
        if under_worker:
            supplied = request.headers.get("x-thunderdome-worker", "")
            if not remote:
                response = error(503, "worker_disabled", "Worker mode is disabled")
            elif not secrets.compare_digest(key.encode(), supplied.encode()):
                response = error(401, "unauthorized", "A valid worker key is required")
            else:
                response = await call_next(request)
            response.headers.update(NO_STORE)
            return response
        under_owner = path == "/api/owner" or path.startswith("/api/owner/")
        if under_owner or (under_api and request.method != "GET"):
            if len(token) < 32:
                return error(503, "owner_access_disabled", "Owner access is disabled")
            supplied = request.headers.get("x-thunderdome-owner")
            if supplied is None:
                scheme, _, value = request.headers.get("authorization", "").partition(" ")
                supplied = value if scheme.lower() == "bearer" else ""
            if not secrets.compare_digest(token.encode(), supplied.encode()):
                return error(401, "unauthorized", "A valid owner token is required")
        return await call_next(request)

    @app.exception_handler(Problem)
    async def problem_handler(_request, exc):
        return error(exc.status, exc.code, str(exc), **exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(_request, _exc):
        return error(422, "validation_error", "The request did not match the expected format")

    @app.exception_handler(HTTPException)
    async def http_handler(_request, exc):
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        response = error(exc.status_code, code, str(exc.detail))
        response.headers.update(exc.headers or {})
        return response

    @app.exception_handler(Exception)
    async def unexpected_error(request, _exc):
        response = error(500, "internal_error", "The server could not complete this request")
        if request.url.path.startswith("/api/worker/"):
            response.headers.update(NO_STORE)
        return response

    @app.get("/api/health")
    def health():
        return {"status": "ok", "live_fights_enabled": live.mode != "off", "contract_version": 7,
                "live_mode": live.mode, "active_fight_id": live.active_id()}

    if remote:
        @app.post("/api/worker/claim")
        def claim(body: Claim):
            return live.claim(body)

        @app.post("/api/worker/jobs/{job_id}/heartbeat")
        def heartbeat(job_id: str, body: Heartbeat, request: Request):
            return live.heartbeat(job_id, request.headers.get("x-thunderdome-claim", ""), body)

        @app.put("/api/worker/jobs/{job_id}/files/{name:path}")
        async def upload(job_id: str, name: str, offset: Cursor, request: Request):
            if name not in FILES:
                raise Problem(404, "not_found", "No file with that name")
            data = bytearray()
            async for chunk in request.stream():
                if len(data) + len(chunk) > MAX_CHUNK:
                    raise Problem(413, "too_large", "The chunk is too large")
                data.extend(chunk)
            return await run_in_threadpool(
                live.upload, job_id, request.headers.get("x-thunderdome-claim", ""), name, offset, bytes(data),
            )

        @app.post("/api/worker/jobs/{job_id}/finish")
        def finish(job_id: str, body: Finish, request: Request):
            return live.report(job_id, request.headers.get("x-thunderdome-claim", ""), body)

    @app.get("/api/owner/options")
    def owner_options():
        return JSONResponse(live.options(), headers=NO_STORE)

    @app.get("/api/owner/fights/{fight_id}/patch/{corner}")
    def original_patch(fight_id: str, corner: Literal["a", "b"]):
        with database.transaction() as db:
            database.require_fight(db, fight_id)
        contents = live.original_patch(fight_id, corner)
        if contents is None:
            raise Problem(404, "not_found", "This server does not have that patch")
        return Response(contents, media_type="application/octet-stream", headers={
            "Content-Disposition": f'attachment; filename="patch-{corner}.diff"', "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff"})

    @app.get("/api/owner/fights/{fight_id}/review")
    def private_review(fight_id: str):
        """What the owner has to see before ruling, and every ruling so far."""
        corners = {}
        with database.transaction() as db:
            fight = database.fight(db, fight_id)
            rulings = database.rulings(db, fight_id)
            for key, corner in fight["corners"].items():
                corners[key] = None
                if not corner["reviews"]:
                    continue
                shown = corners[key] = {"patch_sha256": None, "problem": None, "files": [], "complete": False}
                try:
                    contents, digest = database.reviewed_patch(db, fight_id, key, live)
                    files, cut = ungraded_files(parse_patch(contents.decode("utf-8", "surrogateescape")))
                    shown.update(patch_sha256=digest, files=files, complete=not cut)
                except Problem as problem:
                    shown["problem"] = {"code": problem.code, "message": str(problem)}
                except (ValueError, IndexError):
                    shown["problem"] = {"code": "unreadable", "message": "Code cannot read this patch. Open the original"}
        return JSONResponse({"fight_id": fight_id, "corners": corners, "rulings": rulings},
                            headers={"Cache-Control": "no-store"})

    exports = register_exports(app, database)

    @app.get("/api/fights")
    def fights(kind: Kind | None = None, status: Status | None = None,
               limit: Annotated[int, Query(ge=1, le=100)] = 50):
        with database.transaction() as db:
            return {"fights": database.list_fights(db, kind, status, limit, summary=True)}

    @app.get("/api/fights/{fight_id}")
    def fight(fight_id: str):
        with database.transaction() as db:
            return database.fight(db, fight_id)

    @app.get("/api/fights/{fight_id}/events")
    def events(fight_id: str, after: Cursor = 0):
        with database.transaction() as db:
            database.require_fight(db, fight_id)
            return {"events": database.events(db, fight_id, after)}

    @app.get("/api/fights/{fight_id}/events/stream")
    def stream(fight_id: str, request: Request, after: Cursor = 0):
        initial = stream_cursor(request, after)
        with database.transaction() as db:
            database.require_fight(db, fight_id)

        def batch(cursor):
            with database.transaction() as db:
                status = database.require_fight(db, fight_id)["status"]
                events = database.events(db, fight_id, cursor, limit=256)
                return events, status in TERMINAL and len(events) < 256

        async def frames():
            cursor = initial
            while not await request.is_disconnected():
                events, over = await run_in_threadpool(batch, cursor)
                for item in events:
                    cursor = item["id"]
                    yield f"id: {cursor}\nevent: fight_event\ndata: {json.dumps(item)}\n\n"
                if over:
                    yield "event: end\ndata: {}\n\n"
                    return
                if len(events) < 256:
                    await asyncio.sleep(0.25)

        return StreamingResponse(frames(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.get("/api/fights/{fight_id}/replay")
    def replay(fight_id: str):
        with database.transaction() as db:
            fight = database.fight(db, fight_id)
            if fight["status"] not in TERMINAL:
                raise Problem(409, "not_finished", "This fight has not ended yet")
            return {"fight": fight, "events": database.events(db, fight_id)}

    @app.get("/api/scoreboard")
    def scores(kind: Kind = "official"):
        if kind == "experiment":
            raise Problem(400, "not_scored", "Experiments are not scored")
        with database.transaction() as db:
            finished = database.list_fights(db, kind, "finished", summary=True)
            cancelled = database.list_fights(db, kind, "no_contest", summary=True)
        return scoreboard(kind, finished + cancelled)

    @app.post("/api/bugs", status_code=201)
    def add_bug(body: BugInput):
        return database.create_bug(body.model_dump())

    @app.post("/api/fights", status_code=201)
    def add_fight(body: FightInput):
        if "standin" in body.model_fields_set and (body.kind != "sample" or body.standin is None):
            raise Problem(422, "validation_error", "Stand-in scripts are only allowed for sample fights")
        return database.create_fight(body.model_dump())

    @app.post("/api/fights/{fight_id}/start", status_code=202)
    def start(fight_id: str):
        return live.start(fight_id)

    @app.post("/api/fights/{fight_id}/cancel", status_code=202)
    def cancel(fight_id: str):
        return live.cancel(fight_id)

    @app.post("/api/fights/{fight_id}/no-contest")
    def no_contest(fight_id: str, body: NoContestInput):
        with database.transaction(write=True) as db:
            if database.require_fight(db, fight_id)["stage"] is not None:
                raise Problem(409, "fight_active", "Cancel this fight before marking it a no contest")
            require_public(body.reason)
            database.transition(db, fight_id, "no_contest", reason=body.reason)
            return database.fight(db, fight_id)

    @app.post("/api/fights/{fight_id}/review")
    def review(fight_id: str, body: ReviewInput):
        with database.transaction(write=True) as db:
            database.rule(db, fight_id, body.corner, body.review, body.ruling, body.note, body.patch_sha256, live)
            return database.fight(db, fight_id)

    @app.get("/{path:path}", include_in_schema=False)
    @app.head("/{path:path}", include_in_schema=False)
    def frontend(path: str):
        if path == "api" or path.startswith("api/"):
            raise Problem(404, "not_found", "No API route with that path")
        return static_response(directory, path)

    return app
