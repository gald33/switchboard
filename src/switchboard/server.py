"""FastAPI application exposing the Switchboard hub over HTTP.

Run it with::

    switchboard serve --db ./switchboard.db --token "$SWITCHBOARD_TOKEN"

Auth is one optional shared bearer token, and it is a perimeter rather than
authorization: every admitted caller can reach every room whose identifier it
knows. Do not expose a hub publicly without one set.

What protects a room is not the hub. A room identifier is
``hash(workspace_token)`` — unguessable unless someone tells you — and its
contents are sealed with a key the hub never receives. See ``auth.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Sequence

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import __version__, manyrooms, rooms, writekey
from .auth import Perimeter
from .config import (
    DEFAULT_AGENT_TTL,
    DEFAULT_BOARD_TTL,
    DEFAULT_LEASE_TTL,
    DEFAULT_MESSAGE_TTL,
    MAX_AGENT_TTL,
    MAX_AWAY_SECONDS,
    MAX_BOARD_TTL,
    MAX_CONCURRENT_ROOM_READS,
    MAX_LEASE_TTL,
    MAX_MESSAGE_TTL,
    MAX_ROOMS_PER_CALL,
    MAX_WAIT_SECONDS,
    POLL_INTERVAL_SECONDS,
    ROOM_READ_QUEUE_SECONDS,
    ROOM_READ_RETRY_SECONDS,
    ServerConfig,
    clamp_ttl,
)
from .load import CLASS_ADMIT, CLASS_READ, CLASS_WRITE, Admission, LoadMeter, Rejected
from .notify import Notifier
from .store import (
    Agent,
    BoardEntry,
    Lease,
    LeaseConflict,
    Message,
    NotLeaseHolder,
    Store,
    StoreError,
)

#: Reported in `GET /health` and the OpenAPI schema. Reuses the package's own
#: __version__ rather than a second hardcoded copy — this project has hit that
#: exact class of drift bug (two independently-maintained copies of one value)
#: more than once already.
API_VERSION = __version__

#: The largest `POST /messages` body the hub accepts, counted in bytes as received, so
#: after sealing and JSON escaping. Non-ASCII text can grow more than fivefold
#: on the way to the wire, and this leaves room for that on the largest tool
#: call the bridge accepts.
MAX_BODY_BYTES = 32 * 1024 * 1024
#: The same for a blackboard write, which is larger because a session handoff
#: puts a whole compressed transcript on the board as one value.
MAX_BOARD_BODY_BYTES = 64 * 1024 * 1024
#: The same for every other route, none of which carries content. A body over
#: this size is "large": it takes one of the turns below, and a write that large
#: is not echoed back to whoever sent it.
MAX_OTHER_BODY_BYTES = 1024 * 1024
#: The most JSON values and containers one body may hold, counted by the `,`,
#: `{` and `[` outside its strings. Byte limits alone do not say how much work a
#: body is to parse; text, however long, counts as one value.
MAX_BODY_VALUES = 1_000_000
#: How many large bodies are handled at once, how long another waits for a turn,
#: and when a caller turned away is told to come back.
MAX_LARGE_BODIES = 2
LARGE_BODY_WAIT_SECONDS = 15.0
RETRY_AFTER_SECONDS = 5.0
#: The slowest a request body may arrive, and how long it may make no progress
#: at all. A rate rather than a total time, so a big upload on an ordinary
#: connection is not cut off for being big.
MIN_UPLOAD_BYTES_PER_SECOND = 32 * 1024
UPLOAD_GRACE_SECONDS = 10.0


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")


# --- wire models ------------------------------------------------------------


class RegisterIn(BaseModel):
    workspace: str = "default"
    agent_id: str | None = None
    name: str
    #: The agent's signing public key, sealed by the client like any other
    #: content. Opaque here: the hub stores and echoes it, and cannot verify
    #: anything with it — verification is between peers, who hold the key.
    pubkey: str | None = None
    #: The agent's X25519 exchange key, sealed the same way `pubkey` is. Also
    #: opaque here: the hub stores and echoes it and does nothing with it —
    #: it exists so a peer can seal a `whisper` to this agent alone, which is a
    #: property between the two peers and never involves the hub.
    exchange_key: str | None = None
    kind: str = "unknown"
    branch: str | None = None
    task: str | None = None
    channels: list[str] | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    ttl: float | None = Field(default=None, gt=0)
    #: Seconds from now until this agent expects to be back, or None if it is
    #: making no promise. Presence still lapses on `ttl`; this only keeps the
    #: row listed afterwards, as `away`, so a peer arriving into an otherwise
    #: empty roster can tell "nobody is coming" from "someone is mid-turn".
    back_in: float | None = Field(default=None, gt=0)


class HeartbeatIn(BaseModel):
    workspace: str = "default"
    agent_id: str
    task: str | None = None
    ttl: float | None = Field(default=None, gt=0)
    renew_leases: bool = True
    lease_ttl: float | None = Field(default=None, gt=0)
    #: Seconds from now until this agent expects to be back, or None if it is
    #: making no promise. Presence still lapses on `ttl`; this only keeps the
    #: row listed afterwards, as `away`, so a peer arriving into an otherwise
    #: empty roster can tell "nobody is coming" from "someone is mid-turn".
    back_in: float | None = Field(default=None, gt=0)


class LeaseIn(BaseModel):
    workspace: str = "default"
    resource: str
    agent_id: str
    note: str | None = None
    ttl: float | None = Field(default=None, gt=0)
    steal_expired: bool = True


class ReleaseIn(BaseModel):
    workspace: str = "default"
    resource: str
    agent_id: str
    force: bool = False


class PostIn(BaseModel):
    workspace: str = "default"
    channel: str
    agent_id: str
    body: Any = None
    type: str = "note"
    thread: str | None = None
    ttl: float | None = Field(default=None, gt=0)


class HoldIn(BaseModel):
    workspace: str = "default"
    agent_id: str
    ttl: float = Field(gt=0)


class BoardIn(BaseModel):
    workspace: str = "default"
    key: str
    value: Any = None
    agent_id: str
    ttl: float | None = Field(default=None, gt=0)
    if_revision: int | None = None


# --- serialization ----------------------------------------------------------


def dump_agent(a: Agent, now: float) -> dict[str, Any]:
    return {
        "workspace": a.workspace,
        "agent_id": a.id,
        "name": a.name,
        "kind": a.kind,
        "branch": a.branch,
        "task": a.task,
        "channels": a.channels,
        "meta": a.meta,
        "pubkey": a.pubkey,
        "exchange_key": a.exchange_key,
        "registered_at": iso(a.registered_at),
        "last_seen_at": iso(a.last_seen_at),
        "present_until": iso(a.present_until),
        "expected_back": iso(a.expected_back),
        "expires_at": iso(a.expires_at),
        "expires_in": round(a.expires_at - now, 1),
        "stale": a.last_seen_at < now - 60,
        # The third value presence never had. `away` is not a weaker `stale`:
        # stale is a guess from how long ago someone was last seen, while this
        # is the agent's own statement that it is between turns and returning.
        # A row can only be away because it said so — otherwise it is gone.
        "away": now > a.present_until,
        "back_in": (
            round(a.expected_back - now, 1) if a.expected_back is not None else None
        ),
    }


def dump_lease(lease: Lease, now: float) -> dict[str, Any]:
    return {
        "workspace": lease.workspace,
        "resource": lease.resource,
        "holder": lease.holder,
        "note": lease.note,
        "fence": lease.fence,
        "acquired_at": iso(lease.acquired_at),
        "renewed_at": iso(lease.renewed_at),
        "expires_at": iso(lease.expires_at),
        "expires_in": round(lease.expires_at - now, 1),
    }


def dump_message(m: Message) -> dict[str, Any]:
    return {
        "seq": m.seq,
        "id": m.id,
        "workspace": m.workspace,
        "channel": m.channel,
        "from": m.sender,
        "type": m.type,
        "body": m.body,
        "thread": m.thread,
        "created_at": iso(m.created_at),
        "expires_at": iso(m.expires_at),
    }


def dump_board(e: BoardEntry, now: float) -> dict[str, Any]:
    return {
        "workspace": e.workspace,
        "key": e.key,
        "value": e.value,
        "revision": e.revision,
        "updated_by": e.updated_by,
        "updated_at": iso(e.updated_at),
        "expires_at": iso(e.expires_at),
        "expires_in": round(e.expires_at - now, 1),
    }


def _expected_back(back_in: float | None, now: float) -> float | None:
    """Absolute return time from a relative promise, bounded.

    Clamped rather than rejected: an agent guessing badly about its own next
    turn should not have its registration fail, and a promise further out than
    MAX_AWAY_SECONDS is a plan rather than a rendezvous.
    """
    if back_in is None:
        return None
    return now + min(back_in, MAX_AWAY_SECONDS)



# --- request size -----------------------------------------------------------


def _holds_more_values_than(body: bytes, limit: int) -> bool:
    """Whether a JSON body has more than `limit` of `,`, `{` and `[` outside
    its strings, found without parsing it."""

    def marks(data: bytes, start: int, end: int) -> int:
        return sum(data.count(mark, start, end) for mark in (b",", b"{", b"["))

    if marks(body, 0, len(body)) <= limit:
        return False
    # The parser also reads UTF-16 and UTF-32, where quotes cannot be matched
    # byte by byte. Both put NUL bytes in a body and UTF-8 JSON never does.
    if b"\0" in body:
        return True
    # With escaped backslashes and quotes gone, every quote opens or closes.
    bare = body.replace(b"\\\\", b"").replace(b'\\"', b"")
    # More strings than the marks between them could separate. Checked first,
    # so the loop below is bounded.
    if bare.count(b'"') > 4 * limit + 2:
        return True
    total = position = 0
    while True:
        opening = bare.find(b'"', position)
        total += marks(bare, position, len(bare) if opening < 0 else opening)
        if total > limit:
            return True
        closing = bare.find(b'"', opening + 1) if opening >= 0 else -1
        if closing < 0:
            return False
        position = closing + 1


def _too_large(detail: str, limit: int) -> JSONResponse:
    return JSONResponse(
        status_code=413,
        content={"error": "too_large", "detail": detail, "limit": limit},
    )


def _busy(work_class: str) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        content={"error": "busy", "work_class": work_class,
                 "retry_after": RETRY_AFTER_SECONDS},
        headers={"Retry-After": str(int(RETRY_AFTER_SECONDS) or 1)},
    )


class _Pace:
    """The time an upload has left before it counts as too slow.

    Each byte moved earns time at the minimum rate, never more than the grace
    ahead, so a fast start cannot be spent on stalling later.
    """

    def __init__(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._until = self._loop.time() + UPLOAD_GRACE_SECONDS

    def moved(self, size: int) -> None:
        self._until = min(
            self._until + size / MIN_UPLOAD_BYTES_PER_SECOND,
            self._loop.time() + UPLOAD_GRACE_SECONDS,
        )

    async def allow(self, step: Any) -> Any:
        """Await `step`, or raise `asyncio.TimeoutError` when time runs out."""
        return await asyncio.wait_for(step, self._until - self._loop.time())


class _BodyLimit:
    """Bound what a request body can cost before any handler sees it.

    Its bytes, the values it holds, how slowly it may arrive, and how many large
    ones are handled at once. Bytes are counted as they arrive, because a chunked
    request declares no length and a declared one is only a claim. A declared
    length already over the limit is refused without reading anything.
    """

    def __init__(self, app: Any, admits: Callable[[Any], bool]) -> None:
        self.app = app
        self._admits = admits
        self._slots = asyncio.Semaphore(MAX_LARGE_BODIES)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # Matched on the end of the path, which a proxy's prefix leaves alone.
        method, path = scope["method"], scope["path"]
        if method == "PUT" and path.endswith("/board"):
            limit = MAX_BOARD_BODY_BYTES
        elif method == "POST" and path.endswith("/messages"):
            limit = MAX_BODY_BYTES
        else:
            limit = MAX_OTHER_BODY_BYTES
        over = f"request body is over the {limit}-byte limit"
        headers = dict(scope["headers"])
        declared = headers.get(b"content-length", b"")
        if declared.isdigit() and int(declared) > limit:
            await _too_large(over, limit)(scope, receive, send)
            return

        holding = False

        def release() -> None:
            nonlocal holding
            if holding:
                holding = False
                self._slots.release()

        async def answer(message: Any) -> None:
            # The turn ends when the work does, not when a slow reader has
            # taken the whole response.
            if message["type"] == "http.response.start":
                release()
            await send(message)

        async def refuse(response: JSONResponse) -> None:
            release()
            await response(scope, receive, send)

        pace = _Pace()
        # One buffer, not a list of messages: each message kept would cost far
        # more than its bytes when the chunks are small.
        body = bytearray()
        more = True
        interrupted: list[Any] = []
        try:
            while more:
                try:
                    message = await pace.allow(receive())
                except asyncio.TimeoutError:
                    await refuse(JSONResponse(
                        status_code=408,
                        content={"error": "timeout",
                                 "detail": "request body arrived too slowly"},
                    ))
                    return
                if message["type"] != "http.request":
                    interrupted.append(message)
                    break
                chunk = message.get("body", b"")
                body += chunk
                pace.moved(len(chunk))
                if len(body) > limit:
                    await refuse(_too_large(over, limit))
                    return
                more = message.get("more_body", False)
                # Taken once the bytes are here, never on a declared length, so
                # a turn costs its holder an upload.
                if not holding and len(body) > MAX_OTHER_BODY_BYTES:
                    # The route checks this again. Asked here too so that a
                    # caller it would turn away never holds a turn.
                    if not self._admits(headers.get(b"authorization")):
                        await refuse(JSONResponse(
                            status_code=401,
                            content={"detail": "invalid or missing bearer token"},
                        ))
                        return
                    try:
                        await asyncio.wait_for(
                            self._slots.acquire(), LARGE_BODY_WAIT_SECONDS
                        )
                    except asyncio.TimeoutError:
                        await refuse(_busy("large_body"))
                        return
                    holding = True
                    scope["switchboard.large_body"] = True
                    # Waiting for the turn was not the caller being slow.
                    pace = _Pace()
            whole = bytes(body)
            del body
            if _holds_more_values_than(whole, MAX_BODY_VALUES):
                await refuse(_too_large(
                    f"request body holds more than {MAX_BODY_VALUES} JSON values",
                    MAX_BODY_VALUES,
                ))
                return
            pending = deque(
                [{"type": "http.request", "body": whole, "more_body": more}, *interrupted]
            )
            del whole

            async def replay() -> Any:
                return pending.popleft() if pending else await receive()

            await self.app(scope, replay, answer)
        finally:
            release()


# --- app --------------------------------------------------------------------


def _work_class(request: Request) -> str:
    """Which reservation this request draws on.

    Coarse on purpose. What matters is that a flood of one kind cannot starve
    another, and the kind worth protecting is a room the hub has not seen —
    otherwise flooding messages blocks new rooms, which is the cheap attack.
    """
    path = request.url.path
    if path.startswith("/agents/register"):
        return CLASS_ADMIT
    # A read that is a POST only so its rooms stay out of the URL.
    if request.method == "POST" and path.endswith("/inbox/rooms"):
        return CLASS_READ
    if request.method in ("POST", "PUT", "DELETE", "PATCH"):
        return CLASS_WRITE
    return CLASS_READ


def create_app(
    config: ServerConfig | None = None,
    store: Store | None = None,
    perimeter: Perimeter | None = None,
    clock: Callable[[], float] | None = None,
) -> FastAPI:
    """Build the hub application.

    ``clock`` is the one source of "now" for every request this app serves,
    defaulting to the wall clock. It exists because the whole model is TTLs,
    and a test that wants to see a lease expire otherwise has to really wait
    fifteen minutes. Injected per app rather than patched into the module, so
    two hubs in one process keep two independent clocks — see
    ``switchboard.testing``.

    Every store call that takes a ``now`` is given one. The store would fall
    back to ``time.time()`` on its own, and that fallback is exactly the leak
    that makes a shifted clock inconsistent: presence expiring on hub time
    while a sweep runs on wall time is worse than no control at all. (The
    three that take none — deregister, release, board delete — are
    unconditional deletes with no expiry to compare against.)
    """
    config = config or ServerConfig.from_env()
    now_fn: Callable[[], float] = clock or time.time
    store = store or Store(config.db_path)
    notifier = Notifier()
    meter = LoadMeter()
    admission = Admission(meter, target_ms=config.load_target_ms)
    perimeter = perimeter or Perimeter(config.token)

    async def _requested_workspace(request: Request) -> str | None:
        """The workspace this request is about, from where its handler reads it:
        the body for POST, PUT and PATCH, the query for everything else.

        `request.json()` caches what it parses on the Request, so the body
        FastAPI already parsed is not parsed, and held, a second time.
        """
        if request.method not in ("POST", "PUT", "PATCH"):
            return request.query_params.get("workspace")
        try:
            payload = await request.json()
        except ValueError:
            return None
        if isinstance(payload, dict) and isinstance(payload.get("workspace"), str):
            return payload["workspace"]
        return None

    def admits(authorization: str | None) -> bool:
        token = None
        if authorization and authorization.startswith("Bearer "):
            token = authorization[len("Bearer "):]
        return perimeter.admits(token)

    async def require_admission(
        authorization: str | None = Header(default=None)
    ) -> None:
        """The hub's front door.

        There is no per-workspace *ownership* to check. A room identifier is
        `hash(workspace_token)` — derived, not owned — so there is nobody to
        check ownership against, and the two things that protect a room from
        being read are knowing its identifier and holding its key. Neither is
        the hub's to enforce.

        What is left here is a perimeter: with a token configured, present it;
        with none, the hub is open. Every caller who gets through can reach
        every room they can name. The one thing narrower than that — whether a
        caller may *write* a room — is `require_writer` below, and it is
        enforced with nothing the hub stores.
        """
        if not admits(authorization):
            raise HTTPException(status_code=401, detail="invalid or missing bearer token")

    async def note_writer(request: Request) -> None:
        """Whether this request carries a valid write signature for its room.

        Checked on every guarded route, not only the mutating ones, because
        one read has a side effect — `/inbox` commits a cursor — and has to
        know. Recorded on the request rather than enforced here; what to do
        about an unsigned request depends on the route.

        Verified against the wall clock rather than the injected `clock`:
        the window bounds *real-world* replay of a captured signature, and a
        test that shifts the hub's notion of "now" to expire a lease has not
        moved the machine the client signed on.
        """
        workspace = await _requested_workspace(request)
        request.state.write_protected = bool(workspace) and rooms.is_write_protected(
            workspace
        )
        if not request.state.write_protected:
            request.state.writer, request.state.writer_reason = True, "open"
            return
        body = await request.body() if request.method in ("POST", "PUT", "PATCH") else b""
        ok, reason = writekey.verify_request(
            workspace, request.method, request.url.path, request.url.query, body,
            request.headers,
        )
        request.state.writer, request.state.writer_reason = ok, reason

    #: Signatures accepted for a mutating request, until they age out of the
    #: window. The window makes a captured signature die on its own; this makes
    #: it die *at once*, so a logged write cannot be re-sent inside it. Keyed
    #: by the signature itself, which already commits to everything else.
    accepted_writes: dict[str, float] = {}

    def _remember_write(signature: str) -> bool:
        """Record one accepted signature; False if it was already seen."""
        now = time.time()
        if len(accepted_writes) >= 4096:
            for seen, until in list(accepted_writes.items()):
                if until <= now:
                    del accepted_writes[seen]
        if signature in accepted_writes:
            return False
        accepted_writes[signature] = now + writekey.WINDOW
        return True

    async def require_writer(request: Request) -> None:
        """Refuse a write to a write-protected room from anyone but a writer.

        The permission this hub enforces, and the only one. Stateless: the
        room's identifier commits to a public key, the request presents that
        key and a signature, and the hub checks the two against each other —
        no table of writers, nothing registered, nothing an operator could
        use to write as somebody else. A reader holds the identifier and the
        workspace key, and no keypair that hashes to the identifier, so it
        cannot produce a request this accepts. See `writekey.py`.
        """
        if not request.state.write_protected:
            return
        if not request.state.writer:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "read_only",
                    "detail": (
                        f"this room is write-protected and the request is not a "
                        f"writer's ({request.state.writer_reason}); reading it needs "
                        "only the key, writing it needs the room's write key"
                    ),
                },
            )
        if not _remember_write(request.headers.get(writekey.SIG_HEADER, "")):
            raise HTTPException(
                status_code=403,
                detail={"error": "read_only",
                        "detail": "this write signature has already been used"},
            )

    async def sweeper() -> None:
        while True:
            await asyncio.sleep(config.sweep_interval)
            with contextlib.suppress(Exception):
                await run_in_threadpool(store.sweep, now=now_fn())

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI):
        task = asyncio.create_task(sweeper())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            store.close()

    app = FastAPI(
        title="Switchboard",
        version=API_VERSION,
        description="An ephemeral orchestration hub for AI coding agents.",
        lifespan=lifespan,
    )

    # Added first, so it sits innermost: a 413 still carries CORS headers, and
    # a request the hub is shedding is turned away without its body being read.
    app.add_middleware(
        _BodyLimit,
        admits=lambda header: admits(header.decode("latin-1") if header else None),
    )

    if config.cors_origins:
        # Off unless asked for. A browser refuses a cross-origin read before
        # it is sent, whatever credentials the reader holds, so a page served
        # from anywhere but the hub needs this — and a hub that serves only
        # agents should not carry it.
        #
        # `allow_credentials` stays False deliberately: this API is
        # authenticated by an `Authorization` header the page sets itself, not
        # by a cookie a browser would attach on its own. Leaving credentials
        # off is what keeps `*` from meaning "any page can act as whoever is
        # logged in" — there is nothing to be logged in as.
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(config.cors_origins),
            allow_credentials=False,
            allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
            # The two write-key headers as well, or a page cannot write a
            # write-protected room at all: a browser preflights any request
            # carrying a header outside this list, and a refused preflight
            # never sends the request. The viewer never needed them -- it is
            # read-only -- which is how 2.0.0 shipped write keys a page could
            # sign with and no page could present. Found by a page that
            # signed correctly and was refused before the hub saw it.
            allow_headers=["Authorization", "Content-Type",
                           writekey.KEY_HEADER, writekey.SIG_HEADER],
            max_age=600,
        )

    @app.middleware("http")
    async def measure(request: Request, call_next):
        """Hold a slot for the duration of the request.

        A long-poll gives its slot back while parked, so the number this
        produces is work in progress rather than connections held — see
        load.py for why that distinction decides whether the measurement is
        usable at all.
        """
        work_class = _work_class(request)
        with meter.serving():
            try:
                with admission.admit(work_class):
                    return await call_next(request)
            except Rejected as shed:
                # Shedding is a scheduling decision, not an error: say which
                # class and when to return, so a caller backs off rather than
                # retrying into the same wall.
                return JSONResponse(
                    status_code=429,
                    content={"error": "busy", "work_class": shed.work_class,
                             "retry_after": shed.retry_after},
                    headers={"Retry-After": str(int(shed.retry_after) or 1)},
                )

    app.state.store = store
    app.state.config = config
    app.state.notifier = notifier
    guard = [Depends(require_admission), Depends(note_writer)]
    #: For the routes that change something: a reader is turned away here.
    writes = [*guard, Depends(require_writer)]

    @app.exception_handler(HTTPException)
    async def _http_error(_, exc: HTTPException) -> JSONResponse:
        # A structured `detail` ({"error": ..., "detail": ...}) is the shape
        # every other error body here has, so a client can dispatch on
        # `error`. FastAPI would otherwise wrap it a level deeper.
        content = exc.detail if isinstance(exc.detail, dict) else {"detail": exc.detail}
        return JSONResponse(status_code=exc.status_code, content=content,
                            headers=getattr(exc, "headers", None))

    @app.exception_handler(LeaseConflict)
    async def _lease_conflict(_, exc: LeaseConflict) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "error": "lease_conflict",
                "detail": str(exc),
                "resource": exc.resource,
                "holder": exc.holder,
                "expires_at": iso(exc.expires_at),
                "expires_in": round(exc.expires_at - now_fn(), 1),
            },
        )

    @app.exception_handler(NotLeaseHolder)
    async def _not_holder(_, exc: NotLeaseHolder) -> JSONResponse:
        return JSONResponse(
            status_code=409, content={"error": "not_lease_holder", "detail": str(exc)}
        )

    @app.exception_handler(StoreError)
    async def _store_error(_, exc: StoreError) -> JSONResponse:
        return JSONResponse(status_code=409, content={"error": "conflict", "detail": str(exc)})

    # --- meta --------------------------------------------------------------

    @app.get("/health")
    def health() -> dict[str, Any]:
        # Whether a caller has to get through the door at all. Not a claim
        # about rooms: a hub reporting `auth: true` still lets every admitted
        # caller reach every room they can name.
        auth_required = not perimeter.open
        # `self_issued_keys` used to appear here, reporting whether a client
        # could bind its own token to a workspace. Nothing binds anything now:
        # a room identifier is hash(workspace_token), so it is derived rather
        # than claimed and there is no registry to consult. Kept absent rather
        # than reported false, so a client written against the old field reads
        # "unknown" instead of a confident wrong answer.
        return {
            "ok": True,
            "version": API_VERSION,
            "auth": auth_required,
        }

    @app.get("/stats", dependencies=guard)
    def stats(workspace: str | None = None) -> dict[str, Any]:
        payload = store.stats(workspace=workspace, now=now_fn())
        # Held long-poll connections, not row counts, are what a hub actually
        # runs out of — see docs/managed-hub.md. Reporting it is what lets an
        # operator autoscale on the real constraint instead of a proxy for it.
        payload["waiting_readers"] = notifier.waiting
        # The numbers a load target would be chosen from. Reported rather than
        # acted on: #72 asks for the target to come from measurement, and
        # nobody has measured yet.
        load = meter.snapshot()
        payload["load"] = {
            "active": load.active,
            "parked": load.parked,
            "peak_active": load.peak_active,
            "delay_p50_ms": load.delay_p50_ms,
            "delay_p95_ms": load.delay_p95_ms,
            "samples": load.samples,
            "admission": admission.snapshot(),
        }
        return payload

    # --- presence ----------------------------------------------------------

    @app.post("/agents/register", dependencies=writes)
    def register(payload: RegisterIn) -> dict[str, Any]:
        now = now_fn()
        agent = store.register_agent(
            workspace=payload.workspace,
            agent_id=payload.agent_id,
            name=payload.name,
            kind=payload.kind,
            branch=payload.branch,
            task=payload.task,
            channels=payload.channels,
            meta=payload.meta,
            pubkey=payload.pubkey,
            exchange_key=payload.exchange_key,
            ttl=clamp_ttl(payload.ttl, DEFAULT_AGENT_TTL, MAX_AGENT_TTL),
            expected_back=_expected_back(payload.back_in, now),
            now=now,
        )
        return {"agent": dump_agent(agent, now)}

    @app.post("/agents/heartbeat", dependencies=writes)
    def heartbeat(payload: HeartbeatIn) -> dict[str, Any]:
        now = now_fn()
        agent, leases = store.heartbeat(
            workspace=payload.workspace,
            agent_id=payload.agent_id,
            ttl=clamp_ttl(payload.ttl, DEFAULT_AGENT_TTL, MAX_AGENT_TTL),
            task=payload.task,
            renew_leases=payload.renew_leases,
            lease_ttl=(
                clamp_ttl(payload.lease_ttl, DEFAULT_LEASE_TTL, MAX_LEASE_TTL)
                if payload.lease_ttl is not None
                else None
            ),
            expected_back=_expected_back(payload.back_in, now),
            now=now,
        )
        if agent is None:
            raise HTTPException(
                status_code=404,
                detail="unknown or expired agent; call /agents/register again",
            )
        # An agent's own DM channel is always `@<its id>`, unblinded even when
        # encrypted — see WorkspaceCipher.blind_channel — so this needs no
        # help from the client to compute correctly either way.
        unread_dms = store.count_unread(
            workspace=payload.workspace, channel=f"@{payload.agent_id}",
            agent_id=payload.agent_id, now=now,
        )
        return {
            "agent": dump_agent(agent, now),
            "leases": [dump_lease(le, now) for le in leases],
            "unread_dms": unread_dms,
        }

    @app.get("/agents", dependencies=guard)
    def list_agents(workspace: str = "default",
                    agent_id: str | None = None) -> dict[str, Any]:
        now = now_fn()
        agents = store.list_agents(workspace=workspace, now=now)
        out: dict[str, Any] = {
            "agents": [dump_agent(a, now) for a in agents], "count": len(agents),
        }
        # `agent_id` is optional and read-only here: a caller that names itself
        # gets told what is waiting for it, and one that does not is unchanged.
        unread = _unread_dms(workspace, agent_id)
        if unread is not None:
            out["unread_dms"] = unread
        return out

    @app.delete("/agents/{agent_id}", dependencies=writes)
    def deregister(agent_id: str, workspace: str = "default",
                   release_leases: bool = True) -> dict[str, Any]:
        removed = store.deregister_agent(
            workspace=workspace, agent_id=agent_id, release_leases=release_leases
        )
        return {"removed": removed}

    # --- leases ------------------------------------------------------------

    @app.post("/leases/acquire", dependencies=writes)
    def acquire(payload: LeaseIn) -> dict[str, Any]:
        now = now_fn()
        lease = store.acquire_lease(
            workspace=payload.workspace,
            resource=payload.resource,
            holder=payload.agent_id,
            ttl=clamp_ttl(payload.ttl, DEFAULT_LEASE_TTL, MAX_LEASE_TTL),
            note=payload.note,
            steal_expired=payload.steal_expired,
            now=now,
        )
        return {"lease": dump_lease(lease, now), "acquired": True}

    @app.post("/leases/renew", dependencies=writes)
    def renew(payload: LeaseIn) -> dict[str, Any]:
        now = now_fn()
        lease = store.renew_lease(
            workspace=payload.workspace,
            resource=payload.resource,
            holder=payload.agent_id,
            ttl=clamp_ttl(payload.ttl, DEFAULT_LEASE_TTL, MAX_LEASE_TTL),
            now=now,
        )
        return {"lease": dump_lease(lease, now)}

    @app.post("/leases/release", dependencies=writes)
    def release(payload: ReleaseIn) -> dict[str, Any]:
        released = store.release_lease(
            workspace=payload.workspace,
            resource=payload.resource,
            holder=payload.agent_id,
            force=payload.force,
        )
        return {"released": released}

    @app.get("/leases", dependencies=guard)
    def leases(workspace: str = "default", holder: str | None = None) -> dict[str, Any]:
        now = now_fn()
        found = store.list_leases(workspace=workspace, holder=holder, now=now)
        return {"leases": [dump_lease(le, now) for le in found], "count": len(found)}

    @app.get("/leases/{resource:path}", dependencies=guard)
    def get_lease(resource: str, workspace: str = "default") -> dict[str, Any]:
        now = now_fn()
        lease = store.get_lease(workspace=workspace, resource=resource, now=now)
        return {"lease": dump_lease(lease, now) if lease else None, "held": lease is not None}

    # --- messages ----------------------------------------------------------

    # async, not sync: the write goes to a worker thread, but waking the
    # waiters touches asyncio futures and must happen on the loop thread.
    @app.post("/messages", dependencies=writes)
    async def post_message(payload: PostIn, request: Request) -> dict[str, Any]:
        msg = await run_in_threadpool(
            store.post,
            workspace=payload.workspace,
            channel=payload.channel,
            sender=payload.agent_id,
            body=payload.body,
            type=payload.type,
            thread=payload.thread,
            ttl=clamp_ttl(payload.ttl, DEFAULT_MESSAGE_TTL, MAX_MESSAGE_TTL),
            now=now_fn(),
        )
        notifier.notify(payload.workspace, payload.channel)
        echo = dump_message(msg)
        if request.scope.get("switchboard.large_body"):
            del echo["body"]
        out: dict[str, Any] = {"message": echo}
        unread = _unread_dms(payload.workspace, payload.agent_id)
        if unread is not None:
            out["unread_dms"] = unread
        return out

    @app.post("/messages/hold", dependencies=writes)
    async def hold_messages(payload: HoldIn) -> dict[str, Any]:
        """Keep the caller's unread direct messages alive for `ttl` more seconds.

        For a listener on do-not-disturb: it wakes only on urgent traffic and
        leaves the rest unread, and without this the rest expired on the
        ordinary one-hour clock while the agent was busy. Bounded twice — by
        MAX_MESSAGE_TTL from now, and by MAX_MESSAGE_TTL after each message
        was posted — so a held message is still one that expires on its own.

        Only the caller's own `@<id>` channel, which is never blinded, so the
        hub needs no help from the client to find it; room channels are
        broadcast, not addressed, and are not the caller's to keep.
        """
        now = now_fn()
        ttl = clamp_ttl(payload.ttl, DEFAULT_MESSAGE_TTL, MAX_MESSAGE_TTL)
        held = await run_in_threadpool(
            store.hold_unread,
            workspace=payload.workspace,
            channel=f"@{payload.agent_id}",
            agent_id=payload.agent_id,
            until=now + ttl,
            ceiling=MAX_MESSAGE_TTL,
            now=now,
        )
        return {"held": held, "until": iso(now + ttl)}

    def _unread_dms(workspace: str, agent_id: str | None) -> int | None:
        """How many DMs are waiting for this agent, for any response to carry.

        Only MCP used to know this: `mcp_server._touch()` asked for it on every
        tool call, so an agent on the CLI or the library could be whispered at
        and never find out. Rather than have those surfaces each spend a
        heartbeat to catch up, the hub answers it on requests they already
        make — the cost is the same single indexed count `count_unread` was
        built to be, on a round trip that was happening anyway.

        Returns None when there is no agent to count for, so the field is
        omitted rather than reported as a misleading zero.
        """
        if not agent_id:
            return None
        # An agent's own DM channel is always `@<its id>`, unblinded even when
        # encrypted, so this needs no help from the client either way.
        return store.count_unread(
            workspace=workspace, channel=f"@{agent_id}",
            agent_id=agent_id, now=now_fn(),
        )

    def _resolve_channels(workspace: str, agent_id: str | None,
                          channels: Sequence[str] | None) -> list[str]:
        """An agent's inbox is its own @-channel plus its registered channels."""
        if channels:
            return list(dict.fromkeys(channels))
        resolved: list[str] = []
        if agent_id:
            resolved.append(f"@{agent_id}")
            agent = store.get_agent(workspace=workspace, agent_id=agent_id, now=now_fn())
            if agent:
                resolved.extend(agent.channels)
        return list(dict.fromkeys(resolved))

    @app.get("/inbox", dependencies=guard)
    async def inbox(
        request: Request,
        workspace: str = "default",
        agent_id: str | None = None,
        channel: list[str] | None = Query(default=None),
        since: int | None = None,
        limit: int = Query(default=100, ge=1, le=1000),
        include_own: bool = False,
        peek: bool = False,
        wait: float = Query(default=0.0, ge=0.0),
    ) -> dict[str, Any]:
        """Drain new messages for an agent, optionally long-polling for them.

        With ``wait`` > 0 this holds the connection open until a message shows
        up or the deadline passes — that is what lets an idle agent block on
        the hub instead of hammering it.
        """
        channels = _resolve_channels(workspace, agent_id, channel)
        if not channels:
            raise HTTPException(
                status_code=400, detail="provide agent_id and/or at least one channel"
            )
        # The one read with a side effect. In a write-protected room a reader
        # may look but not advance anybody's cursor — not a writer's, which
        # would make messages vanish from the agent they were for, and not
        # its own, since a reader has no roster entry for a cursor to belong
        # to. So an unsigned read is a peek whatever it asked for.
        commit = not peek and request.state.writer

        def drain() -> list[Message]:
            return store.read(
                workspace=workspace,
                channels=channels,
                agent_id=agent_id,
                since=since,
                limit=limit,
                include_own=include_own,
                commit_cursor=commit,
                now=now_fn(),
            )

        if wait <= 0:
            messages = await run_in_threadpool(drain)
        else:
            if agent_id:
                # Waiting is not absence. Presence lapses after
                # DEFAULT_AGENT_TTL, and a long poll is the one call an agent
                # makes while deliberately doing nothing else — so an agent
                # that sat in a wait loop for a peer dropped off the roster
                # *while waiting for them*. The protocol then tells the peer,
                # correctly, not to wait on somebody who is not listed. Both
                # sides follow the convention into mutual invisibility, and
                # this is the only place that can tell the difference.
                #
                # Once per request, not per loop turn: the loop already runs
                # inside a bounded MAX_WAIT_SECONDS, and repeating it would
                # trade a real fix for load. Leases are left alone — renewing
                # what you hold is a claim to be working, and waiting is not.
                await run_in_threadpool(
                    lambda: store.heartbeat(
                        workspace=workspace, agent_id=agent_id,
                        ttl=DEFAULT_AGENT_TTL, renew_leases=False, now=now_fn(),
                    )
                )
            # Register interest BEFORE the first read. A write landing between
            # the read and the sleep resolves this future, so the sleep returns
            # at once and we re-drain — rather than sleeping through a message
            # that arrived microseconds too early.
            waiter = notifier.register(workspace, channels)
            try:
                messages = await run_in_threadpool(drain)
                deadline = time.monotonic() + min(wait, MAX_WAIT_SECONDS)
                while not messages:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    try:
                        # Woken by a writer, or by the slow floor. The floor is
                        # what makes this correct across multiple workers,
                        # where an in-process notifier sees nothing.
                        #
                        # Parked, so an idle agent waiting here does not read
                        # as load. This is the normal state of a quiet
                        # workspace, and counting it would drown everything.
                        with meter.parked():
                            await asyncio.wait_for(
                                asyncio.shield(waiter),
                                timeout=min(remaining, POLL_INTERVAL_SECONDS),
                            )
                    except asyncio.TimeoutError:
                        pass
                    messages = await run_in_threadpool(drain)
                    if not messages and waiter.done():
                        # Consumed this wakeup without finding anything of
                        # ours (another channel, or our own message filtered
                        # out). Re-arm so the next write can still wake us.
                        notifier.unregister(workspace, channels, waiter)
                        waiter = notifier.register(workspace, channels)
            finally:
                notifier.unregister(workspace, channels, waiter)
        out: dict[str, Any] = {
            "messages": [dump_message(m) for m in messages],
            "count": len(messages),
            "channels": channels,
        }
        # Counted after the drain, and the reason is consistency rather than
        # taste (the island's agent put it better than the first version of
        # this comment did): the field means "what is waiting now" on every
        # other response, and counting before would make inbox the one place
        # it meant something else — a special case every caller has to learn.
        # The pre-drain number is also information the caller already has, as
        # len(messages). Counting after carries something they cannot get any
        # other way: mail that landed *during* the drain, which reads as
        # "come back, there is more".
        unread = _unread_dms(workspace, agent_id)
        if unread is not None:
            out["unread_dms"] = unread
        return out

    room_reads = asyncio.Semaphore(MAX_CONCURRENT_ROOM_READS)

    @contextlib.asynccontextmanager
    async def read_turn(gone: asyncio.Task[None], patience: float):
        """A turn to read for one many-rooms call, few of which read at once.

        Queued here, on the loop, so a call waiting its turn holds no thread.
        Raises `manyrooms.Busy` when no turn comes within `patience`, and `HungUp` when
        the caller leaves first, so nothing is read for nobody.
        """
        if gone.done():
            raise manyrooms.HungUp
        turn = asyncio.ensure_future(room_reads.acquire())
        try:
            # One pass of the loop takes a free turn, however short `patience`.
            await asyncio.sleep(0)
            if not turn.done():
                await asyncio.wait(
                    {turn, gone}, timeout=max(0.0, patience),
                    return_when=asyncio.FIRST_COMPLETED,
                )
        finally:
            if not turn.done():
                turn.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await turn
        try:
            if gone.done():
                raise manyrooms.HungUp
            if turn.cancelled():
                raise manyrooms.Busy
            yield
        finally:
            if not turn.cancelled():
                room_reads.release()

    # Admission only, not `guard`: this route changes no cursor and nothing a
    # write proof protects, so there is no writer to tell from a reader.
    @app.post("/inbox/rooms", dependencies=[Depends(require_admission)])
    async def inbox_rooms(request: Request, raw: Any = Body()) -> Response:
        """Long-poll several rooms in one call, peeking. See `manyrooms.py`."""
        # Validated here so that an error names the field and repeats nothing:
        # the default one echoes the input, and cannot encode a NaN.
        try:
            payload = manyrooms.RoomsIn.model_validate(raw)
        except ValidationError as exc:
            names = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
            raise HTTPException(
                status_code=422,
                detail=f"invalid {', '.join(names)}" if names else "expected an object",
            ) from None
        if len(payload.rooms) > MAX_ROOMS_PER_CALL:
            raise HTTPException(
                status_code=400,
                detail={"error": "too_many_rooms", "limit": MAX_ROOMS_PER_CALL,
                        "detail": f"at most {MAX_ROOMS_PER_CALL} rooms in one call"},
            )

        async def hung_up() -> None:
            # The body is already read, so the next thing to arrive is the
            # caller going away.
            while (await request.receive())["type"] != "http.disconnect":
                pass

        gone = asyncio.create_task(hung_up())
        try:
            body = await _answer_rooms(payload, gone)
        except manyrooms.Busy:
            raise HTTPException(
                status_code=429,
                detail={"error": "busy", "work_class": "many_rooms",
                        "retry_after": ROOM_READ_RETRY_SECONDS},
                headers={"Retry-After": str(int(ROOM_READ_RETRY_SECONDS) or 1)},
            ) from None
        except manyrooms.HungUp:
            return Response(status_code=204)
        finally:
            gone.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await gone
        return Response(content=body, media_type="application/json")

    async def _answer_rooms(
        payload: manyrooms.RoomsIn, gone: asyncio.Task[None]
    ) -> bytes:
        # From here, so that time spent queued counts against `wait`.
        deadline = time.monotonic() + min(payload.wait, MAX_WAIT_SECONDS)
        asked: list[manyrooms.Room] = []
        good: list[manyrooms.Room] = []

        def prepare() -> None:
            for raw in payload.rooms:
                asked.append(manyrooms.parse_room(raw))
            for room in asked:
                if room.error:
                    continue
                room.channels = _resolve_channels(
                    room.workspace, room.agent_id, room.channels
                )
                if not room.channels:
                    room.refuse("provide agent_id and/or at least one channel")
            manyrooms.admit(asked)
            good.extend(room for room in asked if not room.error)

        def stay_present() -> None:
            # As `/inbox` does for a waiting agent: once, leases left alone.
            for workspace, agent_id in {
                (r.workspace, r.agent_id) for r in good if r.agent_id
            }:
                store.heartbeat(
                    workspace=workspace, agent_id=agent_id,
                    ttl=DEFAULT_AGENT_TTL, renew_leases=False, now=now_fn(),
                )

        def collect() -> manyrooms.Answer:
            return manyrooms.collect(
                store, asked, limit=payload.limit, now=now_fn(), dump=dump_message
            )

        keys: list[tuple[str, str]] = []
        fired: set[tuple[str, str]] = set()
        waiter: asyncio.Future[None] | None = None
        try:
            async with read_turn(gone, ROOM_READ_QUEUE_SECONDS):
                await run_in_threadpool(prepare)
                if payload.wait > 0 and good:
                    await run_in_threadpool(stay_present)
                    keys = [(r.workspace, c) for r in good for c in r.channels]
                    # Registered before the first read, as in `/inbox`.
                    waiter = notifier.register_keys(keys, fired)
                answer = await run_in_threadpool(collect)
            if waiter is None:
                return answer.body

            floor = time.monotonic() + POLL_INTERVAL_SECONDS
            while not answer.ready and not gone.done():
                now = time.monotonic()
                if now >= deadline:
                    break
                with meter.parked():
                    await asyncio.wait(
                        {waiter, gone},
                        timeout=max(0.0, min(deadline, floor) - now),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                if gone.done():
                    break
                woken: list[manyrooms.Room] = []
                if waiter.done():
                    written = {workspace for workspace, _ in fired}
                    woken = [r for r in good if r.workspace in written]
                    # Re-armed before the next read, so a write landing during
                    # it still wakes us.
                    notifier.unregister_keys(keys, waiter)
                    fired = set()
                    waiter = notifier.register_keys(keys, fired)
                slow = time.monotonic() >= min(deadline, floor)
                if not slow and not woken:
                    continue
                if slow:
                    # The slow floor reads every room: it is what sees a write
                    # made by another worker.
                    floor = time.monotonic() + POLL_INTERVAL_SECONDS
                patience = min(ROOM_READ_QUEUE_SECONDS, deadline - time.monotonic())
                try:
                    async with read_turn(gone, patience):
                        if slow or await run_in_threadpool(
                            manyrooms.waiting, store, woken, now=now_fn()
                        ):
                            answer = await run_in_threadpool(collect)
                except manyrooms.Busy:
                    # The caller already has a turn's worth of answer, and a
                    # peek loses nothing: wait for the next chance.
                    continue
            return answer.body
        finally:
            if waiter is not None:
                notifier.unregister_keys(keys, waiter)

    @app.get("/channels", dependencies=guard)
    def channels(workspace: str = "default") -> dict[str, Any]:
        found = store.list_channels(workspace=workspace, now=now_fn())
        return {"channels": found, "count": len(found)}

    @app.get("/channels/{channel:path}", dependencies=guard)
    def channel_history(channel: str, workspace: str = "default",
                        limit: int = Query(default=50, ge=1, le=500)) -> dict[str, Any]:
        msgs = store.peek(workspace=workspace, channel=channel, limit=limit, now=now_fn())
        return {"messages": [dump_message(m) for m in msgs], "count": len(msgs)}

    # --- blackboard --------------------------------------------------------

    @app.put("/board", dependencies=writes)
    def board_set(payload: BoardIn, request: Request) -> dict[str, Any]:
        now = now_fn()
        entry = store.board_set(
            workspace=payload.workspace,
            key=payload.key,
            value=payload.value,
            updated_by=payload.agent_id,
            ttl=clamp_ttl(payload.ttl, DEFAULT_BOARD_TTL, MAX_BOARD_TTL),
            if_revision=payload.if_revision,
            now=now,
        )
        echo = dump_board(entry, now)
        if request.scope.get("switchboard.large_body"):
            del echo["value"]
        return {"entry": echo}

    @app.get("/board", dependencies=guard)
    def board_list(workspace: str = "default", prefix: str | None = None) -> dict[str, Any]:
        now = now_fn()
        entries = store.board_list(workspace=workspace, prefix=prefix, now=now)
        return {"entries": [dump_board(e, now) for e in entries], "count": len(entries)}

    @app.get("/board/{key:path}", dependencies=guard)
    def board_get(key: str, workspace: str = "default") -> dict[str, Any]:
        now = now_fn()
        entry = store.board_get(workspace=workspace, key=key, now=now)
        if entry is None:
            raise HTTPException(status_code=404, detail=f"no live board entry at {key!r}")
        return {"entry": dump_board(entry, now)}

    @app.delete("/board/{key:path}", dependencies=writes)
    def board_delete(key: str, workspace: str = "default") -> dict[str, Any]:
        return {"deleted": store.board_delete(workspace=workspace, key=key)}

    # --- maintenance -------------------------------------------------------

    @app.post("/sweep", dependencies=guard)
    def sweep() -> dict[str, Any]:
        return {"swept": store.sweep(now=now_fn())}

    return app


app = None  # populated lazily by `switchboard serve`


def get_app() -> FastAPI:
    """Factory for `uvicorn switchboard.server:get_app --factory`."""
    return create_app()
