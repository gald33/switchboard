"""A direct message sealed under another key, and what `inbox` does with it.

The hub advances the read cursor as it hands messages out, so raising on one
body that would not open lost that message and every one beside it.
"""

from __future__ import annotations

import pytest
from test_mcp import call, make_bridge

from switchboard import mcp_server
from switchboard.crypto import generate_key, looks_sealed
from switchboard.testing import hub as make_hub

WS = "wrong-key-dm"


@pytest.fixture
def room(tmp_path):
    with make_hub(workspace=WS, key=generate_key()) as h:
        h.stash_db = str(tmp_path / "stash.db")
        yield h


def send_both(h, to: str) -> None:
    """A good message, then one sealed under a key the reader does not hold,
    addressed by the reader's hub-form id as the roster prints it."""
    h.client("friend").send(to, "readable")
    h.client("stranger", key=generate_key()).send(to, "sealed elsewhere")


def test_it_is_reported_and_kept_and_the_rest_arrive(room):
    reader = room.client("reader")
    send_both(room, reader.agent_id)
    good, bad = reader.inbox()
    assert good["body"] == "readable" and not good.get("unreadable")
    assert bad["unreadable"] and bad["wrong_key"] and looks_sealed(bad["body"])
    kept = []
    reader._stash.recover(WS, reader.agent_id, lambda m: kept.append(m) or False)
    assert [m["seq"] for m in kept] == [bad["seq"]]
    assert reader.inbox() == []


def test_the_mcp_inbox_says_so_without_the_envelope(room, monkeypatch):
    monkeypatch.setattr(mcp_server, "Client", room.client_class())
    bridge = make_bridge(room, "reader")
    send_both(room, bridge.client.agent_id)
    out, is_error = call(bridge, "inbox")
    assert not is_error
    good, bad = out["messages"]
    assert good["body"] == "readable"
    assert bad["body"] is None and "different key" in bad["hint"]


def test_the_cli_inbox_says_so(room, monkeypatch, capsys):
    from switchboard import cli

    monkeypatch.setattr(cli, "Client", room.client_class())
    monkeypatch.setenv("SWITCHBOARD_WORKSPACE", WS)
    monkeypatch.setenv("SWITCHBOARD_KEY", room.key)
    monkeypatch.setenv("SWITCHBOARD_URL", room.url)
    reader = room.client("reader")
    send_both(room, reader.agent_id)
    assert cli.main(["--agent-id", "reader", "inbox"]) == 0
    out = capsys.readouterr().out
    assert "readable" in out and "different key" in out


@pytest.mark.asyncio
async def test_the_async_inbox_does_the_same(room):
    import httpx

    from switchboard import AsyncClient

    reader = AsyncClient(
        room.client_config(agent_id="reader"), agent_id="reader",
        http=httpx.AsyncClient(transport=httpx.ASGITransport(app=room.app), base_url=room.url))
    send_both(room, reader.agent_id)
    good, bad = await reader.inbox()
    assert good["body"] == "readable" and bad["wrong_key"]
    await reader.aclose()


def test_a_kept_message_comes_back_once_it_can_be_opened(room):
    reader = room.client("reader")
    reader._stash.put(WS, reader.agent_id, {
        "seq": 1, "from": "x", "channel": "c", "type": "note", "wrong_key": True,
        "unreadable": True, "created_at": 0,
        "body": reader.cipher.seal({"b": "late", "ch": "build"}, "message.body")})
    [got] = reader.inbox()
    assert (got["channel"], got["body"], got["recovered"]) == ("build", "late", True)


def test_plaintext_in_a_sealed_room_is_withheld_and_the_rest_arrive(room):
    reader = room.client("reader")
    room.client("friend").send(reader.agent_id, "readable")
    room.client("plain", key="").send(reader.agent_id, "not sealed at all")
    good, bad = reader.inbox()
    assert good["body"] == "readable"
    assert bad["unreadable"] and bad["unsealed"] and bad["body"] is None
    assert "not sealed at all" not in str(bad)
    kept = []
    reader._stash.recover(WS, reader.agent_id, lambda m: kept.append(m) or False)
    assert kept == []


def test_the_mcp_and_cli_inboxes_never_show_the_plaintext(room, monkeypatch, capsys):
    from switchboard import cli

    monkeypatch.setattr(mcp_server, "Client", room.client_class())
    monkeypatch.setattr(cli, "Client", room.client_class())
    monkeypatch.setenv("SWITCHBOARD_WORKSPACE", WS)
    monkeypatch.setenv("SWITCHBOARD_KEY", room.key)
    monkeypatch.setenv("SWITCHBOARD_URL", room.url)
    plain = room.client("plain", key="")
    bridge = make_bridge(room, "bridged")
    plain.send(bridge.client.agent_id, "not sealed at all")
    out, is_error = call(bridge, "inbox")
    assert not is_error and "not sealed at all" not in str(out)
    assert "withheld" in out["messages"][0]["hint"]

    plain.send(room.client("reader").agent_id, "not sealed at all")
    assert cli.main(["--agent-id", "reader", "inbox"]) == 0
    printed = capsys.readouterr().out
    assert "withheld" in printed and "not sealed at all" not in printed
