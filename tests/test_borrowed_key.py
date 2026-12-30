"""An invite that carries no key and names none, opened with a key already held.

The recipient supplies a default or linked key, and nothing used to check it was
the inviter's: the join reported success, encrypted, and the two sides heard
nothing from each other. The invite's proof-of-room is the check, so it has to
pass before that key registers or writes anything.
"""

from __future__ import annotations

import pytest
from test_bridge_links import (  # noqa: F401 - fixtures
    front,
    payload,
    sign_in,
    signed,
)
from test_mcp import call, make_bridge
from test_mcp_hosted import hub, invite_for  # noqa: F401 - hub is a fixture

from switchboard import InviteError
from switchboard.crypto import generate_key
from switchboard.invite import PROBE_SENTINEL, Invite
from switchboard.testing import hub as make_hub

PROBE = "coord/join-probe/t"


@pytest.fixture
def plain():
    with make_hub(workspace="w_plain") as handle:
        handle.client("inviter", register=True).board_set(PROBE, PROBE_SENTINEL, ttl=86400)
        yield handle


def keyless(handle, **fields) -> str:
    fields.setdefault("probe", PROBE)
    return Invite(url=handle.url, workspace=handle.workspace, **fields).encode()


def agents_on(handle) -> list[str]:
    return [a["name"] for a in handle.client("looker").agents()]


BAD = [("plaintext room", {}, 0), ("expired proof", {}, 86_401),
       ("no proof", {"probe": ""}, 0)]


@pytest.mark.parametrize("_why, fields, later", BAD)
def test_from_invite_refuses_a_borrowed_key_it_cannot_prove(
        plain, monkeypatch, _why, fields, later):
    monkeypatch.setenv("SWITCHBOARD_KEY", generate_key())
    plain.advance(later)
    client = plain.client_class().from_invite(keyless(plain, **fields), agent_id="joiner")
    for act in (lambda: client.register(name="joiner"),
                lambda: client.board_set("note", "x"),
                lambda: client.post("build", "x"),
                lambda: client.inbox()):
        with pytest.raises(InviteError, match="carries no key"):
            act()


def test_from_invite_accepts_a_borrowed_key_that_opens_the_proof(monkeypatch):
    key = generate_key()
    with make_hub(workspace="w_sealed", key=key) as handle:
        handle.client("inviter").board_set(PROBE, PROBE_SENTINEL)
        monkeypatch.setenv("SWITCHBOARD_KEY", key)
        client = handle.client_class().from_invite(keyless(handle))
        client.post("build", "in the right room")


def test_the_local_bridge_does_not_join_on_an_unproven_key(hub, monkeypatch, plain):  # noqa: F811
    monkeypatch.setenv("SWITCHBOARD_KEY", generate_key())
    monkeypatch.setattr("switchboard.mcp_server.Client", plain.client_class())
    bridge = make_bridge(plain, "local")
    out, _ = call(bridge, "join_room", invite=keyless(plain))
    assert out["joined"] is False and "carries no key" in out["error"]
    assert not bridge._rooms


def test_the_cli_join_refuses_and_remembers_nothing(plain, monkeypatch, capsys):
    from switchboard import cli

    monkeypatch.setenv("SWITCHBOARD_KEY", generate_key())
    monkeypatch.setattr(cli, "Client", plain.client_class())
    remembered = []
    monkeypatch.setattr(cli, "_remember_invited", lambda *a, **k: remembered.append(a))
    assert cli.main(["join", keyless(plain)]) != 0
    assert not remembered
    assert "carries no key" in capsys.readouterr().err


@pytest.mark.parametrize("fields, later", [({}, 0), ({"probe": ""}, 0), (None, 86_401)])
def test_the_hosted_join_refuses_a_linked_key_that_opens_no_proof(
        signed, hub, fields, later):  # noqa: F811
    server, _, _ = signed
    tokens = sign_in(server, hub.key)
    inviter = hub.client("inviter")
    inviter.board_set(PROBE, PROBE_SENTINEL, ttl=86400)
    if fields == {}:                      # a plaintext room, so the key is wrong
        blob = Invite(url=hub.url, workspace="w_other", token=None, probe=PROBE).encode()
    else:
        blob = invite_for(hub, key=None, **{"probe": PROBE, **(fields or {})})
    hub.advance(later)
    before = hub.store.stats()
    data, _ = payload(front(server, "join_room", tokens["access_token"], invite=blob))
    assert data["joined"] is False and "carries no key" in data["error"]
    assert hub.store.stats() == before


def test_the_sign_in_page_does_not_file_a_room_its_key_cannot_prove(signed, hub):  # noqa: F811
    server, _, _ = signed
    blob = Invite(url=hub.url, workspace="w_other", probe=PROBE, note="repo").encode()
    with pytest.raises(AssertionError, match="carries no key"):
        sign_in(server, f"{hub.key}\n{blob}")


def test_the_sign_in_page_files_a_proven_keyless_room(signed, hub):  # noqa: F811
    server, _, _ = signed
    hub.client("inviter").board_set(PROBE, PROBE_SENTINEL)
    tokens = sign_in(server, f"{hub.key}\n{invite_for(hub, 'repo', key=None, probe=PROBE)}")
    hub.advance(86_401)
    data, _ = payload(front(server, "join_room", tokens["access_token"], name="repo"))
    assert data["joined"] is True


def test_an_unnamed_keyless_line_does_not_decide_which_key_files_a_named_room(signed, hub):  # noqa: F811
    server, _, _ = signed
    named = invite_for(hub, "repo", key_id="ops")
    unnamed = invite_for(hub, "repo", key=None)
    tokens = sign_in(server, f"{unnamed}\n{named}")
    data, _ = payload(front(server, "join_room", tokens["access_token"], name="repo"))
    assert data["joined"] is True
