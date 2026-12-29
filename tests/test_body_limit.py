"""The hub refuses a request body over its size limit, and stores none of it."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

pytest.importorskip("fastapi")

from switchboard import server  # noqa: E402
from switchboard.client import Client, SwitchboardError  # noqa: E402
from switchboard.config import ClientConfig  # noqa: E402
from switchboard.crypto import generate_key  # noqa: E402
from switchboard.mcp_server import HTTP_MAX_BODY  # noqa: E402
from switchboard.testing import hub  # noqa: E402

LIMIT = 2_000
BOARD_LIMIT = 4_000


@pytest.fixture
def h(monkeypatch):
    monkeypatch.setattr(server, "MAX_BODY_BYTES", LIMIT)
    monkeypatch.setattr(server, "MAX_BOARD_BODY_BYTES", BOARD_LIMIT)
    with hub() as handle:
        yield handle


def _message(size: int) -> bytes:
    """A valid `POST /messages` body of exactly `size` bytes."""
    payload = {"workspace": "test-workspace", "channel": "c", "agent_id": "a", "body": ""}
    payload["body"] = "x" * (size - len(json.dumps(payload)))
    return json.dumps(payload).encode()


def _post(h, content, **headers):
    return h.raw().post(
        "/messages", content=content,
        headers={"Content-Type": "application/json", **headers},
    )


def _stored(h) -> int:
    return len(h.raw().get("/channels/c?workspace=test-workspace").json()["messages"])


def test_a_body_at_the_limit_is_accepted(h):
    assert _post(h, _message(LIMIT)).status_code == 200
    assert _stored(h) == 1


def test_a_message_over_the_limit_is_refused_and_not_stored(h):
    response = _post(h, _message(LIMIT + 1))
    assert response.status_code == 413
    assert response.json()["error"] == "too_large"
    assert response.json()["limit"] == LIMIT
    assert _stored(h) == 0


def test_a_body_with_no_declared_length_is_counted(h):
    data = _message(LIMIT + 1)
    response = _post(h, iter([data[:100], data[100:]]))
    assert "content-length" not in response.request.headers
    assert response.status_code == 413
    assert _stored(h) == 0


def test_a_chunked_body_under_the_limit_arrives_whole(h):
    data = _message(LIMIT)
    assert _post(h, iter([data[:100], data[100:]])).status_code == 200
    assert _stored(h) == 1


def test_an_understated_length_does_not_get_a_body_through(h):
    response = _post(h, _message(LIMIT + 1), **{"Content-Length": "10"})
    assert response.status_code == 413
    assert _stored(h) == 0


def test_a_declared_length_over_the_limit_is_refused_unread(h):
    sent: list[dict] = []

    async def receive():
        raise AssertionError("the body should not be read")

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "method": "POST", "path": "/messages", "query_string": b"",
        "headers": [(b"content-length", str(LIMIT + 1).encode())],
    }
    asyncio.run(server._BodyLimit(None, None)(scope, receive, send))
    assert sent[0]["status"] == 413


_SCOPE = {"type": "http", "method": "POST", "path": "/messages", "headers": []}


def _through_the_limit(incoming: list[dict]) -> list[dict]:
    """What the app behind the limit receives when `incoming` arrives."""
    queue = list(incoming)
    seen: list[dict] = []

    async def receive():
        return queue.pop(0)

    async def app(scope, receive, send):
        while True:
            seen.append(await receive())
            if not seen[-1].get("more_body", False):
                return

    asyncio.run(server._BodyLimit(app, None)(dict(_SCOPE), receive, None))
    return seen


def _chunk(body: bytes, more: bool) -> dict:
    return {"type": "http.request", "body": body, "more_body": more}


def test_many_small_chunks_reach_the_app_as_one_message():
    chunks = [_chunk(b"x", True) for _ in range(1_000)] + [_chunk(b"", False)]
    assert _through_the_limit(chunks) == [_chunk(b"x" * 1_000, False)]


def test_a_disconnect_partway_still_reaches_the_app():
    gone = {"type": "http.disconnect"}
    assert _through_the_limit([_chunk(b"x", True), gone]) == [_chunk(b"x", True), gone]


def test_the_board_has_its_own_larger_limit(h):
    client = h.client("a")
    client.board_set("big", "x" * LIMIT)
    with pytest.raises(SwitchboardError) as refused:
        client.board_set("bigger", "x" * BOARD_LIMIT)
    assert refused.value.status == 413
    assert client.board_get("bigger") is None
    assert client.board_get("big") == "x" * LIMIT


def test_the_message_limit_holds_the_largest_call_the_bridge_accepts():
    # A two-byte character escapes to six on the wire, and a whisper is
    # base64-encoded twice: 3 * 4/3 * 4/3.
    assert server.MAX_BODY_BYTES > HTTP_MAX_BODY * 16 // 3


def test_a_route_that_carries_no_content_has_a_smaller_limit(h, monkeypatch):
    monkeypatch.setattr(server, "MAX_OTHER_BODY_BYTES", 500)
    client = h.client("a")
    with pytest.raises(SwitchboardError) as refused:
        client.register(name="a", meta={"note": "x" * 500})
    assert refused.value.status == 413
    assert client.agents() == []


@pytest.fixture
def few_values(monkeypatch):
    monkeypatch.setattr(server, "MAX_BODY_VALUES", 20)
    with hub() as handle:
        yield handle


@pytest.mark.parametrize("value", [
    list(range(30)), [{}] * 30, [[[]]] * 10, {str(i): 0 for i in range(30)},
    [""] * 30,
])
def test_a_body_holding_too_many_values_is_refused_and_not_stored(few_values, value):
    client = few_values.client("a")
    with pytest.raises(SwitchboardError) as refused:
        client.board_set("k", value)
    assert refused.value.status == 413
    assert refused.value.payload["limit"] == 20
    assert client.board_get("k") is None


@pytest.mark.parametrize("text", [
    "a,b,{[" * 50, 'say "hi, there" ' * 50, "\\" * 50 + ",,,", '\\",{[' * 50,
])
def test_marks_inside_a_string_are_text(few_values, text):
    client = few_values.client("a")
    client.board_set("k", {"text": text, "again": text})
    assert client.board_get("k") == {"text": text, "again": text}


@pytest.mark.parametrize("encoding", ["utf-16", "utf-32"])
def test_another_encoding_does_not_hide_values(encoding):
    body = json.dumps(["\u2200"] + [[]] * 30).encode(encoding)
    assert server._holds_more_values_than(body, 20)


def test_a_long_plaintext_message_full_of_commas_is_accepted():
    with hub() as handle:
        text = "1," * 1_500_000
        client = handle.client("a")
        client.post("c", text)
        assert client.history("c")[0]["body"] == text


def test_a_large_handoff_sized_value_is_accepted():
    with hub() as handle:
        client = handle.client("a")
        capsule = {"files": [{"name": str(i), "data": "QUJD" * 50_000} for i in range(175)]}
        client.board_set("sessions/s", capsule)
        assert client.board_get("sessions/s") == capsule


# --- turns for large bodies -------------------------------------------------


@pytest.fixture
def one_turn(monkeypatch):
    monkeypatch.setattr(server, "MAX_LARGE_BODIES", 1)
    monkeypatch.setattr(server, "MAX_OTHER_BODY_BYTES", 10)
    monkeypatch.setattr(server, "LARGE_BODY_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(server, "TRANSFER_GRACE_SECONDS", 0.05)


def _limit(app, admits=lambda header: True):
    return server._BodyLimit(app, admits)


async def _send(limit, *incoming, stall=False) -> int | None:
    """The status one request gets; `stall` leaves its body unfinished."""
    queue = list(incoming)
    statuses: list[int] = []

    async def receive():
        if not queue and stall:
            await asyncio.Event().wait()
        return queue.pop(0)

    async def send(message):
        if message["type"] == "http.response.start":
            statuses.append(message["status"])

    await limit(dict(_SCOPE), receive, send)
    return statuses[0] if statuses else None


async def _ok(scope, receive, send):
    await receive()
    await send({"type": "http.response.start", "status": 200, "headers": []})


def _large(more: bool = False) -> dict:
    return _chunk(b"x" * 11, more)


def test_another_large_body_waits_then_is_told_to_come_back(one_turn):
    async def scenario():
        working, done = asyncio.Event(), asyncio.Event()

        async def app(scope, receive, send):
            working.set()
            await done.wait()
            await _ok(scope, receive, send)

        limit = _limit(app)
        first = asyncio.create_task(_send(limit, _large()))
        await working.wait()
        assert await _send(limit, _large()) == 429
        done.set()
        assert await first == 200

    asyncio.run(scenario())


def test_a_small_body_needs_no_turn(one_turn):
    async def scenario():
        limit = _limit(_ok)
        await limit._slots.acquire()
        assert await _send(limit, _chunk(b"x", False)) == 200

    asyncio.run(scenario())


def test_a_caller_the_hub_would_turn_away_takes_no_turn(one_turn):
    async def scenario():
        limit = _limit(_ok, admits=lambda header: False)
        await limit._slots.acquire()
        assert await _send(limit, _large(more=True), stall=True) == 401

    asyncio.run(scenario())


@pytest.mark.parametrize("size", [1, 11])
def test_a_stalled_upload_is_cut_off_and_gives_any_turn_back(one_turn, size):
    async def scenario():
        limit = _limit(_ok)
        assert await _send(limit, _chunk(b"x" * size, True), stall=True) == 408
        assert not limit._slots.locked()

    asyncio.run(scenario())


def test_an_upload_below_the_minimum_rate_is_cut_off(one_turn, monkeypatch):
    monkeypatch.setattr(server, "TRANSFER_GRACE_SECONDS", 0.2)

    async def scenario():
        statuses = []

        async def receive():
            await asyncio.sleep(0.02)
            return _chunk(b"x", True)

        async def send(message):
            statuses.append(message.get("status"))

        await asyncio.wait_for(_limit(_ok)(dict(_SCOPE), receive, send), 5)
        assert statuses[0] == 408

    asyncio.run(scenario())


def test_an_abandoned_upload_gives_its_turn_back(one_turn):
    async def scenario():
        async def app(scope, receive, send):
            while (await receive())["type"] != "http.disconnect":
                pass

        limit = _limit(app)
        await _send(limit, _large(more=True), {"type": "http.disconnect"})
        assert not limit._slots.locked()

    asyncio.run(scenario())


def test_a_turn_ends_when_the_response_starts(one_turn):
    async def scenario():
        async def app(scope, receive, send):
            await _ok(scope, receive, send)
            assert not limit._slots.locked()

        limit = _limit(app)
        assert await _send(limit, _large()) == 200

    asyncio.run(scenario())


def test_a_failing_handler_gives_its_turn_back(one_turn):
    async def scenario():
        async def app(scope, receive, send):
            raise RuntimeError("boom")

        limit = _limit(app)
        with pytest.raises(RuntimeError):
            await _send(limit, _large())
        assert not limit._slots.locked()

    asyncio.run(scenario())


# --- large responses --------------------------------------------------------

_SIZE = 200_000


@pytest.fixture
def one_response(monkeypatch):
    monkeypatch.setattr(server, "MAX_LARGE_RESPONSES", 1)
    monkeypatch.setattr(server, "MAX_OTHER_BODY_BYTES", 10)
    monkeypatch.setattr(server, "TRANSFER_GRACE_SECONDS", 0.05)


async def _big(scope, receive, send):
    await send({"type": "http.response.start", "status": 200,
                "headers": [(b"content-length", str(_SIZE).encode())]})
    await send({"type": "http.response.body", "body": b"x" * _SIZE})


async def _fetch(limit, *, path="/board", method="GET", query=b"", reads=None, gate=None):
    """(status, bytes taken); `reads` pieces are taken, then nothing more."""
    status, taken = [], []

    async def send(message):
        if message["type"] == "http.response.start":
            status.append(message["status"])
            return
        if reads is not None and len(taken) >= reads:
            await (gate or asyncio.Event()).wait()
        taken.append(message.get("body", b""))

    scope = {"type": "http", "method": method, "path": path, "query_string": query,
             "headers": []}
    await asyncio.wait_for(limit(scope, None, send), 5)
    return status[0], len(b"".join(taken))


def test_a_large_response_arrives_whole(one_response):
    assert asyncio.run(_fetch(server._ResponseLimit(_big))) == (200, _SIZE)


def test_a_response_nobody_takes_is_abandoned(one_response):
    async def scenario():
        limit = server._ResponseLimit(_big)
        status, taken = await _fetch(limit, reads=1)
        assert (status, taken < _SIZE) == (200, True)
        assert limit._sending == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("path, method, query, status", [
    ("/board", "GET", b"", 429),
    ("/inbox", "GET", b"peek=true", 429),
    # These have done something that asking again would not repeat safely.
    ("/inbox", "GET", b"", 200),
    ("/messages", "POST", b"", 200),
])
def test_only_a_read_that_changes_nothing_is_turned_away(
    one_response, path, method, query, status
):
    async def scenario():
        limit = server._ResponseLimit(_big)
        limit._sending = 1
        got = await _fetch(limit, path=path, method=method, query=query)
        assert got[0] == status
        assert limit._sending == 1

    asyncio.run(scenario())


# --- what a client sees -----------------------------------------------------


@pytest.mark.parametrize("key", [None, "keyed"])
def test_a_large_write_is_not_echoed_and_the_client_still_returns_it(monkeypatch, key):
    monkeypatch.setattr(server, "MAX_OTHER_BODY_BYTES", 500)
    with hub(key=generate_key() if key else None) as handle:
        echoes = []
        client = handle.client("a")
        opened = client._open_response

        def spy(payload, *args):
            echoes.append(dict(payload.get("entry") or payload.get("message") or {}))
            return opened(payload, *args)

        monkeypatch.setattr(client, "_open_response", spy)
        text = "x" * 2_000
        entry = client.board_set("plans", text)
        message = client.post("builds", text)
        assert "value" not in echoes[0] and "body" not in echoes[1]
        assert (entry["key"], entry["value"]) == ("plans", text)
        assert (message["channel"], message["body"]) == ("builds", text)
        assert client.board_get("plans") == text


@pytest.mark.parametrize("work_class, attempts", [("large_body", 4), ("write", 1)])
def test_the_client_retries_only_a_refusal_over_size(monkeypatch, work_class, attempts):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(429, json={"error": "busy", "work_class": work_class,
                                         "retry_after": 0})

    client = Client(ClientConfig(url="http://hub", workspace="w", peer_log="", stash_db=""),
                    agent_id="a", http=httpx.Client(transport=httpx.MockTransport(handler),
                                                    base_url="http://hub"))
    with pytest.raises(SwitchboardError):
        client.board_set("k", "v")
    assert len(calls) == attempts
