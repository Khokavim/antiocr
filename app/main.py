import asyncio
import logging
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import Settings, get_settings
from .layout import AnswerRegion, build_answer_layout, selected_choice
from .models import AnswerRequest, AnswerResult, RoundCreated
from .questions import Question, choose_question
from .rendering import RenderProfile, render_frames
from .security import InvalidToken, make_token, session_digest, verify_token
from .store import (
    MemoryStore,
    RedisStore,
    RoundAlreadyStreamed,
    RoundMissing,
    RoundNotStarted,
    StateStore,
)

BASE_DIR = Path(__file__).resolve().parent.parent
SESSION_COOKIE = "tg_session"
logger = logging.getLogger(__name__)


def _client_ip(request: Request) -> str:
    # Uvicorn/Starlette resolves trusted proxy headers into request.client.
    # Reading X-Forwarded-For directly would let untrusted clients spoof buckets.
    return request.client.host if request.client else "unknown"


def _session_id(request: Request) -> tuple[str, bool]:
    existing = request.cookies.get(SESSION_COOKIE)
    if existing and 20 <= len(existing) <= 128:
        return existing, False
    return secrets.token_urlsafe(32), True


def _set_session_cookie(
    response: Response, session_id: str, settings: Settings
) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session_id,
        max_age=86_400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
    )


def _valid_origin(origin: str | None, settings: Settings) -> bool:
    return bool(origin and origin.rstrip("/") in settings.origin_set)


def _risk_label(elapsed_ms: int) -> str:
    if elapsed_ms < 1_500:
        return "high"
    if elapsed_ms < 3_000:
        return "elevated"
    return "normal"


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or get_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if config.state_backend == "redis":
            store: StateStore = RedisStore(config.redis_url)
            await store.ping()  # fail closed if production state is unavailable
        else:
            store = MemoryStore()
        application.state.store = store
        yield
        await store.close()

    application = FastAPI(title="Trivia Guard", version="1.0.0", lifespan=lifespan)
    application.mount(
        "/static", StaticFiles(directory=BASE_DIR / "static"), name="static"
    )

    @application.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = (
            "camera=(), microphone=(), geolocation=()"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
            "connect-src 'self' ws: wss:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )
        return response

    @application.get("/", include_in_schema=False)
    async def index(request: Request):
        session_id, created = _session_id(request)
        response = FileResponse(BASE_DIR / "static" / "index.html")
        if created:
            _set_session_cookie(response, session_id, config)
        return response

    @application.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "state_backend": config.state_backend}

    @application.post("/api/rounds", response_model=RoundCreated, status_code=201)
    async def create_round(request: Request, response: Response):
        if not _valid_origin(request.headers.get("origin"), config):
            raise HTTPException(403, "origin not allowed")
        session_id, created = _session_id(request)
        session_hash = session_digest(session_id, config.app_secret)
        store: StateStore = request.app.state.store
        if not await store.allow(f"new:ip:{_client_ip(request)}", 20, 60):
            raise HTTPException(429, "too many rounds")
        if not await store.allow(f"new:session:{session_hash}", 10, 60):
            raise HTTPException(429, "too many rounds")

        question = choose_question()
        round_id = secrets.token_urlsafe(18)
        render_seed = secrets.randbits(63)
        layout = build_answer_layout(render_seed)
        state: dict[str, Any] = {
            "correct_index": question.correct_index,
            "prompt": question.prompt,
            "answers": list(question.answers),
            "session_hash": session_hash,
            "seed": render_seed,
            "answer_regions": [region.to_state() for region in layout],
            "stream_claimed": False,
            "started_at_ms": None,
            "deadline_ms": None,
        }
        await store.create_round(round_id, state, config.round_ttl_seconds)
        ticket_claims = {"kind": "stream", "rid": round_id, "sid": session_hash}
        submit_claims = {"kind": "submit", "rid": round_id, "sid": session_hash}
        payload = RoundCreated(
            round_id=round_id,
            websocket_ticket=make_token(
                ticket_claims, config.app_secret, config.round_ttl_seconds
            ),
            submission_token=make_token(
                submit_claims, config.app_secret, config.round_ttl_seconds
            ),
            duration_ms=config.round_seconds * 1000,
        )
        if created:
            _set_session_cookie(response, session_id, config)
        return payload

    @application.websocket("/ws/rounds/{round_id}")
    async def stream_round(websocket: WebSocket, round_id: str):
        if not _valid_origin(websocket.headers.get("origin"), config):
            await websocket.close(code=1008, reason="origin not allowed")
            return
        session_id = websocket.cookies.get(SESSION_COOKIE, "")
        if not session_id:
            await websocket.close(code=1008, reason="session required")
            return
        await websocket.accept()
        try:
            auth = await asyncio.wait_for(websocket.receive_json(), timeout=3)
            claims = verify_token(
                str(auth.get("ticket", "")), config.app_secret, "stream"
            )
            expected_sid = session_digest(session_id, config.app_secret)
            if claims.get("rid") != round_id or claims.get("sid") != expected_sid:
                raise InvalidToken("ticket binding mismatch")
            store: StateStore = websocket.app.state.store
            state = await store.claim_round(round_id, config.round_ttl_seconds)
            question = Question(
                state["prompt"], tuple(state["answers"]), int(state["correct_index"])
            )
            profile = RenderProfile(
                glyph_gap_probability=config.glyph_gap_probability,
                decoy_stroke_probability=config.decoy_stroke_probability,
                occlusion_probability=config.occlusion_probability,
                temporal_split_probability=config.temporal_split_probability,
                glyph_synthesis_strength=config.glyph_synthesis_strength,
            )
            frames = await asyncio.to_thread(
                render_frames,
                question,
                config.frame_count,
                int(state["seed"]),
                config.font_path,
                profile,
                tuple(
                    AnswerRegion.from_state(region)
                    for region in state["answer_regions"]
                ),
            )
            # Rendering is completed before the atomic start so players receive
            # the full configured answer window even on a busy server.
            state = await store.start_round(
                round_id, config.round_seconds * 1000, config.round_ttl_seconds
            )
            await websocket.send_json(
                {
                    "type": "start",
                    "frame_count": len(frames),
                    "frame_interval_ms": config.frame_interval_ms,
                    "duration_ms": config.round_seconds * 1000,
                }
            )
            for frame in frames:
                await websocket.send_bytes(frame)
                await asyncio.sleep(config.frame_interval_ms / 1000)
            await websocket.send_json({"type": "complete"})
        except (
            InvalidToken,
            RoundMissing,
            RoundAlreadyStreamed,
            asyncio.TimeoutError,
            KeyError,
            ValueError,
        ):
            await websocket.close(code=1008, reason="invalid or expired round")
        except WebSocketDisconnect:
            return

    @application.post("/api/rounds/{round_id}/answer", response_model=AnswerResult)
    async def submit_answer(round_id: str, answer: AnswerRequest, request: Request):
        if not _valid_origin(request.headers.get("origin"), config):
            raise HTTPException(403, "origin not allowed")
        if request.headers.get("x-trivia-client") != "web-v2":
            raise HTTPException(403, "client header required")
        session_id, _ = _session_id(request)
        expected_sid = session_digest(session_id, config.app_secret)
        try:
            claims = verify_token(answer.submission_token, config.app_secret, "submit")
        except InvalidToken as exc:
            raise HTTPException(401, str(exc)) from exc
        if claims.get("rid") != round_id or claims.get("sid") != expected_sid:
            raise HTTPException(401, "token binding mismatch")

        store: StateStore = request.app.state.store
        if not await store.allow(f"answer:session:{expected_sid}", 20, 60):
            raise HTTPException(429, "too many submissions")
        try:
            pending_state = await store.get_round(round_id)
        except RoundMissing as exc:
            raise HTTPException(409, "round already used or expired") from exc
        if pending_state.get("started_at_ms") is None:
            raise HTTPException(409, "round has not started")
        choice_index = selected_choice(
            pending_state["answer_regions"], answer.x, answer.y
        )
        if choice_index is None:
            raise HTTPException(422, "selection was outside an answer card")
        try:
            state = await store.consume_round(round_id)
        except RoundNotStarted as exc:
            raise HTTPException(409, "round has not started") from exc
        except RoundMissing as exc:
            raise HTTPException(409, "round already used or expired") from exc
        if state.get("session_hash") != expected_sid:
            raise HTTPException(401, "session binding mismatch")

        now_ms = int(time.time() * 1000)
        elapsed_ms = max(0, now_ms - int(state["started_at_ms"]))
        if now_ms > int(state["deadline_ms"]) + config.deadline_grace_ms:
            raise HTTPException(408, "answer deadline exceeded")
        risk = _risk_label(elapsed_ms)
        logger.info(
            "round_answered round_id=%s elapsed_ms=%s risk=%s",
            round_id,
            elapsed_ms,
            risk,
        )
        return AnswerResult(
            correct=choice_index == int(state["correct_index"]),
            elapsed_ms=elapsed_ms,
        )

    @application.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    return application


app = create_app()
