"""A hosted bridge paired from its sign-in page (docs/design/bridge-pairing.md).

The other machine is a real `PairStore` in a temporary directory, the bridge a
real server on a socket, and the hub in-process. Codes are made here and never
printed.
"""

from __future__ import annotations

import concurrent.futures
import html
import secrets
import shutil
import sqlite3
import threading
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from test_bridge_links import (
    FORM,
    ISSUER,
    REDIRECT,
    SEAL,
    _authorize_query,
    _Clock,
    _pkce,
    _register,
    _ring,
    front,
    payload,
    sign_in,
)
from test_mcp_hosted import OPERATOR, hub, invite_for  # noqa: F401 - hub is a fixture
from test_mcp_http import rpc, send

from switchboard import bridge_links, bridge_pairs, mcp_server, pairing
from switchboard.bridge_links import LinkStore, OAuthServer
from switchboard.bridge_pairs import LinkPairs
from switchboard.client import SwitchboardError
from switchboard.config import ClientConfig
from switchboard.mcp_server import HostedBridges, hosted_relay, make_hosted_server


@pytest.fixture
def paired_bridge(hub, tmp_path):  # noqa: F811
    bridges = HostedBridges(hosted_relay(OPERATOR, ISSUER), hubs=[hub.url])
    oauth = OAuthServer(LinkStore(tmp_path / "links.db", SEAL, hub.clock), ISSUER, SEAL,
                        operator=OPERATOR, hubs=bridges.hubs, clock=hub.clock,
                        pairing=True)
    server = make_hosted_server(bridges, "127.0.0.1", 0, oauth=oauth)
    yield server, oauth, bridges
    server.server_close()
    bridges.close()


@pytest.fixture
def writes(hub, monkeypatch):  # noqa: F811
    """Every message and board write any client makes, as (workspace, what)."""
    seen: list[tuple[str, str]] = []
    cls = mcp_server.Client
    for method in ("post", "board_set", "register", "acquire"):
        real = getattr(cls, method)

        def spy(self, *args, _real=real, _method=method, **kwargs):
            seen.append((self.config.workspace, _method))
            return _real(self, *args, **kwargs)

        monkeypatch.setattr(cls, method, spy)
    return seen


class Laptop:
    """The owner's own machine."""

    def __init__(self, hub, directory) -> None:  # noqa: F811
        self.hub = hub
        self.store = pairing.PairStore(directory)
        self.base = ClientConfig(url=hub.url, token=hub.token, workspace="laptop",
                                 peer_log="", stash_db="")

    def connect(self, config, *, agent_id):
        return mcp_server.Client(config, agent_id=agent_id)

    def start(self, name: str = "laptop-bot") -> str:
        return pairing.start(self.base, store=self.store, connect=self.connect, name=name,
                             now=self.hub.clock()).code

    def collect(self, name: str = "laptop-bot"):
        return pairing.collect(name, self.base, store=self.store, connect=self.connect,
                               now=self.hub.clock())

    def resolve(self, name: str = "laptop-bot"):
        return pairing.resolve(name, self.base, store=self.store, connect=self.connect,
                               now=self.hub.clock())

    def client(self, name: str = "laptop-bot"):
        return self.connect(self.resolve(name).config, agent_id="laptop")


@pytest.fixture
def laptop(hub, tmp_path):  # noqa: F811
    return Laptop(hub, tmp_path / "laptop")


class Browser:
    def __init__(self, server) -> None:
        self.server = server
        self.client_id = _register(server).json()["client_id"]
        self.verifier, challenge = _pkce()
        page = send(server, "GET",
                    "/oauth/authorize?" + _authorize_query(self.client_id, challenge))
        assert page.status_code == 200, page.text
        self.request = page.text.split('name="request" value="')[1].split('"')[0]

    def post(self, **form):
        return send(self.server, path="/oauth/authorize", headers=FORM, body=urlencode(form))

    def submit(self, code: str, invites: str = ""):
        return self.post(request=self.request, invites=invites, pairing_code=code,
                         action="link")

    def press(self, page, action: str):
        signed = page.text.split('name="pending" value="')[1].split('"')[0]
        return self.post(pending=html.unescape(signed), action=action)

    def tokens(self, redirect) -> dict:
        code = parse_qs(urlsplit(redirect.headers["Location"]).query)["code"][0]
        response = send(self.server, path="/oauth/token", headers=FORM, body=urlencode({
            "grant_type": "authorization_code", "code": code, "client_id": self.client_id,
            "redirect_uri": REDIRECT, "code_verifier": self.verifier, "resource": ISSUER}))
        assert response.status_code == 200, response.text
        return {**response.json(), "client_id": self.client_id}


def pair_up(server, laptop, name: str = "laptop-bot", invites: str = "") -> dict:
    """The whole page flow. Returns the token response."""
    browser = Browser(server)
    waiting = browser.submit(laptop.start(name), invites)
    assert waiting.status_code == 200 and "pair wait" in waiting.text, waiting.text
    assert laptop.collect(name).state == "paired"
    compare = browser.press(waiting, "check")
    assert laptop.store.get(name).sas in compare.text, compare.text
    done = browser.press(compare, "continue")
    assert done.status_code == 302, done.text
    return browser.tokens(done)


def tool(server, tokens, tool_name: str, **arguments):
    data, result = payload(front(server, tool_name, tokens["access_token"], **arguments))
    return data, result["isError"]


# -- end to end ---------------------------------------------------------------


def test_pairing_from_the_page_makes_a_working_room(paired_bridge, laptop):
    server, _, _ = paired_bridge
    tokens = pair_up(server, laptop)

    said, error = tool(server, tokens, "say", channel="pair", message="from the bridge",
                       room="pair:laptop-bot")
    assert not error, said
    assert said["pair"]["state"] == "paired"
    with laptop.client() as mine:
        bodies = [m.get("body") for m in mine.read_channels(
            [mine._blind_channel("pair")], limit=50)]
        assert any("from the bridge" in str(b) for b in bodies)
        mine.acquire("docs/shared.md")
    claimed, _ = tool(server, tokens, "claim", resource="docs/shared.md",
                      room="pair:laptop-bot")
    assert claimed["acquired"] is False
    listed, _ = tool(server, tokens, "linked_keys")
    assert listed["pairs"] == ["pair:laptop-bot"]
    # No secret in anything the model was shown.
    record = laptop.store.get("laptop-bot")
    everything = str([said, claimed, listed])
    assert record.secret not in everything
    assert laptop.resolve().config.key not in everything


def test_the_bridge_follows_the_other_sides_heal(paired_bridge, laptop, hub):  # noqa: F811
    server, _, _ = paired_bridge
    tokens = pair_up(server, laptop)
    tool(server, tokens, "roster", room="pair:laptop-bot")
    pairing.heal("laptop-bot", laptop.base, store=laptop.store, connect=laptop.connect,
                 now=hub.clock())
    hub.clock.advance(mcp_server.PAIR_RECHECK + 1)
    data, error = tool(server, tokens, "claim", resource="x", room="pair:laptop-bot")
    assert not error, data
    assert data["pair"]["generation"] == 1
    assert any("healed" in w for w in data["pair"]["warnings"])


def test_join_room_by_pair_name_holds_the_handle_not_the_room(paired_bridge, laptop):
    server, _, _ = paired_bridge
    tokens = pair_up(server, laptop)
    auth = {"Authorization": f"Bearer {tokens['access_token']}"}
    opened = send(server, path="/mcp", headers=auth, body=rpc("initialize"))
    session = {**auth, "Mcp-Session-Id": opened.headers["Mcp-Session-Id"]}

    def in_session(tool_name, **arguments):
        return payload(send(server, path="/mcp", headers=session,
                            body=rpc("tools/call", name=tool_name, arguments=arguments)))

    joined, _ = in_session("join_room", name="pair:laptop-bot")
    assert joined["joined"] and joined["room"] == "pair:laptop-bot"
    claimed, _ = in_session("claim", resource="y")
    assert claimed["acquired"] and claimed["pair"]["name"] == "laptop-bot"


# -- nothing before continue ------------------------------------------------------


def test_nothing_is_written_to_the_pair_before_continue(paired_bridge, laptop, writes):
    server, _, _ = paired_bridge
    browser = Browser(server)
    code = laptop.start()
    handshake = pairing.handshake_room(pairing.PairingCode.decode(code).secret).workspace
    del writes[:]
    waiting = browser.submit(code)
    browser.press(waiting, "check")
    assert writes == [(handshake, "post")]          # the answer, and only that
    laptop.collect()
    del writes[:]
    compare = browser.press(waiting, "check")
    assert "Compare" in compare.text
    assert writes == []
    browser.tokens(browser.press(compare, "continue"))
    record = laptop.store.get("laptop-bot")
    assert pairing.pair_room(record.pair_secret).workspace in [w for w, _ in writes]


@pytest.mark.parametrize("action", ["mismatch", "cancel"])
def test_stopping_writes_nothing_and_says_to_forget(paired_bridge, laptop, writes, action):
    server, _, _ = paired_bridge
    browser = Browser(server)
    waiting = browser.submit(laptop.start())
    if action == "mismatch":
        laptop.collect()
        waiting = browser.press(waiting, "check")
    del writes[:]
    stopped = browser.press(waiting, action)
    assert "pair forget laptop-bot" in stopped.text
    assert writes == []
    again = browser.press(waiting, "continue")
    assert again.status_code == 400 and "pair forget" in again.text


def test_stopping_after_the_app_signed_in_does_not_claim_otherwise(paired_bridge, laptop):
    server, _, _ = paired_bridge
    browser = Browser(server)
    waiting = browser.submit(laptop.start())
    laptop.collect()
    compare = browser.press(waiting, "check")
    browser.tokens(browser.press(compare, "continue"))
    late = browser.press(compare, "mismatch")
    assert "Already linked" in late.text and "Nothing was linked" not in late.text


def test_an_expired_pending_sign_in_says_to_forget(paired_bridge, laptop, hub):  # noqa: F811
    server, _, _ = paired_bridge
    browser = Browser(server)
    waiting = browser.submit(laptop.start())
    hub.clock.advance(bridge_pairs.PENDING_SECONDS + 1)
    gone = browser.press(waiting, "check")
    assert "pair forget laptop-bot" in gone.text


def test_the_waiting_page_outlives_the_sign_in_request(paired_bridge, laptop,
                                                       hub):  # noqa: F811
    server, _, _ = paired_bridge
    browser = Browser(server)
    waiting = browser.submit(laptop.start())
    hub.clock.advance(bridge_links.CODE_SECONDS + 60)   # the first page's own expiry
    laptop.collect()
    compare = browser.press(waiting, "check")
    assert "Compare" in compare.text, compare.text
    assert browser.press(compare, "continue").status_code == 302


# -- resent forms -------------------------------------------------------------


def test_a_double_click_is_one_pairing(paired_bridge, laptop, writes):
    server, _, _ = paired_bridge
    browser = Browser(server)
    code = laptop.start()
    del writes[:]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda _: browser.submit(code), range(2))
    third = browser.submit(code)
    for page in (first, second, third):
        assert page.status_code == 200 and "pair wait" in page.text, page.text
    assert [m for _, m in writes] == ["post"]
    assert laptop.collect().state == "paired"
    compare = browser.press(second, "check")
    one = browser.press(compare, "continue")
    two = browser.press(compare, "continue")
    assert one.headers["Location"] == two.headers["Location"]
    assert browser.submit(code).headers["Location"] == one.headers["Location"]
    browser.tokens(one)


def test_the_same_code_from_another_sign_in_page_gets_nothing(paired_bridge, laptop):
    server, _, _ = paired_bridge
    code = laptop.start()
    Browser(server).submit(code)
    other = Browser(server).submit(code)
    assert other.status_code == 400 and 'name="pending"' not in other.text


def test_an_answer_the_hub_missed_is_sent_again(paired_bridge, laptop, monkeypatch):
    server, _, _ = paired_bridge
    browser = Browser(server)
    code = laptop.start()
    cls = mcp_server.Client
    real = cls.post

    def down(self, *args, **kwargs):
        raise SwitchboardError("unavailable", status=503)

    monkeypatch.setattr(cls, "post", down)
    waiting = browser.submit(code)
    assert 'name="pending"' in waiting.text, waiting.text
    monkeypatch.setattr(cls, "post", real)
    assert "pair wait" in browser.submit(code).text     # the same pending sign-in
    browser.press(waiting, "check")                     # resends
    assert laptop.collect().state == "paired"
    assert "Compare" in browser.press(waiting, "check").text


def test_at_the_cap_a_new_code_is_refused_unspent(paired_bridge, laptop, writes,
                                                  monkeypatch):
    server, _, _ = paired_bridge
    monkeypatch.setattr(bridge_pairs, "MAX_PENDING", 1)
    held = Browser(server)
    waiting = held.submit(laptop.start("first"))
    code = laptop.start("second")
    del writes[:]
    refused = Browser(server).submit(code)
    assert refused.status_code == 400 and "not been used" in refused.text
    assert writes == []
    laptop.collect("first")
    assert "Compare" in held.press(waiting, "check").text     # never evicted


def test_pasted_hub_token_reaches_accept(paired_bridge, laptop, hub, monkeypatch):  # noqa: F811
    server, _, _ = paired_bridge
    seen = []
    real = pairing.accept

    def spy(blob, base, **kwargs):
        seen.append(base.token)
        return real(blob, base, **kwargs)

    monkeypatch.setattr(pairing, "accept", spy)
    Browser(server).submit(laptop.start(),
                           f"SWITCHBOARD_KEY={'k' * 43}\nSWITCHBOARD_URL={hub.url}\n"
                           "SWITCHBOARD_TOKEN=private-perimeter")
    assert seen == ["private-perimeter"]


# -- the page -----------------------------------------------------------------


def test_the_page_warns_and_takes_nothing_from_the_url(paired_bridge, laptop):
    server, _, _ = paired_bridge
    browser = Browser(server)
    code = laptop.start()
    page = send(server, "GET", "/oauth/authorize?" + _authorize_query(
        browser.client_id, _pkce()[1], pairing_code=code))
    assert code not in page.text
    assert "Paste only a code" in page.text and "them</strong>" in page.text
    assert "Continue only if you started this sign-in" in page.text


def test_a_code_for_another_hub_makes_no_connection(paired_bridge, monkeypatch, hub):  # noqa: F811
    server, _, _ = paired_bridge
    code = pairing.PairingCode(
        url="https://elsewhere.example", secret=secrets.token_bytes(32),
        initiator=secrets.token_bytes(32), expires_at=int(hub.clock()) + 600,
        commit=secrets.token_bytes(16)).encode()
    monkeypatch.setattr(mcp_server, "Client",
                        lambda *a, **k: pytest.fail("connected to an unserved hub"))
    refused = Browser(server).submit(code)
    assert refused.status_code == 400 and "not a hub this bridge serves" in refused.text


def test_a_bridge_without_pairing_refuses_the_code(hub, tmp_path, laptop):  # noqa: F811
    bridges = HostedBridges(hosted_relay(OPERATOR, ISSUER), hubs=[hub.url])
    oauth = OAuthServer(LinkStore(tmp_path / "off.db", SEAL), ISSUER, SEAL,
                        operator=OPERATOR, hubs=bridges.hubs)
    server = make_hosted_server(bridges, "127.0.0.1", 0, oauth=oauth)
    try:
        browser = Browser(server)
        assert browser.submit(laptop.start()).status_code == 400
        tokens = sign_in(server, invite_for(hub))
        data, error = tool(server, tokens, "roster", room="pair:laptop-bot")
        assert error and data["state"] == "withheld"
    finally:
        server.server_close()
        bridges.close()


def test_a_code_in_a_tool_argument_is_refused_and_not_echoed(paired_bridge, laptop):
    server, _, _ = paired_bridge
    code = laptop.start()
    for arguments in ({"invite": code}, {"name": code}):
        response = front(server, "join_room", **arguments)
        data, result = payload(response)
        assert result["isError"] and data["state"] == "pairing_code_in_conversation"
        assert code not in response.text


# -- no fall-back -------------------------------------------------------------


def test_a_pair_room_is_that_pair_or_an_error(paired_bridge, laptop, writes, hub):  # noqa: F811
    server, oauth, _ = paired_bridge
    mine = pair_up(server, laptop, invites=invite_for(hub, note="repo"))
    theirs = sign_in(server, invite_for(hub, note="repo"))

    def refused(tokens, room, **extra):
        del writes[:]
        token = tokens["access_token"] if tokens else None
        data, result = payload(front(server, "say", token, channel="pair", message="m",
                                     room=room, **extra))
        assert result["isError"], data
        assert writes == []
        return data

    assert refused(None, "pair:laptop-bot")["error"] == "sign_in_required"
    assert refused(theirs, "pair:laptop-bot")["state"] == "unknown"
    assert refused(mine, "pair:nope")["pairs"] == ["pair:laptop-bot"]
    refused(mine, "pair:")
    refused(mine, "pair:../x")

    # The other side ends it: the same error, not the linked room.
    pairing.forget("laptop-bot", laptop.base, store=laptop.store, connect=laptop.connect,
                   now=hub.clock())
    assert refused(mine, "pair:laptop-bot")["state"] == "ended_by_peer"

    # A record that does not open, or for a hub no longer served.
    link = oauth.store.open_access(mine["access_token"])
    with oauth.store.transaction():
        oauth.store._db.execute("UPDATE pair_records SET sealed = ? WHERE link_id = ?",
                                (b"x" * 40, link.link_id))
    assert refused(mine, "pair:laptop-bot")["state"] == "store"


def test_unlink_tells_the_other_side_and_deletes(paired_bridge, laptop):
    server, oauth, _ = paired_bridge
    tokens = pair_up(server, laptop)
    tool(server, tokens, "unlink_keys")
    assert oauth.store._db.execute("SELECT COUNT(*) FROM pair_records").fetchone() == (0,)
    with pytest.raises(pairing.PairingError) as ended:
        laptop.resolve()
    assert ended.value.state == "ended_by_peer"


def test_a_hub_no_longer_served_is_refused_at_use(paired_bridge, laptop, writes):
    server, _, bridges = paired_bridge
    tokens = pair_up(server, laptop)
    tool(server, tokens, "roster", room="pair:laptop-bot")   # cached as usable
    bridges.hubs = frozenset({"http://elsewhere.invalid"})
    del writes[:]
    data, error = tool(server, tokens, "say", channel="pair", message="m",
                       room="pair:laptop-bot")
    assert error and data["state"] == "wrong_hub", data
    assert writes == []


@pytest.mark.parametrize("change", ["transcript", "generation"])
def test_a_changed_record_is_read_again_before_the_cache_expires(
        paired_bridge, laptop, monkeypatch, change):
    server, oauth, _ = paired_bridge
    tokens = pair_up(server, laptop)
    reads: list[str] = []
    real = pairing.resolve

    def counted(name, *args, **kwargs):
        reads.append(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(pairing, "resolve", counted)
    for _ in range(2):
        tool(server, tokens, "roster", room="pair:laptop-bot")
    assert len(reads) == 1

    held = oauth.pairs_of(oauth.store.open_access(tokens["access_token"]))
    record = held.get("laptop-bot")
    if change == "transcript":
        record.transcript = record.transcript[::-1]
    else:
        record.generation += 1
    held.save(record)
    tool(server, tokens, "roster", room="pair:laptop-bot")
    assert len(reads) == 2


def test_revoking_the_token_tells_the_other_side(paired_bridge, laptop):
    server, oauth, _ = paired_bridge
    tokens = pair_up(server, laptop)
    revoked = send(server, path="/oauth/revoke", headers=FORM,
                   body=urlencode({"token": tokens["access_token"]}))
    assert revoked.status_code == 200
    assert _count(oauth.store) == 0
    with pytest.raises(pairing.PairingError) as ended:
        laptop.resolve()
    assert ended.value.state == "ended_by_peer"


# -- names that look like something else --------------------------------------


@pytest.mark.parametrize("name", ["pair: review", "lobby:x"])
def test_reserved_prefixes_are_rewritten_when_filed(name):
    ring = bridge_links.Keyring(reserve_pairs=True)
    for workspace in ("one", "two"):
        ring._add_room("http://hub.invalid", workspace, "", "default", name)
    head, tail = name.split(":", 1)
    assert [r["name"] for r in ring.rooms] == [f"{head} -{tail}", f"{head} -{tail} (2)"]


def test_a_linked_room_named_like_a_pair_still_joins_with_pairing_off(
        hub, tmp_path):  # noqa: F811
    bridges = HostedBridges(hosted_relay(OPERATOR, ISSUER), hubs=[hub.url])
    oauth = OAuthServer(LinkStore(tmp_path / "off.db", SEAL, hub.clock), ISSUER, SEAL,
                        operator=OPERATOR, hubs=bridges.hubs, clock=hub.clock)
    server = make_hosted_server(bridges, "127.0.0.1", 0, oauth=oauth)
    try:
        tokens = sign_in(server, invite_for(hub, note="pair: review"))
        data, error = tool(server, tokens, "join_room", name="pair: review")
        assert not error and data["joined"], data
        data, error = tool(server, tokens, "join_room", name="pair:nope")
        assert error and data["state"] == "withheld", data
    finally:
        server.server_close()
        bridges.close()


def test_with_pairing_on_a_pair_name_never_opens_a_linked_room(paired_bridge, hub):  # noqa: F811
    server, _, _ = paired_bridge
    tokens = sign_in(server, invite_for(hub, note="pair: review"))
    data, error = tool(server, tokens, "join_room", name="pair: review")
    assert error and "joined" not in data, data
    data, error = tool(server, tokens, "join_room", name="pair - review")
    assert not error and data["joined"], data


def test_a_double_click_on_a_refused_code_shows_the_form_twice(
        paired_bridge, laptop, monkeypatch):
    server, _, _ = paired_bridge
    browser = Browser(server)
    code = laptop.start()
    both = threading.Event()
    real = bridge_pairs.PairingSignIns._again

    def arrived(self, *args):
        both.set()
        return real(self, *args)

    def refused(*args, **kwargs):
        assert both.wait(10)     # the second click is now waiting on the first
        raise pairing.PairingError("that code is no good", state="voided")

    monkeypatch.setattr(bridge_pairs.PairingSignIns, "_again", arrived)
    monkeypatch.setattr(pairing, "accept", refused)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        pages = list(pool.map(lambda _: browser.submit(code), range(2)))
    for page in pages:
        assert "that code is no good" in page.text, page.text
        assert 'name="pairing_code"' in page.text and "pair forget" not in page.text


@pytest.mark.parametrize("action", ["cancel", "mismatch"])
def test_stopping_long_after_continue_does_not_claim_the_link_ended(
        paired_bridge, laptop, hub, action):  # noqa: F811
    server, _, _ = paired_bridge
    browser = Browser(server)
    waiting = browser.submit(laptop.start())
    laptop.collect()
    compare = browser.press(waiting, "check")
    browser.tokens(browser.press(compare, "continue"))
    hub.clock.advance(bridge_links.CODE_SECONDS + 60)
    late = browser.press(compare, action)
    assert "can no longer stop" in late.text and "unlink your keys" in late.text
    assert "has ended" not in late.text and "Nothing was linked" not in late.text


# -- storage ------------------------------------------------------------------


def _record(name: str = "p") -> dict:
    return pairing.PairRecord(
        name=name, role=pairing.RESPONDER, secret="SECRETSECRET", transcript="t",
        url="https://hub.example", confirmed=True).to_json()


def _count(store: LinkStore) -> int:
    return store._db.execute("SELECT COUNT(*) FROM pair_records").fetchone()[0]


def _held(store: LinkStore, access: str) -> LinkPairs:
    link = store.open_access(access)
    return LinkPairs(store, link.link_id, link.data_key)


def test_records_are_sealed_and_follow_the_link(tmp_path):
    clock = _Clock()
    path = tmp_path / "links.db"
    store = LinkStore(path, SEAL, clock)
    _, access, refresh = store.issue("client", _ring(), [_record("sealed-name")])
    record = _held(store, access).get("sealed-name")
    record.generation = 3
    _held(store, access).save(record)                # an access token is enough
    _, access2, refresh2 = store.refresh(refresh, "client")
    assert _held(store, access2).get("sealed-name").generation == 3
    clock.now += 5
    _, access3, _ = store.refresh(refresh, "client")  # a retry inside the grace
    assert _held(store, access3).get("sealed-name").generation == 3
    raw = path.read_bytes()
    assert b"SECRETSECRET" not in raw and b"sealed-name" not in raw
    clock.now += bridge_links.REFRESH_GRACE_SECONDS + 1
    with pytest.raises(bridge_links.LinkError):
        store.refresh(refresh, "client")             # reuse burns the link
    assert _count(store) == 0


@pytest.mark.parametrize("ending", ["revoke", "expiry"])
def test_records_die_with_the_link(tmp_path, ending):
    clock = _Clock()
    store = LinkStore(tmp_path / "links.db", SEAL, clock)
    _, access, _ = store.issue("client", _ring(), [_record()])
    if ending == "revoke":
        store.revoke(access)
    else:
        clock.now += bridge_links.REFRESH_SECONDS + 1
        store.issue("client", _ring())
    assert _count(store) == 0


def test_a_request_in_flight_cannot_bring_a_record_back(tmp_path):
    store = LinkStore(tmp_path / "links.db", SEAL)
    _, access, _ = store.issue("client", _ring(), [_record()])
    held = _held(store, access)
    record = held.get("p")
    store.end(store.open_access(access))
    with pytest.raises(pairing.PairingError) as ended:
        held.save(record)
    assert ended.value.state == "ended" and _count(store) == 0


def test_two_links_do_not_open_each_others_rows(tmp_path):
    store = LinkStore(tmp_path / "links.db", SEAL)
    _, one, _ = store.issue("client", _ring(), [_record()])
    _, two, _ = store.issue("client", _ring(), [_record()])
    first, second = store.open_access(one), store.open_access(two)
    with store.transaction():
        store._db.execute("DELETE FROM pair_records WHERE link_id = ?", (second.link_id,))
        store._db.execute("UPDATE pair_records SET link_id = ? WHERE link_id = ?",
                          (second.link_id, first.link_id))
    assert _held(store, two).get("p") is None and _held(store, two).names() == []


def test_the_lock_excludes_other_instances_and_threads(tmp_path):
    """Two requests on one link each build their own LinkPairs."""
    store = LinkStore(tmp_path / "links.db", SEAL)
    _, access, _ = store.issue("client", _ring(), [_record()])

    def bump(_):
        held = _held(store, access)
        for _ in range(25):
            with held.lock():
                record = held.get("p")
                record.generation += 1
                held.save(record)

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(bump, range(4)))
    assert _held(store, access).get("p").generation == 100


def test_a_database_from_before_pairs_opens_and_the_old_code_keeps_them(tmp_path):
    """No existing row is rewritten; and the previous release's refresh and
    revoke, run over a new database, keep the data key and delete the records."""
    path = tmp_path / "links.db"
    old_schema = bridge_links._SCHEMA.split("CREATE TABLE IF NOT EXISTS pair_records")[0]
    old = sqlite3.connect(path, isolation_level=None)
    old.executescript(old_schema)
    store = LinkStore(tmp_path / "scratch.db", SEAL)
    payload_ = {"link_id": "L", "client_id": "client", "created": 1.0,
                "keyring": _ring().to_json()}
    token = secrets.token_urlsafe(32)
    old.execute("INSERT INTO tokens (lookup, link_id, kind, client_id, sealed, expires) "
                "VALUES (?, 'L', 'refresh', 'client', ?, ?)",
                (bridge_links._lookup(token), store._seal(token, "refresh", payload_), 2e12))
    old.close()
    shutil.copy(path, tmp_path / "upgraded.db")
    new = LinkStore(tmp_path / "upgraded.db", SEAL)
    _, access, _ = new.refresh(token, "client")
    link = new.open_access(access)
    assert link.keyring.keys == _ring().keys and link.data_key is None

    # The old code is the same refresh and a bare DELETE: it re-seals the whole
    # payload, and the trigger is in the database, not in the code.
    _, access, refresh = new.issue("client", _ring(), [_record()])
    _, access, refresh = new.refresh(refresh, "client")
    assert _held(new, access).get("p") is not None
    new.close()
    bare = sqlite3.connect(tmp_path / "upgraded.db", isolation_level=None)
    bare.execute("DELETE FROM tokens")
    assert bare.execute("SELECT COUNT(*) FROM pair_records").fetchone() == (0,)


def test_pairing_is_off_unless_asked_for(monkeypatch):
    base = ["--http", "--hosted", "--operator", "o"]
    monkeypatch.delenv("SWITCHBOARD_BRIDGE_PAIRING", raising=False)
    monkeypatch.delenv("SWITCHBOARD_BRIDGE_STORE", raising=False)
    assert mcp_server._parse_args(base).pairing is False
    with pytest.raises(SystemExit):
        mcp_server._parse_args([*base, "--pairing"])
