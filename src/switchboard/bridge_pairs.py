"""Pairing a hosted bridge, as the responder in the ordinary protocol.

Nothing here is a new protocol: `pairing.py` does the handshake, and this is
where the bridge keeps what it produces and how a person drives it from the
sign-in page. See docs/design/bridge-pairing.md for the threat model.

- `MemoryPairs` holds one pending sign-in's record, in memory only.
- `LinkPairs` holds a signed-in link's records, sealed under that link's data
  key, in the same database as the sign-ins (`bridge_links.LinkStore`).
- `PairingSignIns` is the page: paste a code, wait for the other machine to
  collect, compare the SAS, continue.

The record is `quiet` until the person presses *continue*: nothing is written
into the pair room or a work room before that.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import html
import json
import os
import secrets
import sqlite3
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from . import pairing
from .config import ClientConfig
from .crypto import CryptoError
from .invite import InviteError
from .pairing import PairingError, PairRecord

#: How long a pending pairing sign-in waits for the other machine, from the
#: moment the code is accepted.
PENDING_SECONDS = 1800
#: Pending pairing sign-ins held at once. At the cap a new one is refused,
#: before its code is spent; one already waiting is never evicted.
MAX_PENDING = 256

_PAIR_INFO = b"switchboard/bridge-link/pairs/v1"


def base_config(url: str, token: str | None) -> ClientConfig:
    """What a hosted pairing call knows about its hub: the sign-in's own token
    for it, if one was linked, and nothing from the operator's environment."""
    return ClientConfig(
        url=url.rstrip("/"), url_source="pair", token=token,
        token_source="invite" if token else "none", workspace="bridge-pair",
        workspace_source="pair", timing_db=":memory:", peer_log="", stash_db="",
    )


class _ResponderStore:
    """The `pairing.Store` members a bridge never uses: it is only ever the
    responder, so it holds no pending handshake."""

    enabled = True

    def require(self) -> None:
        return None

    def pending(self, name: str) -> None:
        return None

    def save_pending(self, pending: Any) -> None:
        raise PairingError("a hosted bridge does not start pairings", state="withheld")

    def delete_pending(self, name: str) -> bool:
        return False

    def pending_names(self) -> list[str]:
        return []

    def taken(self, name: str) -> str | None:
        return f"there is already a pair called {name!r}" if self.get(name) else None

    def get(self, name: str) -> PairRecord | None:  # pragma: no cover - overridden
        raise NotImplementedError


class MemoryPairs(_ResponderStore):
    """One pending sign-in's pairs. Values are JSON text, as in a table, so a
    record changes only when it is saved."""

    def __init__(self) -> None:
        self._records: dict[str, str] = {}
        self._verdicts: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()

    def lock(self) -> contextlib.AbstractContextManager[Any]:
        return self._lock

    def get(self, name: str) -> PairRecord | None:
        data = self._records.get(name)
        return None if data is None else PairRecord.from_json(json.loads(data),
                                                              origin=f"pair {name!r}")

    def save(self, record: PairRecord) -> None:
        self._records[record.name] = json.dumps(record.to_json())

    def delete(self, name: str) -> bool:
        return self._records.pop(name, None) is not None

    def names(self) -> list[str]:
        return list(self._records)

    def verdict(self, name: str, *, now: float | None = None) -> dict[str, Any] | None:
        found = self._verdicts.get(name)
        if found is None or (now is not None and now > found["until"]):
            return None
        return found

    def save_verdict(self, name: str, state: str, message: str, *, now: float) -> None:
        self._verdicts[name] = {"name": name, "state": state, "message": message,
                                "at": now, "until": now + pairing.VERDICT_KEEP}

    def clear_verdict(self, name: str) -> bool:
        return self._verdicts.pop(name, None) is not None

    def verdict_names(self) -> list[str]:
        return list(self._verdicts)


class LinkPairs(_ResponderStore):
    """`pairing.Store` for one signed-in link, in the bridge's database.

    Rows are `(link_id, slot, sealed)`: the slot is an HMAC of the name under
    the link's data key, and the row is sealed under a key derived from it, so
    the database names nothing and a row moved elsewhere does not open. The
    data key itself exists only inside the link's token-sealed payload.

    `lock()` is the `LinkStore`'s own lock and an immediate transaction, so it
    excludes other threads here and other processes on the same file. Every
    write checks, inside that transaction, that the link still has a token: a
    request running while the link is revoked cannot bring a record back.
    """

    def __init__(self, store: Any, link_id: str, data_key: bytes) -> None:
        self._store = store
        self._link_id = link_id
        self._data_key = data_key
        self._key = HKDF(algorithm=hashes.SHA256(), length=32, salt=store._seal_key,
                         info=_PAIR_INFO).derive(data_key)

    @contextlib.contextmanager
    def lock(self) -> Iterator[None]:
        try:
            with self._store.transaction():
                yield
        except sqlite3.Error as exc:
            raise OSError(f"the bridge's sign-in database: {exc}") from exc

    # -- rows --

    def _slot(self, kind: str, name: str) -> bytes:
        return hmac.new(self._data_key, f"{kind}\0{name}".encode(), hashlib.sha256).digest()

    def _aad(self, slot: bytes) -> bytes:
        return self._link_id.encode() + b"\0" + slot

    def _open(self, slot: bytes, sealed: bytes) -> dict[str, Any]:
        try:
            return json.loads(AESGCM(self._key).decrypt(sealed[:12], sealed[12:],
                                                        self._aad(slot)))
        except (InvalidTag, ValueError) as exc:
            raise PairingError("a pair record for this sign-in does not open",
                               state="store") from exc

    def _query(self, sql: str, args: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        try:
            with self._store._lock:
                return self._store._db.execute(sql, args).fetchall()
        except sqlite3.Error as exc:
            raise OSError(f"the bridge's sign-in database: {exc}") from exc

    def _read(self, kind: str, name: str) -> Any:
        slot = self._slot(kind, name)
        rows = self._query("SELECT sealed FROM pair_records WHERE link_id = ? AND slot = ?",
                           (self._link_id, slot))
        return self._open(slot, rows[0][0])["data"] if rows else None

    def _write(self, kind: str, name: str, data: Any) -> None:
        slot = self._slot(kind, name)
        nonce = os.urandom(12)
        sealed = nonce + AESGCM(self._key).encrypt(
            nonce, json.dumps({"kind": kind, "name": name, "data": data}).encode(),
            self._aad(slot))
        with self._store.transaction():
            if not self._query("SELECT 1 FROM tokens WHERE link_id = ? LIMIT 1",
                               (self._link_id,)):
                raise PairingError("this sign-in has ended", state="ended")
            self._query("INSERT OR REPLACE INTO pair_records (link_id, slot, sealed) "
                        "VALUES (?, ?, ?)", (self._link_id, slot, sealed))

    def _delete(self, kind: str, name: str) -> bool:
        slot = self._slot(kind, name)
        with self._store.transaction():
            held = bool(self._query(
                "SELECT 1 FROM pair_records WHERE link_id = ? AND slot = ?",
                (self._link_id, slot)))
            self._query("DELETE FROM pair_records WHERE link_id = ? AND slot = ?",
                        (self._link_id, slot))
        return held

    def _names(self, kind: str) -> list[str]:
        found = []
        for slot, sealed in self._query(
                "SELECT slot, sealed FROM pair_records WHERE link_id = ?", (self._link_id,)):
            try:
                row = self._open(slot, sealed)
            except PairingError:
                continue  # asked for by name, it is refused; listing skips it
            if row.get("kind") == kind:
                found.append(row["name"])
        return sorted(found)

    # -- pairing.Store --

    def get(self, name: str) -> PairRecord | None:
        data = self._read("pair", name)
        return None if data is None else PairRecord.from_json(data, origin=f"pair {name!r}")

    def save(self, record: PairRecord) -> None:
        self._write("pair", record.name, record.to_json())

    def delete(self, name: str) -> bool:
        return self._delete("pair", name)

    def names(self) -> list[str]:
        return self._names("pair")

    def verdict(self, name: str, *, now: float | None = None) -> dict[str, Any] | None:
        found = self._read("verdict", name)
        if found is None or (now is not None and now > found["until"]):
            return None
        return found

    def save_verdict(self, name: str, state: str, message: str, *, now: float) -> None:
        self._write("verdict", name, {"name": name, "state": state, "message": message,
                                      "at": now, "until": now + pairing.VERDICT_KEEP})

    def clear_verdict(self, name: str) -> bool:
        return self._delete("verdict", name)

    def verdict_names(self) -> list[str]:
        return self._names("verdict")


# -- the sign-in page -------------------------------------------------------


@dataclass
class _Pending:
    id: str
    digest: str
    request_digest: str
    request: dict[str, Any]
    keyring: Any
    name: str
    expires: float
    store: MemoryPairs = field(default_factory=MemoryPairs)
    lock: Any = field(default_factory=threading.Lock)
    failed: str = ""
    code: str = ""
    reply: Any = None
    notes: list[str] = field(default_factory=list)
    refusal: Any = None


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _forget(name: str) -> str:
    return (f"<p>On your own machine, run <code>switchboard pair forget "
            f"{html.escape(name)}</code>, then make a new code if you still want to "
            "pair.</p>")


class PairingSignIns:
    """The pairing steps of the sign-in page. Everything is in memory.

    A sign-in is filed under a digest of its code *before* the code is
    accepted, so a double-click or a resent form lands on the same pending
    sign-in rather than answering the code a second time, which would void it.
    """

    def __init__(self, server: Any) -> None:
        self.server = server
        self._lock = threading.Lock()
        self._pending: dict[str, _Pending] = {}
        self._by_code: dict[str, str] = {}

    def _purge(self, now: float) -> None:
        """Caller holds `_lock`."""
        for entry in [e for e in self._pending.values() if e.expires < now]:
            self._drop_locked(entry)

    def _drop_locked(self, entry: _Pending) -> None:
        self._pending.pop(entry.id, None)
        if self._by_code.get(entry.digest) == entry.id:
            del self._by_code[entry.digest]

    def _fail(self, entry: _Pending, message: str) -> None:
        entry.failed = message
        with self._lock:
            self._drop_locked(entry)

    # -- step one: the code --

    def begin(self, request: dict[str, Any], form: dict[str, str]) -> Any:
        """The sign-in form posted with a pairing code in it."""
        server = self.server
        text = form.get("pairing_code", "").strip()
        digest, request_digest = _digest(text), _digest(form.get("request", ""))
        with self._lock:
            self._purge(server._clock())
            held = self._pending.get(self._by_code.get(digest, ""))
        if held is not None:
            return self._again(held, request_digest)

        def refuse(why: str) -> Any:
            return server._form_page(
                {k: v for k, v in request.items() if k != "t"}, why, 400)

        # Everything that can be refused is refused before `accept`, which
        # spends the code.
        from .bridge_links import Keyring, hub_key

        try:
            keyring = (Keyring.from_text(form.get("invites", ""), server.hubs, server.prove,
                                         allow_empty=True, reserve_pairs=True))
            code = pairing.PairingCode.decode(text)
        except (InviteError, PairingError) as exc:
            return refuse(str(exc))
        now = server._clock()
        if now > code.expires_at + pairing.LOCAL_SLACK:
            return refuse("That pairing code has expired. Make a new one with "
                          "`switchboard pair start`.")
        # Before any connection: whoever made the code chose this URL.
        if server.hubs is None or hub_key(code.url) not in server.hubs:
            return refuse(f"That pairing code is for {code.url}, which is not a hub this "
                          "bridge serves. Nothing was sent.")

        entry = _Pending(
            id=secrets.token_urlsafe(24), digest=digest, request_digest=request_digest,
            request=request, keyring=keyring, name=code.pair_name,
            expires=now + PENDING_SECONDS)
        entry.lock.acquire()
        try:
            with self._lock:
                held = self._pending.get(self._by_code.get(digest, ""))
                if held is None:
                    if len(self._pending) >= MAX_PENDING:
                        return refuse("This bridge has too many pairings waiting. Try "
                                      "again in a while; your code has not been used.")
                    self._pending[entry.id] = entry
                    self._by_code[digest] = entry.id
            if held is None:
                return self._accept(entry, text, code, refuse)
        finally:
            entry.lock.release()
        return self._again(held, request_digest)

    def _again(self, entry: _Pending, request_digest: str) -> Any:
        if not hmac.compare_digest(entry.request_digest, request_digest):
            return self._stopped(entry.name, "That code is already in use",
                                 "Another sign-in page is pairing with this code.")
        with entry.lock:
            # The first click was refused: the second is told the same, on the form.
            return entry.refusal if entry.refusal is not None else self._render(entry)

    def _accept(self, entry: _Pending, text: str, code: pairing.PairingCode,
                refuse: Any) -> Any:
        server = self.server
        base = base_config(code.url, self._token(entry.keyring, code.url))
        try:
            accepted = pairing.accept(
                text, base, store=entry.store, connect=server.connect, quiet=True,
                note=f"hosted bridge run by {server.operator}"[:200], now=server._clock())
            entry.notes = list(accepted.warnings)
        except PairingError as exc:
            if exc.state == "unsent" and entry.store.get(entry.name) is not None:
                entry.notes = [str(exc)]  # *check* sends the saved answer again
            else:
                entry.refusal = refuse(str(exc))
                self._fail(entry, str(exc))
                return entry.refusal
        except (*pairing.hub_errors(), CryptoError, OSError) as exc:
            why = (f"The hub could not be reached ({exc.__class__.__name__}). Your code "
                   "has not been used; try again.")
            entry.refusal = refuse(why)
            self._fail(entry, why)
            return entry.refusal
        except Exception:
            self._fail(entry, "Something went wrong while pairing.")
            raise
        return self._render(entry)

    @staticmethod
    def _token(keyring: Any, url: str) -> str | None:
        from .bridge_links import hub_key

        return keyring.tokens.get(hub_key(url))

    # -- later steps --

    def step(self, form: dict[str, str]) -> Any:
        server = self.server
        data = server._unsign(form.get("pending", ""))
        if data is None or data.get("t") != "pair":
            return server._page(400, "Sign-in expired",
                                "<p>This sign-in page is not valid. Start again from the "
                                "app.</p>")
        now = server._clock()
        with self._lock:
            self._purge(now)
            entry = self._pending.get(data["id"])
        action = form.get("action")
        if entry is None:
            if action in ("cancel", "mismatch"):
                # A finished sign-in is dropped too, so this cannot say which.
                return self._stopped(
                    data["name"], "This page can no longer stop the pairing",
                    "It expired, finished or was cancelled, or the bridge restarted, so "
                    "nothing was stopped just now. If you had already pressed continue, "
                    "the app may be linked: ask it to unlink your keys.")
            return self._stopped(data["name"], "This pairing sign-in has ended",
                                 "It expired, was cancelled, or the bridge restarted.")
        with entry.lock:
            if entry.failed:
                return self._stopped(entry.name, "Pairing failed", entry.failed)
            if action in ("cancel", "mismatch"):
                with server._lock:
                    unexchanged = server._codes.pop(entry.code, None) is not None
                if entry.reply is not None and not unexchanged:
                    return server._page(
                        400, "Already linked",
                        "<p>The app has already finished signing in. Ask it to unlink your "
                        f"keys to end the pair.</p>{_forget(entry.name)}")
                self._fail(entry, "You stopped this pairing.")
                return self._stopped(
                    entry.name, "Stopped",
                    "Nothing was linked." if action == "cancel" else
                    "The strings did not match, so nothing was linked. Somebody else may "
                    "have had your code.")
            if entry.reply is not None:
                return entry.reply
            record = entry.store.get(entry.name)
            if record is None:
                return self._render(entry)
            if action == "continue" and record.confirmed:
                record.quiet = False
                entry.store.save(record)
                entry.code, entry.reply = server._issue_code(
                    entry.request, entry.keyring, [record.to_json()])
                entry.expires = server._code_deadline()
                return entry.reply
            if action == "check" and not record.confirmed:
                base = base_config(record.url, self._token(entry.keyring, record.url))
                try:
                    resolution = pairing.resolve(
                        entry.name, base, store=entry.store, connect=server.connect,
                        now=now)
                    entry.notes = list(resolution.warnings)
                except PairingError as exc:
                    self._fail(entry, str(exc))
                    return self._stopped(entry.name, "Pairing failed", str(exc))
                except (*pairing.hub_errors(), CryptoError, OSError) as exc:
                    entry.notes = [f"the hub could not be reached ({exc.__class__.__name__})"]
            return self._render(entry)

    # -- pages --

    def _stopped(self, name: str, title: str, why: str) -> Any:
        return self.server._page(400, title, f"<p>{html.escape(why)}</p>{_forget(name)}")

    def _render(self, entry: _Pending) -> Any:
        if entry.failed:
            return self._stopped(entry.name, "Pairing failed", entry.failed)
        if entry.reply is not None:
            return entry.reply
        record = entry.store.get(entry.name)
        if record is None:
            return self._stopped(entry.name, "Pairing failed", "The pairing was voided.")
        name = html.escape(entry.name)
        signed = html.escape(self.server._sign(
            {"t": "pair", "id": entry.id, "name": entry.name, "exp": entry.expires}))
        if record.confirmed:
            title, lead = "Compare the two strings", f"""
<p>This page shows <strong>{html.escape(record.sas or "")}</strong>.</p>
<p><code>switchboard pair status</code> on your own machine must show the same string
against <strong>{name}</strong>. If it shows no such pair, or another string, do not
continue. (A warning there that the other side's record is not in the pair room is
expected until you have continued.)</p>
<p>Continue only if you started this sign-in from your own app just now.</p>"""
            buttons = ('<button type="submit" name="action" value="continue">They match, '
                       'continue</button><button type="submit" name="action" '
                       'value="mismatch" class="quiet">They don\'t match</button>')
        else:
            title, lead = "Waiting for your machine", f"""
<p>On your own machine, run <code>switchboard pair wait {name}</code>. When it says the
pair is made, press <strong>Check</strong>.</p>"""
            buttons = ('<button type="submit" name="action" value="check">Check</button>'
                       '<button type="submit" name="action" value="cancel" class="quiet">'
                       'Cancel</button>')
        notes = "".join(f'<p class="error">{html.escape(n)}</p>' for n in entry.notes
                        if not record.confirmed)
        body = f"""{lead}{notes}
<form method="post" action="/oauth/authorize">
<input type="hidden" name="pending" value="{signed}">
{buttons}
</form>"""
        return self.server._page(200, title, body,
                                 form_action=self.server._form_action(entry.request))
