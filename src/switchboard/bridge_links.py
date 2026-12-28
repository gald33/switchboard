"""Signing in to a hosted bridge: a person's keys, held for them, sealed.

The hosted bridge (`switchboard-mcp --hosted`, see mcp_server.py) is an
encryption service for apps that cannot encrypt on their own. Without an
account it can only act on a key the conversation hands it, which is fine for
a throwaway room and wrong for a permanent one: a team key pasted into a chat
lives in the transcript, and the model has no business holding it.

So a person can *link* their keys instead. ChatGPT signs in over OAuth, and
the sign-in page takes the keys however the person holds them: invites, the
`SWITCHBOARD_KEY...` lines of their environment, or a bare key. From then on
an invite made with `switchboard invite --no-key` (the room, without its key)
is enough: the bridge fills the key in from the link. One team key opens
every room made under it, which is the design, so the link is a keyring
(key id -> key and write key) first. It also keeps where each key is used, so
the key's lobby, the meeting place every holder shares, is a room too, and
the rooms the pasted invites named, so they can be joined by name.

**How the keyring is kept.** Nothing that opens it is stored:

- The bridge issues two random 256-bit tokens per link, an access token
  (an hour) and a refresh token (90 days, renewed on every use). It stores
  only their SHA-256, to find the row.
- Each row's keyring is sealed with AES-GCM under a key derived by HKDF from
  that row's token, salted with the bridge's own seal key. Opening it takes
  both: the token, which only the signed-in app holds and presents on each
  call, and the seal key, which only the running bridge holds. A copy of the
  database opens nothing, with or without the seal key.
- A refresh rotates both tokens and re-seals under the new pair. A spent
  refresh token presented again, after a short grace for a retried request,
  means someone else has a copy: the whole link is deleted.

What this does not change is the trust model of any hosted integration:
while a request is being served, the bridge has the token and the seal key,
so it can open the keyring and act with it. That is the service.

**Pairs** (with `--pairing`; see bridge_pairs.py). A pair record changes as it
is used, and a request holds one token, so records are not in the keyring.
Each sign-in carries a random data key inside its sealed payload — so it is
sealed under each of its tokens — and its records are sealed under that key in
their own table. A trigger deletes them with the link's last token, whichever
release deletes it.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode, urlsplit

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import pairing
from .bridge_pairs import LinkPairs, MemoryPairs, PairingSignIns, base_config
from .crypto import CryptoError, _decode_key
from .invite import Invite, InviteError
from .pairing import PairingError, PairRecord
from .rooms import DEFAULT_KEY_ID, env_var_for, lobby_token, write_key_env_var_for

#: The one scope: use the keys you linked.
SCOPE = "keys"
ACCESS_SECONDS = 3600
REFRESH_SECONDS = 90 * 86400
#: How long a spent refresh token may be presented again without it counting
#: as theft: a client that lost the response to its refresh and retried.
REFRESH_GRACE_SECONDS = 60
CODE_SECONDS = 600
#: Where an app may ask for the code to be sent. A sign-in page is a place
#: people paste keys; a client that could name any redirect could collect
#: them. Loopback is allowed too, for testing on your own machine.
DEFAULT_REDIRECT_HOSTS = ("chatgpt.com",)
MAX_KEYS = 32
MAX_REDIRECTS = 5
MAX_FORM = 64 * 1024

INVITE_PATTERN = re.compile(r"swb1_[A-Za-z0-9_-]+")

PROTECTED_RESOURCE_PATH = "/.well-known/oauth-protected-resource"
AUTH_SERVER_PATH = "/.well-known/oauth-authorization-server"
AUTHORIZE_PATH = "/oauth/authorize"
TOKEN_PATH = "/oauth/token"
REGISTER_PATH = "/oauth/register"
REVOKE_PATH = "/oauth/revoke"

_SEAL_INFO = b"switchboard/bridge-link/v1/"


class LinkError(Exception):
    """An OAuth error, as the spec names them (`invalid_grant`, ...)."""

    def __init__(self, error: str, description: str = "") -> None:
        super().__init__(description or error)
        self.error, self.description = error, description


def hub_key(url: str) -> str:
    return url.strip().rstrip("/").lower()


def _b64e(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _lookup(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# -- the keyring -------------------------------------------------------------


#: `SWITCHBOARD_KEY_<ID>=...` and friends, as an environment or `.env` holds
#: them, with or without `export` and quotes.
#: The value is group 3, and None where it is empty.
ENV_LINE = re.compile(
    r"""^\s*(?:export\s+)?(SWITCHBOARD_[A-Z0-9_]+)\s*=\s*"""
    r"""(?:(["']?)([^"'\s]+)\2\s*|(["'])\4\s*)?$""")
#: `SWITCHBOARD_KEY_*` names that are settings, not keys.
_NOT_KEYS = {"SWITCHBOARD_KEY_EPOCH_PERIOD"}
LOBBY = "lobby"
MAX_ROOMS = 64


def _same_id(a: str, b: str) -> bool:
    """Key ids compared the way the environment files them: `team/ops` and
    `TEAM_OPS` are the same variable, so they are the same key."""
    return env_var_for(a or DEFAULT_KEY_ID) == env_var_for(b or DEFAULT_KEY_ID)


def _is_key(value: str) -> bool:
    try:
        return len(_decode_key(value)) >= 32
    except (CryptoError, ValueError):
        return False


@dataclass
class Keyring:
    """What a sign-in links: keys, where they are used, and the rooms named.

    - `keys`: key id -> {"key", "write_key"?, "hub"?}. The same shape an
      environment has (`SWITCHBOARD_KEY_<ID>`, `SWITCHBOARD_WRITE_KEY_<ID>`),
      so a key-less invite resolves here exactly as it would on the machine
      it was made on. `hub` is where the key's lobby is.
    - `tokens`: hub -> hub token (`SWITCHBOARD_TOKEN`).
    - `rooms`: the rooms the pasted invites were for, without their keys, so
      a signed-in person can join one by name with no invite at all.

    Every key also opens its lobby, the meeting place every holder of the key
    shares (`rooms.lobby_token`), so that is a room too, derived rather than
    kept.
    """

    keys: dict[str, dict[str, str]] = field(default_factory=dict)
    tokens: dict[str, str] = field(default_factory=dict)
    rooms: list[dict[str, str]] = field(default_factory=list)
    #: The bridge pairs, so `pair:` names mean a pair and no room is filed
    #: under one. Only matters while filing; not stored.
    reserve_pairs: bool = field(default=False, compare=False)

    def to_json(self) -> dict[str, Any]:
        return {"keys": self.keys, "tokens": self.tokens, "rooms": self.rooms}

    @classmethod
    def from_json(cls, data: Any) -> Keyring:
        data = data if isinstance(data, dict) else {}
        return cls(keys=dict(data.get("keys") or {}), tokens=dict(data.get("tokens") or {}),
                   rooms=list(data.get("rooms") or []))

    @classmethod
    def from_text(cls, text: str, hubs: frozenset[str] | None = None,
                  prove: Callable[[Invite], str | None] | None = None,
                  allow_empty: bool = False, reserve_pairs: bool = False) -> Keyring:
        """Everything linkable in what a person pasted.

        Three shapes, mixed freely, because people hold keys in different
        places: invites (`swb1_...`, as `switchboard invite` prints them),
        environment lines (`SWITCHBOARD_KEY=...`, `SWITCHBOARD_KEY_OPS=...`,
        `SWITCHBOARD_WRITE_KEY...`, `SWITCHBOARD_TOKEN`, `SWITCHBOARD_URL`,
        `SWITCHBOARD_WORKSPACE`), or one bare key on its own.

        An invite that leaves its key out and names none is filed only if the
        key it would be filed under passes its proof-of-room. `prove` checks
        that against the hub, and returns why not.
        """
        ring = cls(reserve_pairs=reserve_pairs)
        env: dict[str, str] = {}
        leftovers: list[str] = []
        pasted: list[Invite] = []
        for line in (text or "").splitlines():
            invites = INVITE_PATTERN.findall(line)
            for blob in invites:
                pasted.append(Invite.decode(blob))
            match = ENV_LINE.match(line)
            if match and not invites:
                env[match.group(1)] = match.group(3) or ""
            elif not invites:
                leftovers.extend(line.split())
        # Invites that say which key they mean go first, so that one which
        # does not never decides where a room they also name is filed.
        unproven: list[tuple[str, Invite]] = []
        for invite in sorted(pasted, key=lambda i: 0 if i.key else 1 + i.borrows_key):
            filed = len(ring.rooms)
            ring._add_invite(invite, hubs)
            if invite.borrows_key and len(ring.rooms) > filed:
                unproven.append((ring.rooms[-1]["name"], invite))
        ring._add_env(env, hubs)
        if leftovers:
            if len(leftovers) == 1 and _is_key(leftovers[0]) and not ring.keys:
                ring._add_key(DEFAULT_KEY_ID, leftovers[0], None, ring._hub(env, hubs))
            else:
                raise InviteError(
                    "some of what you pasted is not an invite, a SWITCHBOARD_... line or "
                    "a key. Paste one of those per line.")
        if not ring.keys and not (allow_empty and not pasted and not leftovers):
            raise InviteError("nothing to link: paste an invite (swb1_...), your "
                              "SWITCHBOARD_KEY lines, or the key itself")
        for room in ring.rooms:
            if ring._find(room["key_id"]) is None:
                raise InviteError(
                    f"the room {room['name']!r} needs key {room['key_id']!r}, and nothing "
                    "pasted carries it. Add the key, or an invite made without --no-key.")
        if len(ring.keys) > MAX_KEYS or len(ring.rooms) > MAX_ROOMS:
            raise InviteError(f"at most {MAX_KEYS} keys and {MAX_ROOMS} rooms per sign-in")
        for name, invite in unproven:
            completed = ring.complete(invite)
            why = prove(completed) if prove is not None else (
                "this invite carries no key and names none, and nothing here can check "
                "its proof-of-room. Nothing was registered or written.")
            if why is not None:
                raise InviteError(f"the room {name!r}: {why} Or take that line out.")
        return ring

    # -- building --

    @staticmethod
    def _hub(env: dict[str, str], hubs: frozenset[str] | None) -> str | None:
        url = env.get("SWITCHBOARD_URL")
        if url:
            return url
        return next(iter(hubs)) if hubs and len(hubs) == 1 else None

    @staticmethod
    def _check_hub(url: str, hubs: frozenset[str] | None) -> None:
        if hubs is not None and hub_key(url) not in hubs:
            raise InviteError(f"{url} is not a hub this bridge serves "
                              f"({', '.join(sorted(hubs))})")

    def _find(self, key_id: str) -> str | None:
        return next((k for k in self.keys if _same_id(k, key_id)), None)

    def _add_key(self, key_id: str, key: str, write_key: str | None,
                 hub: str | None) -> None:
        held = self._find(key_id)
        if held is not None and self.keys[held]["key"] != key:
            raise InviteError(f"two different keys are pasted under the key id "
                              f"{key_id!r}; link them one at a time")
        entry = self.keys.setdefault(held or key_id, {"key": key})
        if write_key:
            entry["write_key"] = write_key
        if hub and "hub" not in entry:
            entry["hub"] = hub

    def _add_room(self, url: str, workspace: str, workspace_token: str, key_id: str,
                  name: str) -> None:
        if any(r["workspace"] == workspace and hub_key(r["url"]) == hub_key(url)
               for r in self.rooms):
            return
        taken = {r["name"] for r in self.rooms} | {LOBBY}
        base = " ".join(name.split())[:60] or workspace[:24]
        # A prefix that means something else is rewritten: a suffix would not
        # remove it.
        reserved = (LOBBY + ":",) + ((pairing.HANDLE_PREFIX,) if self.reserve_pairs else ())
        if base.startswith(reserved):
            base = base.replace(":", " -", 1)
        name, n = base, 2
        while name in taken:
            name, n = f"{base} ({n})", n + 1
        self.rooms.append({"name": name, "url": url, "workspace": workspace,
                           "workspace_token": workspace_token, "key_id": key_id})

    def _add_invite(self, invite: Invite, hubs: frozenset[str] | None) -> None:
        self._check_hub(invite.url, hubs)
        key_id = invite.key_id or DEFAULT_KEY_ID
        if invite.key:
            self._add_key(key_id, invite.key, invite.write_key, invite.url)
        # A key-less invite is only a room: fine alongside its key, pasted
        # elsewhere in the same box. `from_text` checks that it was.
        if invite.token:
            self.tokens[hub_key(invite.url)] = invite.token
        if not invite.workspace.startswith("lobby-"):
            self._add_room(invite.url, invite.workspace, invite.workspace_token, key_id,
                           invite.note)

    def _add_env(self, env: dict[str, str], hubs: frozenset[str] | None) -> None:
        if not env:
            return
        hub = self._hub(env, hubs)
        if env.get("SWITCHBOARD_URL"):
            self._check_hub(env["SWITCHBOARD_URL"], hubs)
        writes = {name: value for name, value in env.items()
                  if name.startswith("SWITCHBOARD_WRITE_KEY")}
        for name, value in env.items():
            if not name.startswith("SWITCHBOARD_KEY") or name in _NOT_KEYS:
                continue
            key_id = DEFAULT_KEY_ID if name == "SWITCHBOARD_KEY" else \
                name[len("SWITCHBOARD_KEY_"):].lower()
            if not _is_key(value):
                raise InviteError(f"{name} does not hold a key (at least 32 bytes, as "
                                  "base64url or hex)")
            self._add_key(key_id, value, writes.pop(write_key_env_var_for(key_id), None),
                          hub)
        if writes:
            raise InviteError(f"{sorted(writes)[0]} has no key beside it to belong to")
        if env.get("SWITCHBOARD_TOKEN") and hub:
            self.tokens[hub_key(hub)] = env["SWITCHBOARD_TOKEN"]
        if env.get("SWITCHBOARD_WORKSPACE") and hub and self._find(DEFAULT_KEY_ID):
            self._add_room(hub, env["SWITCHBOARD_WORKSPACE"], "", DEFAULT_KEY_ID, "")

    # -- reading --

    def key_ids(self) -> list[str]:
        return sorted(self.keys)

    def room_names(self) -> list[str]:
        return [r["name"] for r in self.rooms] + sorted(self._lobbies())

    def _lobbies(self) -> dict[str, str]:
        """Lobby name -> key id, for every key whose hub is known. The team
        key's is plain 'lobby'; any other key's is 'lobby:<key id>'."""
        plain = self._find(DEFAULT_KEY_ID) or (next(iter(self.keys))
                                               if len(self.keys) == 1 else None)
        return {(LOBBY if key_id == plain else f"{LOBBY}:{key_id}"): key_id
                for key_id, entry in self.keys.items() if entry.get("hub")}

    def room(self, name: str) -> Invite:
        """A named room, as a complete invite, or `InviteError` naming the
        rooms there are."""
        name = " ".join((name or "").split())
        for entry in self.rooms:
            if entry["name"] == name:
                return self.complete(Invite(
                    url=entry["url"], workspace=entry["workspace"],
                    workspace_token=entry.get("workspace_token", ""),
                    key_id=entry.get("key_id", ""), note=entry["name"]))
        key_id = self._lobbies().get(name)
        if key_id is not None:
            entry = self.keys[key_id]
            # The lobby is derived from the key, so it is the one room a key
            # opens with nothing else to remember but where the key is used.
            return Invite(url=entry["hub"], workspace_token=lobby_token(entry["key"]),
                          key=entry["key"], key_id=key_id, note=LOBBY,
                          token=self.tokens.get(hub_key(entry["hub"])))
        known = ", ".join(repr(n) for n in self.room_names()) or "none"
        raise InviteError(f"no linked room is called {name!r}. Linked rooms: {known}.")

    def holds(self, key: str | None) -> bool:
        return bool(key) and any(e["key"] == key for e in self.keys.values())

    def complete(self, invite: Invite) -> Invite:
        """`invite` with its key, write key and token filled in from here.

        A key the invite carries outranks the keyring, as it does in
        `Invite.resolve_key`. A key it names and this keyring lacks is
        refused rather than guessed: the right workspace on the wrong key is
        a room that looks exactly like a quiet one.
        """
        if invite.key:
            return invite
        key_id = invite.key_id or DEFAULT_KEY_ID
        held = self._find(key_id)
        if held is None:
            linked = ", ".join(repr(k) for k in self.key_ids()) or "none"
            raise InviteError(
                f"this invite leaves its key out and needs key {key_id!r}, which is not "
                f"among the keys linked to this sign-in ({linked}). Sign in again and "
                "paste that key, or an invite that carries it.")
        entry = self.keys[held]
        return replace(
            invite, key=entry["key"],
            write_key=invite.write_key or entry.get("write_key"),
            token=invite.token or self.tokens.get(hub_key(invite.url)),
        )


@dataclass(frozen=True)
class Link:
    """A signed-in request's link: who it is, and the keyring it opened."""

    link_id: str
    client_id: str
    keyring: Keyring
    created: float
    #: What this sign-in's pair records are sealed under; None for a sign-in
    #: made before there were any.
    data_key: bytes | None = field(default=None, repr=False)


# -- the store ---------------------------------------------------------------


_SCHEMA = """
CREATE TABLE IF NOT EXISTS tokens (
    lookup TEXT PRIMARY KEY,
    link_id TEXT NOT NULL,
    kind TEXT NOT NULL,          -- 'access', 'refresh', or 'spent'
    client_id TEXT NOT NULL,
    sealed BLOB,                 -- NULL once a spent token's grace is over
    expires REAL NOT NULL,
    spent_at REAL
);
CREATE INDEX IF NOT EXISTS tokens_link ON tokens(link_id);
CREATE TABLE IF NOT EXISTS pair_records (
    link_id TEXT NOT NULL,
    slot BLOB NOT NULL,          -- HMAC of the name: nothing in the clear
    sealed BLOB NOT NULL,
    PRIMARY KEY (link_id, slot)
);
-- In the database rather than in this code, so that records die with their
-- link even under a release that has never heard of them.
CREATE TRIGGER IF NOT EXISTS pair_records_die_with_link
AFTER DELETE ON tokens
WHEN NOT EXISTS (SELECT 1 FROM tokens WHERE link_id = OLD.link_id)
BEGIN DELETE FROM pair_records WHERE link_id = OLD.link_id; END;
"""


class LinkStore:
    """Tokens and the keyrings sealed under them. See the module docstring."""

    def __init__(self, path: str | Path, seal_key: bytes,
                 clock: Callable[[], float] = time.time) -> None:
        if len(seal_key) < 32:
            raise ValueError("the seal key must be at least 32 bytes")
        self._seal_key = seal_key
        self._clock = clock
        #: Reentrant: a `transaction()` holds it across the reads inside.
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.execute("PRAGMA secure_delete = ON")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextlib.contextmanager
    def transaction(self) -> Iterator[None]:
        """This store's lock and a write transaction; joins one already open."""
        with self._lock:
            if self._db.in_transaction:
                yield
                return
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    # -- sealing --

    def _key(self, token: str, kind: str) -> bytes:
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=self._seal_key,
                    info=_SEAL_INFO + kind.encode()).derive(token.encode())

    def _seal(self, token: str, kind: str, payload: dict[str, Any]) -> bytes:
        nonce = os.urandom(12)
        return nonce + AESGCM(self._key(token, kind)).encrypt(
            nonce, json.dumps(payload).encode(), _lookup(token).encode())

    def _open(self, token: str, kind: str, sealed: bytes | None) -> dict[str, Any] | None:
        if not sealed or len(sealed) < 13:
            return None
        try:
            raw = AESGCM(self._key(token, kind)).decrypt(
                sealed[:12], sealed[12:], _lookup(token).encode())
        except InvalidTag:
            return None
        return json.loads(raw)

    # -- rows --

    def _purge(self, now: float) -> None:
        self._db.execute("DELETE FROM tokens WHERE expires < ?", (now,))
        self._db.execute("UPDATE tokens SET sealed = NULL WHERE kind = 'spent' AND "
                         "spent_at < ?", (now - REFRESH_GRACE_SECONDS,))

    def _insert_pair(self, payload: dict[str, Any], now: float) -> tuple[str, str]:
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        for token, kind, ttl in ((access, "access", ACCESS_SECONDS),
                                 (refresh, "refresh", REFRESH_SECONDS)):
            self._db.execute(
                "INSERT INTO tokens (lookup, link_id, kind, client_id, sealed, expires) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (_lookup(token), payload["link_id"], kind, payload["client_id"],
                 self._seal(token, kind, payload), now + ttl))
        return access, refresh

    def issue(self, client_id: str, keyring: Keyring,
              pairs: list[dict[str, Any]] | None = None) -> tuple[str, str, str]:
        """A new link holding `keyring`, and `pairs` (records as JSON) if the
        sign-in made any. Returns (link_id, access, refresh)."""
        now = self._clock()
        data_key = secrets.token_bytes(32)
        payload = {"link_id": secrets.token_urlsafe(16), "client_id": client_id,
                   "created": now, "keyring": keyring.to_json(), "dk": _b64e(data_key)}
        with self._lock:
            self._purge(now)
            with self.transaction():
                access, refresh = self._insert_pair(payload, now)
                held = LinkPairs(self, payload["link_id"], data_key)
                for record in pairs or []:
                    held.save(PairRecord.from_json(record, origin="the new pair"))
        return payload["link_id"], access, refresh

    def open_token(self, token: str) -> Link | None:
        """The link behind any token that still opens one."""
        with self._lock:
            row = self._db.execute("SELECT kind, sealed FROM tokens WHERE lookup = ?",
                                   (_lookup(token),)).fetchone()
        if row is None:
            return None
        kind = "access" if row[0] == "access" else "refresh"
        payload = self._open(token, kind, row[1])
        return _link(payload) if payload else None

    def end(self, link: Link) -> list[PairRecord]:
        """Delete the link, and hand back the pair records it held."""
        records: list[PairRecord] = []
        with self.transaction():
            if link.data_key is not None:
                held = LinkPairs(self, link.link_id, link.data_key)
                for name in held.names():
                    with contextlib.suppress(PairingError):
                        record = held.get(name)
                        if record is not None:
                            records.append(record)
            self._db.execute("DELETE FROM tokens WHERE link_id = ?", (link.link_id,))
        return records

    def open_access(self, token: str) -> Link | None:
        """The link behind an access token, or None for anything else."""
        now = self._clock()
        with self._lock:
            row = self._db.execute(
                "SELECT kind, sealed, expires FROM tokens WHERE lookup = ?",
                (_lookup(token),)).fetchone()
        if row is None or row[0] != "access" or row[2] < now:
            return None
        payload = self._open(token, "access", row[1])
        return _link(payload) if payload else None

    def refresh(self, token: str, client_id: str) -> tuple[str, str, str]:
        """Rotate a refresh token. Returns (link_id, access, refresh).

        Raises `LinkError("invalid_grant")` for anything but a live refresh
        token of this client — and deletes the whole link when a spent one
        comes back after its grace, since then two parties hold it.
        """
        now = self._clock()
        lookup = _lookup(token)
        with self._lock:
            self._purge(now)
            row = self._db.execute(
                "SELECT link_id, kind, client_id, sealed, expires, spent_at FROM tokens "
                "WHERE lookup = ?", (lookup,)).fetchone()
            if row is None or row[4] < now:
                raise LinkError("invalid_grant", "unknown or expired refresh token")
            link_id, kind, owner, sealed, _, spent_at = row
            if kind == "spent" and (sealed is None
                                    or now - (spent_at or 0) > REFRESH_GRACE_SECONDS):
                self._db.execute("DELETE FROM tokens WHERE link_id = ?", (link_id,))
                raise LinkError("invalid_grant", "refresh token reused; the link is revoked")
            if kind not in ("refresh", "spent") or not hmac.compare_digest(owner, client_id):
                raise LinkError("invalid_grant", "not a refresh token of this client")
            payload = self._open(token, "refresh", sealed)
            if payload is None:
                raise LinkError("invalid_grant", "refresh token does not open its link")
            self._db.execute("BEGIN")
            try:
                if kind == "refresh":
                    # Spent, not deleted: seeing it again is how theft shows.
                    self._db.execute(
                        "UPDATE tokens SET kind = 'spent', spent_at = ? WHERE lookup = ?",
                        (now, lookup))
                    self._db.execute(
                        "DELETE FROM tokens WHERE link_id = ? AND kind = 'access'",
                        (link_id,))
                access, refresh = self._insert_pair(payload, now)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return link_id, access, refresh

    def revoke(self, token: str) -> None:
        """Delete the link behind any of its tokens. Unknown tokens are ignored."""
        with self._lock:
            row = self._db.execute("SELECT link_id FROM tokens WHERE lookup = ?",
                                   (_lookup(token),)).fetchone()
            if row is not None:
                self._db.execute("DELETE FROM tokens WHERE link_id = ?", (row[0],))

    def revoke_link(self, link_id: str) -> None:
        with self._lock:
            self._db.execute("DELETE FROM tokens WHERE link_id = ?", (link_id,))


def _link(payload: dict[str, Any]) -> Link:
    return Link(link_id=payload["link_id"], client_id=payload["client_id"],
                keyring=Keyring.from_json(payload.get("keyring")),
                created=float(payload.get("created") or 0),
                data_key=_b64d(payload["dk"]) if payload.get("dk") else None)


# -- the authorization server ------------------------------------------------


@dataclass
class Reply:
    status: int
    body: bytes = b""
    content_type: str | None = None
    headers: dict[str, str] = field(default_factory=dict)


def _json(status: int, body: Any, headers: dict[str, str] | None = None) -> Reply:
    return Reply(status, json.dumps(body).encode(), "application/json", headers or {})


def _oauth_error(error: str, description: str = "", status: int = 400) -> Reply:
    body = {"error": error}
    if description:
        body["error_description"] = description
    return _json(status, body)


def _redirect_ok(uri: str, hosts: frozenset[str]) -> bool:
    try:
        parts = urlsplit(uri)
    except ValueError:
        return False
    host = (parts.hostname or "").lower()
    if parts.fragment or not host:
        return False
    if parts.scheme == "https" and host in hosts:
        return True
    return parts.scheme == "http" and (host in ("localhost", "::1") or host.startswith("127."))


class OAuthServer:
    """The bridge's own authorization server, for linking keys.

    Clients register without a database: a `client_id` is the client's
    redirect URIs and name, signed with a key derived from the seal key, so
    registering costs nothing to keep and cannot be forged. Codes live in
    memory for ten minutes.
    """

    def __init__(self, store: LinkStore, issuer: str, seal_key: bytes, *,
                 operator: str = "", hubs: frozenset[str] | None = None,
                 redirect_hosts: tuple[str, ...] = DEFAULT_REDIRECT_HOSTS,
                 clock: Callable[[], float] = time.time,
                 pairing: bool = False) -> None:
        #: Whether the sign-in page takes a pairing code (`--pairing`).
        self.pairing = pairing
        #: How a pairing reaches the hub; set by the front door, as `prove` is.
        self.connect: Any = None
        #: How a pasted keyless invite is checked against its hub. Set by the
        #: front door that serves this sign-in; without it such a room is refused.
        self.prove: Callable[[Invite], str | None] | None = None
        self.store = store
        self.issuer = issuer.rstrip("/")
        self.operator = operator or "an unnamed operator"
        self.hubs = hubs
        self.redirect_hosts = frozenset(h.lower() for h in redirect_hosts)
        self._clock = clock
        self._sign_key = HKDF(algorithm=hashes.SHA256(), length=32, salt=seal_key,
                              info=b"switchboard/bridge-oauth/v1").derive(b"client")
        self._lock = threading.Lock()
        self._codes: dict[str, dict[str, Any]] = {}
        self.pairings = PairingSignIns(self)

    @property
    def resource_metadata_url(self) -> str:
        return self.issuer + PROTECTED_RESOURCE_PATH

    def challenge(self, error: str, description: str) -> str:
        """A `WWW-Authenticate` value pointing a client at the sign-in."""
        safe = description.replace("\\", "").replace('"', "'")
        return (f'Bearer resource_metadata="{self.resource_metadata_url}", '
                f'error="{error}", error_description="{safe}"')

    # -- signing --

    def _sign(self, data: dict[str, Any]) -> str:
        raw = _b64e(json.dumps(data, separators=(",", ":")).encode())
        mac = hmac.new(self._sign_key, raw.encode(), hashlib.sha256).digest()[:16]
        return f"{raw}.{_b64e(mac)}"

    def _unsign(self, blob: str) -> dict[str, Any] | None:
        raw, _, mac = (blob or "").partition(".")
        want = hmac.new(self._sign_key, raw.encode(), hashlib.sha256).digest()[:16]
        try:
            if not hmac.compare_digest(_b64d(mac), want):
                return None
            data = json.loads(_b64d(raw))
        except (ValueError, TypeError):
            return None
        return data if isinstance(data, dict) else None

    def _client(self, client_id: str) -> dict[str, Any] | None:
        if not client_id.startswith("swbc_"):
            return None
        data = self._unsign(client_id[5:])
        if data is None or data.get("t") != "client":
            return None
        return data

    # -- routing --

    def handle(self, method: str, path: str, query: str, headers: Any,
               body: bytes) -> Reply | None:
        """Answer an OAuth request, or None when `path` is not one."""
        if method == "GET" and path in (PROTECTED_RESOURCE_PATH,
                                        PROTECTED_RESOURCE_PATH + "/mcp"):
            return _json(200, self.protected_resource())
        if method == "GET" and path == AUTH_SERVER_PATH:
            return _json(200, self.metadata())
        if path == REGISTER_PATH and method == "POST":
            return self._register(body)
        if path == AUTHORIZE_PATH and method in ("GET", "POST"):
            if method == "GET":
                return self._authorize_page(_form(query.encode()))
            return self._authorize_submit(_form(body))
        if path == TOKEN_PATH and method == "POST":
            return self._token(_form(body))
        if path == REVOKE_PATH and method == "POST":
            token = _form(body).get("token")
            if token:
                link = self.store.open_token(token)
                if link is not None:
                    self.end_link(link)
                else:
                    self.store.revoke(token)
            return Reply(200)
        if path in (REGISTER_PATH, AUTHORIZE_PATH, TOKEN_PATH, REVOKE_PATH):
            return _json(405, {"error": "method not allowed"})
        return None

    def protected_resource(self) -> dict[str, Any]:
        return {
            "resource": self.issuer,
            "authorization_servers": [self.issuer],
            "scopes_supported": [SCOPE],
            "bearer_methods_supported": ["header"],
            "resource_documentation":
                "https://github.com/gald33/switchboard/blob/main/docs/chatgpt.md",
        }

    def metadata(self) -> dict[str, Any]:
        return {
            "issuer": self.issuer,
            "authorization_endpoint": self.issuer + AUTHORIZE_PATH,
            "token_endpoint": self.issuer + TOKEN_PATH,
            "registration_endpoint": self.issuer + REGISTER_PATH,
            "revocation_endpoint": self.issuer + REVOKE_PATH,
            "scopes_supported": [SCOPE],
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none"],
            "authorization_response_iss_parameter_supported": True,
        }

    # -- registration --

    def _register(self, body: bytes) -> Reply:
        try:
            request = json.loads(body or b"{}")
        except ValueError:
            return _oauth_error("invalid_client_metadata", "expected JSON")
        if not isinstance(request, dict):
            return _oauth_error("invalid_client_metadata", "expected a JSON object")
        uris = request.get("redirect_uris")
        if (not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECTS
                or not all(isinstance(u, str) and len(u) <= 512 for u in uris)):
            return _oauth_error("invalid_redirect_uri", "give 1 to 5 redirect_uris")
        refused = [u for u in uris if not _redirect_ok(u, self.redirect_hosts)]
        if refused:
            return _oauth_error(
                "invalid_redirect_uri",
                f"this bridge sends sign-ins to {', '.join(sorted(self.redirect_hosts))} "
                f"(or loopback) only, not {refused[0]}")
        name = _clean(request.get("client_name")) or urlsplit(uris[0]).hostname or "an app"
        client_id = "swbc_" + self._sign({"t": "client", "r": uris, "n": name})
        return _json(201, {
            "client_id": client_id,
            "client_id_issued_at": int(self._clock()),
            "client_name": name,
            "redirect_uris": uris,
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
        })

    # -- authorization --

    def _check_request(self, params: dict[str, str]) -> tuple[dict[str, Any] | None, Reply | None]:
        """Validate an authorization request. Errors that can be sent back
        to the client are redirected there; the rest are shown here."""
        client = self._client(params.get("client_id", ""))
        if client is None:
            return None, self._page(400, "Unknown app",
                                    "<p>This sign-in link names an app this bridge does "
                                    "not know. Start again from the app.</p>")
        redirect = params.get("redirect_uri") or (
            client["r"][0] if len(client["r"]) == 1 else "")
        if redirect not in client["r"]:
            return None, self._page(400, "Wrong return address",
                                    "<p>This sign-in link would send you somewhere the "
                                    "app did not register. Start again from the app.</p>")
        state = params.get("state", "")

        def back(error: str, description: str) -> Reply:
            return self._send_back(redirect, state, {"error": error,
                                                     "error_description": description})

        if params.get("response_type") != "code":
            return None, back("unsupported_response_type", "only 'code' is supported")
        if not params.get("code_challenge") or params.get("code_challenge_method") != "S256":
            return None, back("invalid_request", "PKCE with S256 is required")
        resource = params.get("resource", "")
        if resource and resource.rstrip("/") not in (self.issuer, self.issuer + "/mcp"):
            return None, back("invalid_target", "this server issues tokens for itself only")
        scope = params.get("scope", SCOPE) or SCOPE
        if set(scope.split()) - {SCOPE}:
            return None, back("invalid_scope", f"the only scope is {SCOPE!r}")
        return {"client_id": params["client_id"], "name": client["n"],
                "redirect_uri": redirect, "state": state,
                "code_challenge": params["code_challenge"], "resource": resource,
                "exp": self._clock() + CODE_SECONDS}, None

    def _authorize_page(self, params: dict[str, str], error: str = "",
                        status: int = 200) -> Reply:
        request, refusal = self._check_request(params)
        if refusal is not None:
            return refusal
        return self._form_page(request, error, status)

    def _form_page(self, request: dict[str, Any], error: str = "", status: int = 200) -> Reply:
        name = html.escape(request["name"])
        host = html.escape(urlsplit(request["redirect_uri"]).hostname or "")
        operator = html.escape(self.operator)
        signed = html.escape(self._sign({"t": "authorize", **request}))
        problem = f'<p class="error">{html.escape(error)}</p>' if error else ""
        pair_field = f"""
<label for="pairing_code">Pairing code (optional)</label>
<p>Paste only a code <strong>you</strong> just made with <code>switchboard pair
start</code> on your own machine. A code somebody sent you pairs {name} with
<strong>them</strong>: they read what it writes there, and what they write reaches it.
Continue only if you started this sign-in from your own app just now. With a code, the
keys above may be left empty. The bridge's operator can read everything said over the
pair, and any shared room you offer over it.</p>
<textarea id="pairing_code" name="pairing_code" rows="3" autocomplete="off"
 spellcheck="false"></textarea>""" if self.pairing else ""
        required = "" if self.pairing else " required"
        body = f"""
<p><strong>{name}</strong> (returning to <strong>{host}</strong>) wants to use your
Switchboard keys through this bridge.</p>
<p>The Switchboard hub can't read your rooms: what it stores is encrypted, and keys
never reach it. {name} can't encrypt on its own, so this bridge, an optional encryption
service run by {operator}, does it for {name}. That protects your rooms from the hub,
but it is not end-to-end encryption: as with any hosted integration, the service works
with your rooms' contents while it acts for you. For business or confidential work,
connect agents to the hub directly instead.</p>
<p>Your keys are stored sealed under this sign-in's tokens, which only {name} holds. A copy
of the bridge's database opens nothing, and a sign-in unused for 90 days is deleted.</p>
{problem}
<form method="post" action="{AUTHORIZE_PATH}">
<input type="hidden" name="request" value="{signed}">
<label for="invites">Paste your key, one per line in any of these shapes: an invite from
<code>switchboard invite</code>; the <code>SWITCHBOARD_KEY</code> lines from your
environment (<code>SWITCHBOARD_KEY_&lt;ID&gt;</code>, <code>SWITCHBOARD_WRITE_KEY</code> and
<code>SWITCHBOARD_TOKEN</code> too); or the key on its own.</label>
<textarea id="invites" name="invites" rows="6"{required} autocomplete="off"
 spellcheck="false"
 placeholder="swb1_...&#10;SWITCHBOARD_KEY=...&#10;SWITCHBOARD_KEY_OPS=..."></textarea>{pair_field}
<p>Afterwards, {name} can join each key's lobby and the rooms your invites named, by
name. For other rooms, give it <code>switchboard invite --no-key</code>: the invite names
the room, and the bridge supplies the key, so the conversation never holds it.</p>
<button type="submit" name="action" value="link">{"Link" if self.pairing else "Link keys"}</button>
<button type="submit" name="action" value="deny" formnovalidate class="quiet">Cancel</button>
</form>"""
        return self._page(status, "Link your Switchboard keys", body,
                          form_action=self._form_action(request))

    @staticmethod
    def _form_action(request: dict[str, Any]) -> str:
        origin = urlsplit(request["redirect_uri"])
        return f"'self' {origin.scheme}://{origin.netloc}"

    def _issue_code(self, request: dict[str, Any], keyring: Keyring,
                    pairs: list[dict[str, Any]] | None = None) -> tuple[str, Reply]:
        code = secrets.token_urlsafe(32)
        now = self._clock()
        with self._lock:
            for stale in [c for c, v in self._codes.items() if v["exp"] < now]:
                del self._codes[stale]
            self._codes[code] = {**request, "keyring": keyring, "pairs": pairs or [],
                                 "exp": now + CODE_SECONDS}
        return code, self._send_back(request["redirect_uri"], request["state"],
                                     {"code": code})

    def _code_deadline(self) -> float:
        return self._clock() + CODE_SECONDS

    def _authorize_submit(self, form: dict[str, str]) -> Reply:
        if self.pairing and "pending" in form:
            return self.pairings.step(form)
        request = self._unsign(form.get("request", ""))
        if request is None or request.get("t") != "authorize" or \
                request.get("exp", 0) < self._clock():
            return self._page(400, "Sign-in expired",
                              "<p>This sign-in page has expired. Start again from the "
                              "app.</p>")
        if form.get("action") == "deny":
            return self._send_back(request["redirect_uri"], request["state"],
                                   {"error": "access_denied"})
        if form.get("pairing_code", "").strip():
            if not self.pairing:
                return self._form_page(
                    {k: v for k, v in request.items() if k != "t"},
                    "This bridge does not pair.", 400)
            return self.pairings.begin(request, form)
        try:
            keyring = Keyring.from_text(form.get("invites", ""), self.hubs, self.prove,
                                        reserve_pairs=self.pairing)
        except InviteError as exc:
            return self._form_page({k: v for k, v in request.items() if k != "t"},
                                   str(exc), 400)
        return self._issue_code(request, keyring)[1]

    def _send_back(self, redirect: str, state: str, params: dict[str, str]) -> Reply:
        query = {**params, "iss": self.issuer}
        if state:
            query["state"] = state
        joiner = "&" if urlsplit(redirect).query else "?"
        return Reply(302, headers={"Location": redirect + joiner + urlencode(query)})

    # -- tokens --

    def _token(self, form: dict[str, str]) -> Reply:
        grant = form.get("grant_type")
        client_id = form.get("client_id", "")
        if self._client(client_id) is None:
            return _oauth_error("invalid_client", "unknown client_id", 401)
        if grant == "authorization_code":
            with self._lock:
                code = self._codes.pop(form.get("code", ""), None)
            if code is None or code["exp"] < self._clock():
                return _oauth_error("invalid_grant", "unknown or expired code")
            if code["client_id"] != client_id or \
                    form.get("redirect_uri", code["redirect_uri"]) != code["redirect_uri"]:
                return _oauth_error("invalid_grant", "code was issued to another client")
            verifier = form.get("code_verifier", "")
            expected = _b64e(hashlib.sha256(verifier.encode()).digest())
            if not verifier or not hmac.compare_digest(expected, code["code_challenge"]):
                return _oauth_error("invalid_grant", "PKCE verification failed")
            resource = form.get("resource", "")
            if resource and resource.rstrip("/") not in (self.issuer, self.issuer + "/mcp"):
                return _oauth_error("invalid_target", "tokens are for this server only")
            _, access, refresh = self.store.issue(client_id, code["keyring"],
                                                  code.get("pairs"))
            if code.get("pairs"):
                self._announce_pairs(access)
        elif grant == "refresh_token":
            try:
                _, access, refresh = self.store.refresh(form.get("refresh_token", ""),
                                                        client_id)
            except LinkError as exc:
                return _oauth_error(exc.error, exc.description)
        else:
            return _oauth_error("unsupported_grant_type")
        return _json(200, {"access_token": access, "token_type": "Bearer",
                           "expires_in": ACCESS_SECONDS, "refresh_token": refresh,
                           "scope": SCOPE}, {"Pragma": "no-cache"})

    # -- pairs --

    def pairs_of(self, link: Link) -> LinkPairs | None:
        if link.data_key is None:
            return None
        return LinkPairs(self.store, link.link_id, link.data_key)

    def pair_base(self, link: Link, url: str) -> Any:
        return base_config(url, link.keyring.tokens.get(hub_key(url)))

    def _announce_pairs(self, access: str) -> None:
        """Leave this side's record in each new pair's room, now that the person
        has continued. Best effort: the first use of the pair writes it too."""
        link = self.store.open_access(access)
        held = self.pairs_of(link) if link is not None else None
        if held is None:
            return
        for name in held.names():
            with contextlib.suppress(*pairing.hub_errors(), PairingError, CryptoError,
                                     OSError):
                record = held.get(name)
                if record is not None:
                    pairing.resolve(name, self.pair_base(link, record.url), store=held,
                                    connect=self.connect, now=self._clock())

    def end_link(self, link: Link) -> None:
        """Delete a sign-in, then tell each of its pairs it ended."""
        records = self.store.end(link)
        for record in records:
            gone = MemoryPairs()
            gone.save(record)
            with contextlib.suppress(*pairing.hub_errors(), PairingError, CryptoError,
                                     OSError):
                pairing.forget(record.name, self.pair_base(link, record.url), store=gone,
                               connect=self.connect, now=self._clock())

    # -- the page --

    def _page(self, status: int, title: str, body: str,
              form_action: str = "'self'") -> Reply:
        page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} · Switchboard</title>
<style>
:root {{ color-scheme: light dark; --fg:#1b1d21; --bg:#fbfbfa; --muted:#5d6470;
  --line:#d9dce1; --accent:#2f5bd3; --error:#b3261e; }}
@media (prefers-color-scheme: dark) {{ :root {{ --fg:#e8e9ec; --bg:#141518;
  --muted:#a2a8b3; --line:#34373d; --accent:#8aa8ff; --error:#ff8a80; }} }}
body {{ margin:0; background:var(--bg); color:var(--fg);
  font:16px/1.55 system-ui, -apple-system, "Segoe UI", sans-serif; }}
main {{ max-width:36rem; margin:0 auto; padding:2.5rem 16px; }}
h1 {{ font-size:1.4rem; margin:0 0 1rem; }}
p, label {{ color:var(--muted); }} strong {{ color:var(--fg); }}
code {{ font-size:.9em; }}
label {{ display:block; margin-top:1.25rem; }}
textarea {{ box-sizing:border-box; width:100%; margin:.5rem 0; padding:.6rem;
  font:14px ui-monospace, monospace; color:var(--fg); background:transparent;
  border:1px solid var(--line); border-radius:6px; }}
button {{ font:inherit; padding:.55rem 1.1rem; border-radius:6px; border:0;
  background:var(--accent); color:#fff; cursor:pointer; margin-right:.5rem; }}
button.quiet {{ background:transparent; color:var(--muted); border:1px solid var(--line); }}
.error {{ color:var(--error); }}
</style></head>
<body><main><h1>{html.escape(title)}</h1>{body}</main></body></html>"""
        return Reply(status, page.encode(), "text/html; charset=utf-8", {
            "Content-Security-Policy": ("default-src 'none'; style-src 'unsafe-inline'; "
                                        f"form-action {form_action}; frame-ancestors 'none'; "
                                        "base-uri 'none'"),
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
        })


def _clean(value: Any) -> str:
    """A client-supplied name, trimmed to one short printable line."""
    if not isinstance(value, str):
        return ""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())[:60]


def _form(body: bytes) -> dict[str, str]:
    if len(body) > MAX_FORM:
        return {}
    try:
        parsed = parse_qs(body.decode(), keep_blank_values=True)
    except UnicodeDecodeError:
        return {}
    return {k: v[0] for k, v in parsed.items() if v}


def seal_key_from_env(value: str | None) -> bytes | None:
    """`SWITCHBOARD_BRIDGE_SEAL_KEY`: at least 32 bytes, as base64url or hex."""
    if not value:
        return None
    text = value.strip()
    for decode in (bytes.fromhex, _b64d):
        try:
            key = decode(text)
        except ValueError:
            continue
        if len(key) >= 32:
            return key
    raise ValueError("SWITCHBOARD_BRIDGE_SEAL_KEY must be at least 32 random bytes, as "
                     "hex or base64url (make one with: python3 -c 'import secrets; "
                     "print(secrets.token_urlsafe(32))')")
