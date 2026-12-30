"""`POST /inbox/rooms`: several rooms in one call, peek only."""

from __future__ import annotations

import asyncio
import json
import logging
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from switchboard import manyrooms
from switchboard.client import ManyRoomsUnsupported
from switchboard.config import (
    MAX_CHANNELS_PER_ROOM,
    MAX_ROOMS_PER_CALL,
    MAX_ROOMS_RESPONSE_BYTES,
)
from switchboard.crypto import WorkspaceCipher, generate_key
from switchboard.server import create_app
from switchboard.store import Store
from switchboard.testing import hub as make_hub
from switchboard.writekey import RoomWriteKey, generate_write_key

WS = "many-a"
OTHER = "many-b"


@pytest.fixture
def hub():
    with make_hub(workspace=WS) as h:
        yield h


def post(http, workspace, channel, body, sender="peer", **kwargs):
    r = http.post("/messages", json={"workspace": workspace, "channel": channel,
                                     "agent_id": sender, "body": body}, **kwargs)
    assert r.status_code == 200, r.text
    return r.json()["message"]["seq"]


def ask(http, rooms, **extra):
    r = http.post("/inbox/rooms", json={"rooms": rooms, **extra})
    assert r.status_code == 200, r.text
    return r.json()["rooms"]


def room(workspace, *channels, **extra):
    return {"workspace": workspace, "channels": list(channels) or ["general"], **extra}


def bodies(result):
    return [m["body"] for m in result["messages"]]


def test_each_room_answers_for_itself(hub):
    http = hub.http
    post(http, WS, "general", "one")
    post(http, OTHER, "build", "two")
    a, b, c = ask(http, [room(WS), room(OTHER, "build"), room("many-empty")])
    assert bodies(a) == ["one"] and bodies(b) == ["two"] and bodies(c) == []
    assert not a["more"] and c["next_since"] is None


def test_it_never_moves_a_cursor_whatever_it_is_asked(hub):
    http = hub.http
    post(http, WS, "general", "kept")
    for _ in range(2):
        (got,) = ask(http, [room(WS, agent_id="me", peek=False, commit=True)],
                     peek=False)
        assert bodies(got) == ["kept"]
    drained = http.get("/inbox", params={"workspace": WS, "agent_id": "me",
                                         "channel": "general"}).json()
    assert [m["body"] for m in drained["messages"]] == ["kept"]


def test_each_room_has_its_own_since(hub):
    http = hub.http
    first = post(http, WS, "general", "old")
    post(http, WS, "general", "new")
    post(http, OTHER, "general", "all of it")
    a, b = ask(http, [room(WS, since=first), room(OTHER, since=0)])
    assert bodies(a) == ["new"] and bodies(b) == ["all of it"]


def test_reading_on_from_a_cut_loses_nothing_across_channels(hub):
    # `busy` fills the limit long before `rare`, whose one message is last.
    http = hub.http
    for i in range(7):
        post(http, WS, "busy", i)
    post(http, WS, "rare", "last")
    since, seen = 0, []
    while True:
        (got,) = ask(http, [room(WS, "busy", "rare", since=since)], limit=3)
        seen += bodies(got)
        since = got["next_since"]
        if not got["more"]:
            break
    assert seen == [*range(7), "last"]


def test_reading_on_from_a_cut_with_cursors_loses_nothing(hub):
    http = hub.http
    for i in range(3):
        post(http, WS, "a", f"a{i}")
    for i in range(3):
        post(http, WS, "b", f"b{i}")
    # Move the cursor on `a` only, so the two channels start apart.
    http.get("/inbox", params={"workspace": WS, "agent_id": "me", "channel": "a"})
    post(http, WS, "a", "a3")
    seen, asked = [], room(WS, "a", "b", agent_id="me")
    while True:
        (got,) = ask(http, [asked], limit=2)
        seen += bodies(got)
        asked["since"] = got["next_since"]
        if not got["more"]:
            break
    assert seen == ["b0", "b1", "b2", "a3"]


def test_a_busy_room_does_not_starve_the_others(hub):
    big = "x" * 1_000_000
    http = hub.http
    for _ in range(12):
        post(http, WS, "general", big)
    for n in range(3):
        post(http, f"quiet-{n}", "general", "hi")
    results = ask(http, [room(WS), *[room(f"quiet-{n}") for n in range(3)]])
    raw = http.post("/inbox/rooms", json={"rooms": [room(WS)]}).content
    busy, *quiet = results
    assert [bodies(q) for q in quiet] == [["hi"]] * 3
    assert busy["more"] and 0 < len(busy["messages"]) < 12
    assert len(raw) <= MAX_ROOMS_RESPONSE_BYTES + 1024


def test_a_room_left_out_of_a_full_answer_is_served_as_its_message_ages(hub):
    # Each message is over half the budget, so only one fits a call.
    big = "x" * (MAX_ROOMS_RESPONSE_BYTES // 2 + 1000)
    names = ["big-0", "big-1", "big-2"]
    http = hub.http
    for name in names:
        post(http, name, "general", big)
    rooms = [room(name, since=0) for name in reversed(names)]
    served = []
    for _ in names:
        results = ask(http, rooms)
        for asked, got in zip(rooms, results, strict=True):
            if got["messages"]:
                served.append(asked["workspace"])
                asked["since"] = got["next_since"]
                # The busy room talks again at once.
                post(http, asked["workspace"], "general", big)
            else:
                assert got["more"] and not got.get("oversized")
    assert served == names


def test_a_message_bigger_than_the_budget_is_named_not_skipped(hub):
    http = hub.http
    first = post(http, WS, "general", "x" * (MAX_ROOMS_RESPONSE_BYTES + 1))
    started = time.monotonic()
    (got,) = ask(http, [room(WS, since=0)], wait=5)
    assert time.monotonic() - started < 4
    assert got == {"messages": [], "more": True, "next_since": 0,
                   "oversized": True}
    one = http.get("/inbox", params={"workspace": WS, "channel": "general",
                                     "since": 0, "peek": True}).json()
    assert one["messages"][0]["seq"] == first


def test_a_message_that_cannot_be_encoded_fails_only_its_room(hub):
    store: Store = hub.app.state.store
    http = hub.http
    post(http, WS, "general", "fine")
    store.post(workspace=OTHER, channel="general", sender="x", body="\ud800",
               ttl=60, now=hub.clock())
    a, b = ask(http, [room(WS), room(OTHER)])
    assert bodies(a) == ["fine"] and b["error"] == "unreadable_message"


@pytest.mark.parametrize("bad", [
    "not-a-room",
    {"workspace": WS},
    {"workspace": WS, "channels": []},
    {"workspace": 7, "channels": ["general"]},
    {"workspace": "\ud800", "channels": ["general"]},
    {"workspace": WS, "channels": ["general"], "since": 2**70},
    {"workspace": WS, "channels": ["c"] * (MAX_CHANNELS_PER_ROOM + 1)},
])
def test_a_bad_room_fails_alone(hub, bad):
    http = hub.http
    post(http, WS, "general", "still here")
    # `json=` cannot carry a lone surrogate, so encode it ourselves.
    r = http.post("/inbox/rooms",
                  content=json.dumps({"rooms": [bad, room(WS)]}).encode("ascii"),
                  headers={"content-type": "application/json"})
    assert r.status_code == 200, r.text
    first, second = r.json()["rooms"]
    assert first["error"] == "bad_room" and "messages" not in first
    assert bodies(second) == ["still here"]


def test_only_bad_rooms_do_not_wait(hub):
    http = hub.http
    started = time.monotonic()
    ask(http, [{"workspace": WS}], wait=10)
    assert time.monotonic() - started < 5


def test_the_number_of_rooms_is_capped(hub):
    http = hub.http
    assert len(ask(http, [room(WS)] * MAX_ROOMS_PER_CALL)) == MAX_ROOMS_PER_CALL
    r = http.post("/inbox/rooms",
                  json={"rooms": [room(WS)] * (MAX_ROOMS_PER_CALL + 1)})
    assert r.status_code == 400 and r.json()["error"] == "too_many_rooms"




def test_it_reveals_what_inbox_reveals_and_no_more():
    """Same perimeter, and per room the same messages as an unsigned peek."""
    key = RoomWriteKey.from_seed(generate_write_key())
    protected = key.workspace
    with make_hub(workspace=WS, token="t0ken") as h:
        http = h.http
        def signed(path, payload):
            body = json.dumps(payload).encode()
            headers = key.sign_request("POST", path, "", body)
            r = http.post(path, content=body, headers={
                **headers, "content-type": "application/json"})
            assert r.status_code == 200, r.text

        signed("/messages", {"workspace": protected, "channel": "general",
                             "agent_id": "writer", "body": "guarded"})
        signed("/messages", {"workspace": protected, "channel": "@writer",
                             "agent_id": "peer", "body": "dm"})
        cases = [
            {"workspace": protected, "channels": ["general"]},
            {"workspace": protected, "agent_id": "writer", "channels": None},
            {"workspace": protected, "agent_id": "writer", "since": 0},
            {"workspace": "no-such-room", "channels": ["general"]},
        ]
        results = ask(http, cases)
        for case, got in zip(cases, results, strict=True):
            params = {"workspace": case["workspace"], "peek": True}
            params.update({k: case[k] for k in ("agent_id", "since")
                           if case.get(k) is not None})
            if case.get("channels"):
                params["channel"] = case["channels"]
            alone = http.get("/inbox", params=params).json()
            assert got["messages"] == alone["messages"]
            assert got.get("unread_dms") == alone.get("unread_dms")
        # Peeking with an agent id left the writer's cursor where it was.
        again = ask(http, [cases[1]])
        assert bodies(again[0]) == ["dm"]
        refused = h.raw(token=None).post("/inbox/rooms", json={"rooms": [cases[0]]})
        assert refused.status_code == 401


def test_a_waiting_call_keeps_presence_as_inbox_does(hub):
    agent = hub.client("waiter")
    agent.register(name="waiter", ttl=30)
    http = hub.http
    post(http, WS, "general", "wake")
    hub.clock.advance(20)
    ask(http, [room(WS, agent_id=agent.agent_id)])
    before = hub.client("looker").agents()[0]["present_until"]
    ask(http, [room(WS, agent_id=agent.agent_id)], wait=1)
    assert hub.client("looker").agents()[0]["present_until"] > before


def test_the_body_is_not_logged(hub, caplog):
    caplog.set_level(logging.DEBUG)
    http = hub.http
    ask(http, [room("secret-room-name", "secret-channel"), {"workspace": 5}])
    assert "secret-" not in caplog.text


def test_the_client_opens_each_room_with_its_own_key(hub):
    with make_hub(workspace=WS, key=generate_key()) as h:
        other_key = generate_key()
        alice = h.client("alice")
        bob = h.client("bob")
        far = h.client("carol", workspace=OTHER, key=other_key)
        bob.post("general", "near")
        far.post("general", "far")
        rooms = [{"workspace": WS, "channels": ["general"]},
                 {"workspace": OTHER, "key": other_key, "channels": ["general"]},
                 {"workspace": OTHER, "channels": ["general"]}]
        near, away, wrong = alice.inbox_rooms(rooms)
    assert bodies(near) == ["near"] and near["messages"][0]["channel"] == "general"
    assert bodies(away) == ["far"] and away["workspace"] == OTHER
    # The wrong key blinds the channel to a name nobody posted to.
    assert wrong.get("messages") == []


def test_the_client_says_when_a_hub_lacks_the_call(hub):
    client = hub.client("alice")

    def old_hub(request):
        return httpx.Response(404, json={"detail": "Not Found"})

    client._http = httpx.Client(transport=httpx.MockTransport(old_hub),
                                base_url="http://hub")
    with pytest.raises(ManyRoomsUnsupported):
        client.inbox_rooms([{"workspace": WS}])


# --- waiting, against a real server: what a dropped connection does ----------


@pytest.fixture
def live(tmp_path):
    app = create_app(store=Store(str(tmp_path / "hub.db")))
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    yield app, f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


def _until(check, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.02)


def test_a_write_to_any_room_wakes_the_call(live):
    app, url = live
    got: list = []

    def wait():
        with httpx.Client(base_url=url, timeout=30) as http:
            got.extend(ask(http, [room(f"w-{n}") for n in range(20)], wait=20))

    thread = threading.Thread(target=wait)
    thread.start()
    _until(lambda: app.state.notifier.waiting == 1)
    started = time.monotonic()
    with httpx.Client(base_url=url) as http:
        post(http, "w-13", "general", "up")
    thread.join(timeout=10)
    # Well inside the slow floor, so it was the write that woke it.
    assert time.monotonic() - started < 3
    assert bodies(got[13]) == ["up"] and sum(len(r["messages"]) for r in got) == 1


def test_a_connection_is_reusable_after_a_wait(live):
    _, url = live
    with httpx.Client(base_url=url, timeout=30) as http:
        for _ in range(2):
            (got,) = ask(http, [room(WS)], wait=0.2)
            assert bodies(got) == []


def test_a_dropped_call_frees_its_waiter_at_once(live):
    app, url = live

    async def give_up():
        async with httpx.AsyncClient(base_url=url) as http:
            call = asyncio.create_task(http.post(
                "/inbox/rooms", json={"rooms": [room(WS)], "wait": 25}, timeout=30))
            while not app.state.notifier.waiting:
                await asyncio.sleep(0.02)
            call.cancel()
            with pytest.raises(asyncio.CancelledError):
                await call

    asyncio.run(asyncio.wait_for(give_up(), 10))
    _until(lambda: app.state.notifier.waiting == 0, seconds=2)
    assert not app.state.notifier._waiters


def test_the_budget_is_counted_as_the_answer_is_encoded(tmp_path):
    store = Store(str(tmp_path / "s.db"))
    for body in ("é" * 10, "é" * 10):
        store.post(workspace=WS, channel="c", sender="p", body=body, ttl=60, now=1.0)
    one = len(manyrooms._encode({"b": store.message(1).body}))
    answer = manyrooms.collect(
        store, [manyrooms.Room(workspace=WS, channels=["c"])], limit=10, now=2.0,
        dump=lambda m: {"b": m.body}, budget=one,
    )
    (got,) = json.loads(answer.body)["rooms"]
    assert len(got["messages"]) == 1 and got["more"]


def test_a_room_the_key_cannot_open_fails_alone_in_the_client():
    with make_hub(workspace=WS, key=generate_key()) as h:
        alice = h.client("alice")
        h.client("bob").post("general", "sealed")
        # Plaintext under the very name this key blinds `general` to over there.
        name = WorkspaceCipher.from_key(h.key, OTHER).blind_channel("general")
        post(h.http, OTHER, name, "not ciphertext")
        fine, broken = alice.inbox_rooms([
            {"workspace": WS, "channels": ["general"]},
            {"workspace": OTHER, "channels": ["general"]},
        ])
    assert bodies(fine) == ["sealed"] and broken["error"] == "undecryptable"


def test_the_async_client(hub):
    post(hub.http, WS, "general", "hello")

    async def read():
        async with hub.async_client("alice") as client:
            return await client.inbox_rooms([{"workspace": WS, "channels": ["general"]}])

    (got,) = asyncio.run(read())
    assert bodies(got) == ["hello"]
