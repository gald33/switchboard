"""The hub refuses a request body over its size limit, and stores none of it."""

from __future__ import annotations

import asyncio
import json

import pytest

pytest.importorskip("fastapi")

from switchboard import server  # noqa: E402
from switchboard.client import SwitchboardError  # noqa: E402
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
    asyncio.run(server._BodyLimit(None)(scope, receive, send))
    assert sent[0]["status"] == 413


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

    scope = {"type": "http", "method": "POST", "headers": []}
    asyncio.run(server._BodyLimit(app)(scope, receive, None))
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
