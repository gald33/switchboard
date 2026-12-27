"""Command-line interface for Switchboard.

Two audiences: humans looking at what their agents are doing, and shell hooks
wiring agents into a hub. Commands that agents call in hooks all accept
``--quiet`` and use exit codes, so they compose in scripts:

    switchboard claim db/migrations || exit 0   # someone else has it
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import queue
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence
from urllib.parse import urlsplit

import httpx

from . import (
    __version__,
    claude_session,
    desktop,
    drill,
    handoff,
    holds,
    invite,
    knownrooms,
    pairing,
    parking,
    rendezvous,
    rooms,
    sharing,
    signing,
)
from .client import (
    WHISPER_TYPE,
    Client,
    Identity,
    LeaseHeld,
    ReadOnlyRoom,
    SwitchboardError,
    UnknownPeerExchangeKey,
    detect_identity,
    relay_notice,
    relay_of,
    rootless_warning,
)
from .config import (
    LOCAL_SETTINGS_FILE,
    MANAGED_HUB_TOKEN,
    MANAGED_HUB_URL,
    PUBLISHED_PAGE_URL,
    ClientConfig,
    git_remote_workspace,
    is_loopback,
    is_private_page,
    isolation_warning,
    local_setting,
    machine_suffix,
    main_checkout,
    mcp_env,
    rooms_warning,
)
from .crypto import CryptoError, generate_key
from .guidance import SKILL_NAME, WAKE_SCRIPT_NAME, skill_history, skill_text, wake_script_body
from .spec import (
    OUTCOMES,
    PROVENANCES,
    SPEC_FILE,
    Refresh,
    Spec,
    SpecError,
    cadence,
    roles_for,
)
from .spec import Field as SpecField
from .timing import (
    EFFORT_LEVELS,
    MIN_SAMPLES,
    Forecast,
    TimingModel,
    declare_safely,
    note_look_safely,
    note_speak_safely,
    sender_forecast,
    unwrap_forecast,
    wrap_forecast,
)
from .writekey import RoomWriteKey, WriteKeyError, generate_write_key

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONFLICT = 2


# --- output helpers ---------------------------------------------------------


def _use_color(stream: Any) -> bool:
    return stream.isatty() and not os.environ.get("NO_COLOR")


def _can_prompt(*, no_input: bool, quiet: bool, as_json: bool) -> bool:
    """Whether it is safe to stop and ask the operator a question.

    A prompt is only ever an improvement for a human at a keyboard. Every
    other caller — an agent's shell, CI, `init | tee`, a docs copy-paste —
    would hang on it, so the default has to be silence and the detection has
    to be something those callers can't accidentally look like. Both a TTY on
    stdin (there is someone to answer) and on stderr (they can see the
    question) are required; `--json` and `-q` opt out by construction, since
    a caller parsing output is not one that can answer.

    stdout is deliberately *not* checked: `init > log` from a terminal is
    still a human session, and the prompts go to stderr precisely so that
    redirect keeps working.
    """
    if no_input or quiet or as_json:
        return False
    # Some CI runners allocate a pseudo-TTY, which would defeat the check
    # above and hang the job on a question nobody can answer.
    if os.environ.get("CI"):
        return False
    return sys.stdin.isatty() and sys.stderr.isatty()


def _copy_to_clipboard(text: str) -> str | None:
    """Put `text` on the system clipboard, returning the tool used or None.

    Best effort by design: there is no clipboard at all over SSH or in a
    container, and failing to find one is not an error worth reporting as one
    — the value has already been printed, so nothing is lost.
    """
    candidates = [
        (["pbcopy"], "pbcopy"),                                  # macOS
        (["wl-copy"], "wl-copy"),                                # Wayland
        (["xclip", "-selection", "clipboard"], "xclip"),         # X11
        (["xsel", "--clipboard", "--input"], "xsel"),
        (["clip.exe"], "clip.exe"),                              # WSL
    ]
    for argv, name in candidates:
        if shutil.which(argv[0]) is None:
            continue
        try:
            proc = subprocess.run(argv, input=text.encode(), timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0:
            return name
    return None


def _ask(question: str, *, default: bool) -> bool:
    """Ask a yes/no question on stderr. EOF or an empty line takes `default`."""
    suffix = "[Y/n]" if default else "[y/N]"
    while True:
        print(f"{question} {suffix} ", end="", file=sys.stderr, flush=True)
        try:
            answer = input().strip().lower()
        except EOFError:
            print(file=sys.stderr)
            return default
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("  answer y or n.", file=sys.stderr)


def _ask_choice(question: str, options: Sequence[tuple[str, str]], *, default: int) -> int:
    """Ask the operator to pick one of `options` (label, detail), returning its index."""
    print(question, file=sys.stderr)
    for i, (label, detail) in enumerate(options, start=1):
        marker = "*" if i - 1 == default else " "
        print(f"  {marker} {i}) {label} — {detail}", file=sys.stderr)
    while True:
        print(f"pick 1-{len(options)} [{default + 1}] ", end="", file=sys.stderr, flush=True)
        try:
            answer = input().strip()
        except EOFError:
            print(file=sys.stderr)
            return default
        if not answer:
            return default
        if answer.isdigit() and 1 <= int(answer) <= len(options):
            return int(answer) - 1
        print(f"  answer with a number from 1 to {len(options)}.", file=sys.stderr)


class Fmt:
    def __init__(self, color: bool) -> None:
        self.color = color

    def _wrap(self, text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color else text

    def dim(self, t: str) -> str:
        return self._wrap(t, "2")

    def bold(self, t: str) -> str:
        return self._wrap(t, "1")

    def green(self, t: str) -> str:
        return self._wrap(t, "32")

    def yellow(self, t: str) -> str:
        return self._wrap(t, "33")

    def red(self, t: str) -> str:
        return self._wrap(t, "31")

    def cyan(self, t: str) -> str:
        return self._wrap(t, "36")


def _ago(iso_ts: str | None) -> str:
    """Render an ISO timestamp as a compact relative age."""
    if not iso_ts:
        return "-"
    from datetime import datetime, timezone

    try:
        then = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
    except ValueError:
        return iso_ts
    delta = (datetime.now(timezone.utc) - then).total_seconds()
    if delta < 0:
        delta = 0
    if delta < 60:
        return f"{int(delta)}s ago"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    return f"{int(delta // 86400)}d ago"


def _dur(seconds: float | None) -> str:
    if seconds is None:
        return "-"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m{seconds % 60:02d}s"
    return f"{seconds // 3600}h{(seconds % 3600) // 60:02d}m"


def _body_text(body: Any) -> str:
    body, _ = unwrap_forecast(body)
    if isinstance(body, str):
        return body
    return json.dumps(body, ensure_ascii=False)


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


# --- command implementations ------------------------------------------------


def _add_timing_args(p: argparse.ArgumentParser) -> None:
    """The two semantic judgments a model supplies for adaptive timing.

    Deliberately not time estimates: the model says what kind of work it is
    about to do and roughly how big, and the local model converts that into
    seconds from this agent's own history (docs/adaptive-timing.md).
    """
    p.add_argument("--execution-class", metavar="LABEL",
                   help="short label for the work ahead, e.g. coding, research. "
                        "Free-form — the taxonomy emerges from use")
    p.add_argument("--effort", choices=EFFORT_LEVELS,
                   help="rough size of the work ahead")


def _apply_repo_url(config: ClientConfig, directory: Path) -> None:
    """Layer the committed `.mcp.json` hub URL onto `config`, in place.

    Only below the environment: an explicitly exported value is a deliberate
    override of whatever the checkout says.

    Its own function because `serve` has to answer the same question a client
    does — "where would a client started here dial?" — and a second copy of
    this precedence is a second answer that can disagree with the first.
    """
    if os.environ.get("SWITCHBOARD_URL"):
        return
    # Kept in step with the value, not inferred afterwards: by the time
    # anything reads this, `config.url` is a plain string and every tier that
    # could have set it looks identical. See `ClientConfig.url_source`.
    from_mcp = _mcp_url(directory)
    if from_mcp:
        config.url, config.url_source = from_mcp, "mcp.json"


#: Where a token came from, said the way somebody would fix it.
_TOKEN_SOURCES = {
    "flag": "the --token flag",
    "env": "SWITCHBOARD_TOKEN in this shell",
    "settings.local.json": ".claude/settings.local.json in this checkout",
    "mcp.json": ".mcp.json in this checkout",
    "invite": "the invite you passed",
    "pair": "the pairing code, which carried it (`pair start --with-token`)",
    "shared": "the shared room's offer, which carried it (`share new --with-token`)",
}


def _for_report(args: argparse.Namespace) -> ClientConfig | None:
    """The configuration a failed command was using, for the message about it.

    Resolved from the same arguments rather than remembered from the run. A
    module global would be one process-wide value shared by everything in it —
    which is exactly how the first version of this leaked a stale config
    between two tests, and would have leaked one between two `main()` calls in
    anything embedding this CLI.
    """
    try:
        return _make_config(args)
    except Exception:
        return None


def _tried(config: ClientConfig | None) -> str:
    """One line naming the hub and where its credential came from.

    Both halves are the answer to a real question that the error alone cannot
    settle. `invalid or missing bearer token` reads identically whether nothing
    was sent, a stale export was, or a repo default was — and a token is an
    opaque string, so the value on screen would not distinguish them either.
    A connection failure has the same shape: what fixes it is knowing which URL
    was dialled, especially when it is a loopback default nobody chose.
    """
    if config is None:
        return ""
    origin = _TOKEN_SOURCES.get(config.token_source)
    credential = f"a token from {origin}" if origin else "no token at all"
    where = {
        "flag": "the --url flag", "env": "SWITCHBOARD_URL",
        "mcp.json": ".mcp.json", "rooms": "this repo's rooms file",
        "invite": "the invite", "default": "the built-in default",
        "pair": "the pair's record (`switchboard pair status`)",
        "shared": "the shared room's record (`switchboard share status`)",
    }.get(config.url_source, config.url_source)
    return f"  tried {config.url} (from {where}) with {credential}."


def _make_config(args: argparse.Namespace) -> ClientConfig:
    """Resolve where this command talks to, and as whom.

    Flags beat the environment, and the environment beats what the repo
    declares — `.mcp.json` for the hub and workspace `init` wired up, and
    `.claude/settings.local.json` for a token belonging to this machine
    rather than the checkout.

    That last tier used to exist only inside `whoami`, so `init` would wire
    a repo up and every *other* command still dialled the default localhost
    and died on connection refused. `whoami` reported a configuration
    nothing else used, which is the worst version of this: the one command
    you would check to find out looked healthy.

    The repo tiers now live in `ClientConfig.from_repo`, because the CLI is
    no longer the only thing standing in a checkout asking this question —
    `switchboard_viewer/viewer.py` asks it too, and a second implementation of a
    precedence order is a second answer that can disagree with the first.

    The workspace key is deliberately NOT resolved from the repo here, which
    is `from_repo`'s `include_secrets=False`. Claude Code injects
    `settings.local.json` into the agents it spawns, but a plain shell has
    nothing exported and would send in the clear — so reading it would make
    `whoami` claim a channel is sealed when this invocation would not seal
    it. A reader is a different case and says so explicitly. See `cmd_whoami`
    and `ClientConfig.from_repo`.
    """
    config = ClientConfig.from_repo(Path(".").resolve())

    if args.url:
        config.url, config.url_source = args.url.rstrip("/"), "flag"
    if args.token:
        config.token, config.token_source = args.token, "flag"
    if args.workspace:
        config.workspace, config.workspace_source = args.workspace, "flag"
    if getattr(args, "key", None):
        config.key = args.key
    if getattr(args, "write_key", None):
        config.write_key = args.write_key
    config = _apply_invite(config, args)
    config = _apply_known_room(config, args)
    return _apply_lobby(config, args)


def _apply_lobby(config: ClientConfig, args: argparse.Namespace) -> ClientConfig:
    """Fold `--lobby` in: the room every holder of this key already shares.

    Below `--invite`, which is a room somebody chose to hand over, and above
    everything else — like `--invite`, naming a room is the point of the flag,
    so a workspace from the environment must not quietly win.

    The key has to be resolvable *here*, and unlike everywhere else in this
    file that includes the repo's own `settings.local.json`: the lobby is
    derived from the key, so without one there is no room to compute rather
    than a room we would join in the clear. Saying that out loud is the whole
    value — the alternative is joining some other room and finding it empty.
    """
    if not getattr(args, "lobby", False):
        return config
    if getattr(args, "invite", None):
        raise SystemExit(
            "--lobby and --invite name different rooms; pass one. An invite is "
            "a room somebody handed you, a lobby is the one your key already has."
        )
    key = config.key or _saved_key(Path(".").resolve())
    if not key:
        raise SystemExit(
            "--lobby needs a workspace key, because the lobby is derived from "
            "it — there is no lobby to compute without one.\n"
            "  Export SWITCHBOARD_KEY, pass --key, or run `switchboard init "
            "--new-key` to mint one."
        )
    config.key = key
    config.workspace, config.workspace_source = rooms.lobby(key).workspace, "lobby"
    return config


def _room_label(room: invite.Invite) -> str:
    """A label for a room that arrived as an invite: the note's first clause,
    which is what the sender called it, else the identifier."""
    if room.note:
        return room.note.split(":", 1)[0].split(" — ", 1)[0].strip()[:32] or room.workspace
    return room.workspace


def _remember_invited(room: invite.Invite, blob: str, *, learned: str,
                      label: str | None = None) -> None:
    """Record a room that arrived as an invite — as the invite.

    The string was already in this session's context and terminal, so keeping
    it exposes nothing that was not exposed (`knownrooms.py`). A key the
    invite *names* but does not carry is kept as the variable's name, never
    looked up and copied.
    """
    try:
        if room.key:
            key_ref = knownrooms.invite_reference(blob)
        elif room.key_id:
            key_ref = knownrooms.env_reference(rooms.env_var_for(room.key_id))
        else:
            key_ref = dict(knownrooms.NONE)
        token_ref = (knownrooms.invite_reference(blob) if room.token
                     else knownrooms.env_reference("SWITCHBOARD_TOKEN"))
        knownrooms.Book().remember(knownrooms.KnownRoom(
            label=label or _room_label(room), url=room.url.rstrip("/"),
            workspace=room.workspace, key=key_ref, token=token_ref,
            learned=learned, note=room.note,
        ))
    except Exception:  # noqa: BLE001 - the book fails soft, always
        pass


def _note_peers(hub: Client, agents: list[dict[str, Any]]) -> None:
    """Remember who was on this room's roster, if the room is in the book."""
    try:
        knownrooms.Book().note_peers(
            hub.config.url, hub.config.workspace,
            [a for a in agents if a.get("agent_id") != hub.agent_id],
        )
    except Exception:  # noqa: BLE001
        pass


def _pairing_now() -> float | None:
    """The clock pairing reads its deadlines on: None, meaning this machine's.

    A seam, and only for tests. A pairing compares this machine's clock with
    the hub's timestamps, and the in-process test hub runs years behind the
    wall clock on purpose — so a CLI test that could not hand pairing the
    hub's now would see every code as long expired. Nothing in production
    replaces it.
    """
    return None


def _pair_store() -> pairing.Store:
    """This machine's pairs, read from `SWITCHBOARD_PAIRS` when asked for.

    Built per call rather than once, like the known-rooms book: the variable
    is read at construction, and a process — or a test playing two machines —
    that changes it between commands must get the store it now names.
    """
    return pairing.PairStore()


def _share_store() -> sharing.Store:
    """This machine's shared rooms, beside its pairs; built per call, as `_pair_store` is."""
    return sharing.ShareStore()


def _shares_kept(store: sharing.Store) -> bool:
    """Whether this machine keeps a share store at all, asked without opening it.

    A listener asks on every machine, and most never shared anything. The
    store's own reads take its lock, which creates the pair directory and a
    lock file in it — for a machine with no rooms and no offers to park for.
    A store this code cannot look inside (an embedder's) is assumed to exist.
    """
    if not store.enabled:
        return False
    path = getattr(store, "path", None)
    return path is None or (Path(path) / sharing.STORE_FILE).exists()


def _pair_agent(args: argparse.Namespace) -> str:
    return detect_identity(agent_id=getattr(args, "agent_id", None)).agent_id


def _is_handle(label: str | None) -> bool:
    """Whether `label` is a `pair:` or `shared:` handle — never a book label."""
    return (pairing.parse_handle(label) is not None
            or sharing.parse_handle(label) is not None)


def _pair_base(args: argparse.Namespace) -> ClientConfig:
    """This invocation's room with any `pair:` or `shared:` handle left out.

    What a pair's own rooms are built on, and a shared room is minted on: the
    hub token this environment holds and the local stores. Never another
    pair's work room or a shared room — either one's token may be one a code
    or an offer carried for that room alone, and its key must not seed a lobby.
    """
    if not _is_handle(getattr(args, "room", None)):
        return _make_config(args)
    return _make_config(argparse.Namespace(**{**vars(args), "room": None}))


def _cached_pair(args: argparse.Namespace) -> pairing.Resolution | None:
    """The resolution `--room pair:<name>` produced in this invocation, if any."""
    cached = getattr(args, "_pair_resolved", None)
    return cached[1] if cached else None


def _resolve_pair(args: argparse.Namespace, name: str,
                  base: ClientConfig) -> pairing.Resolution:
    """Where `--room pair:<name>` points right now, asked once per invocation.

    Once, and kept on the arguments rather than in a module global, for two
    reasons. `_make_config` runs several times in one command — `whoami`
    calls it three times, and the error path once more — and each resolution
    is a read of the pair room, sometimes a write; repeating it would also
    repeat every warning. And a global would carry one command's pair into
    the next `main()` in the same process, which is how `_for_report` once
    leaked a config between two tests.

    The warnings are printed here, on stderr, whatever the command: they say
    the pair is unconfirmed, that the other side healed it, that a secret in
    the environment is behind — and a command that worked in a room it should
    not trust, without saying so, is the failure pairing exists to prevent.
    """
    cached = getattr(args, "_pair_resolved", None)
    if cached is not None and cached[0] == name:
        return cached[1]
    try:
        resolution = pairing.resolve(name, base, store=_pair_store(), connect=Client,
                                     agent_id=_pair_agent(args), now=_pairing_now())
    except OSError as exc:
        # The store, not the hub. The hub's failures reach here as httpx or
        # SwitchboardError, and `resolve` turns its pair-room read into a
        # warning; an OSError out of it is the pair store failing — and every
        # resolution writes the store, `inbox` included. Left to `main()` it
        # read "cannot reach hub: [Errno 28]", sending somebody to debug a
        # connection for a disk that is full, with nothing for a `--json`
        # caller to branch on. As a refusal it says where to look, and
        # carries `state: store`.
        raise pairing.store_failure(exc) from exc
    for line in resolution.warnings:
        print(f"pair: {line}", file=sys.stderr)
    args._pair_resolved = (name, resolution)
    return resolution


def _cached_shared(args: argparse.Namespace) -> sharing.SharedRoom | None:
    """The room `--room shared:<name>` resolved to in this invocation, if any."""
    cached = getattr(args, "_shared_resolved", None)
    return cached[1] if cached else None


def _resolve_shared(args: argparse.Namespace, name: str,
                    base: ClientConfig) -> sharing.SharedRoom:
    """Where `--room shared:<name>` points, read from the share store once per invocation.

    From the store, never the book: a terminal here can leave the room, or
    accept another under the name, between two commands, and a recorded copy
    would keep pointing at the old one. Once per invocation and kept on the
    arguments, for `_resolve_pair`'s reasons — `_make_config` runs several
    times in one command, and the refresh below is hub traffic.

    The refresh is what keeps a machine that only ever *works* in a shared
    room — no `share` command, no listener on its pairs — from letting its
    records lapse: when they were last refreshed over a day ago, the pairs on
    the room's list are read and written again (`sharing.touch`). Best effort:
    a pair room that cannot be reached is the touch's own note, and the
    command still runs in the room.
    """
    cached = getattr(args, "_shared_resolved", None)
    if cached is not None and cached[0] == name:
        return cached[1]
    store = _share_store()
    room = sharing.resolve_room(name, base, store=store, now=_pairing_now())
    if room.refresh_due:
        try:
            touched = sharing.touch(base, rooms=[name], store=store, pair_store=_pair_store(),
                                    connect=Client, now=_pairing_now())
        except (pairing.PairingError, OSError) as exc:
            print(f"shared: could not refresh {room.room}'s records with its pairs ({exc})",
                  file=sys.stderr)
        else:
            for note in touched.summary()["notes"]:
                print(f"shared: {note['text']}", file=sys.stderr)
    args._shared_resolved = (name, room)
    return room


def _refuse_reserved_label(label: str | None, flag: str) -> None:
    """Refuse a known-room label that would read as a pair or shared-room handle.

    `--room pair:<name>` resolves through the pair store and `--room
    shared:<name>` through the share store, never through the book, so a book
    room labelled `pair:x` or `shared:x` could never be reached by its label —
    and a pair or a shared room called x would quietly answer to it instead.
    """
    if label and _is_handle(label.strip()):
        raise SystemExit(
            f"{flag} {label!r}: labels starting with `pair:` or `shared:` are reserved "
            "for paired machines' rooms and shared rooms (`switchboard pair status` and "
            "`switchboard share status` list them), so a known room cannot be called "
            "that. Choose a label without the prefix."
        )


def _apply_known_room(config: ClientConfig, args: argparse.Namespace) -> ClientConfig:
    """Fold `--room <label>` in: a room from the book, by the name this
    machine gave it, resolved the way it was learned — or, for `pair:<name>`,
    a paired machine's current work room, resolved through the pair room, and
    for `shared:<name>` a shared room, resolved from the share store."""
    label = getattr(args, "room", None)
    if not label:
        return config
    if getattr(args, "invite", None) or getattr(args, "lobby", False):
        raise SystemExit("--room names a known room; it cannot be combined with "
                         "--invite or --lobby, which name others.")
    pair_name = pairing.parse_handle(label)
    if pair_name is not None:
        # Never the book. A heal moves a pair to a new work room, and the book
        # keys a room on its workspace — so a recorded work room is one the
        # pair may already have left, its key exposed. Resolved fresh each
        # invocation instead, and a copy, so nothing that edits the config it
        # is handed can reach the cached resolution.
        return replace(_resolve_pair(args, pair_name, config).config)
    shared_name = sharing.parse_handle(label)
    if shared_name is not None:
        # Never the book either: a shared room's key arrived sealed in a pair
        # room and was never in a conversation, so there is no way it was
        # acquired for an entry to point back at (knownrooms.py). Its token
        # follows pairing's rule (`sharing._room_config`), not the book's
        # `token or config.token`: the URL is one another machine chose.
        return replace(_resolve_shared(args, shared_name, config).config)
    book = knownrooms.Book()
    room = book.by_label(label)
    if room is None:
        known = ", ".join(sorted(r.label for r in book.rooms())) or "none"
        raise SystemExit(f"no known room called {label!r}; this machine knows: {known}"
                         " (`switchboard rooms --known`)")
    resolved = room.config()
    if resolved is None:
        raise SystemExit(
            f"known room {label!r} is encrypted and its key cannot be found the way "
            f"it was learned ({room.key.get('from')}); it is not stored, on purpose."
        )
    book.remember(room)
    return replace(
        config, url=resolved.url, url_source="known-room", workspace=resolved.workspace,
        workspace_source="known-room",
        token=resolved.token or config.token, key=resolved.key,
        write_key=resolved.write_key,
    )


def _apply_invite(config: ClientConfig, args: argparse.Namespace) -> ClientConfig:
    """Fold `--invite` in, above every other tier.

    An invite outranks the environment on purpose, and it is the one tier
    where that is a safety property rather than a convenience. An agent with a
    `SWITCHBOARD_KEY` exported — which is most of them, because `init` exports
    one — that is handed a room and reads its own key anyway does not fail:
    it joins the workspace it was pointed at, on a key nobody there holds, and
    sits in a room that looks quiet. Anything less than "the invite wins" makes
    `--invite` a suggestion, and a suggestion cannot be relied on to move an
    agent into somebody else's room.

    A flag that contradicts the invite is refused rather than merged. The four
    values are a room; overriding one of them describes a room nobody is in,
    and the whole reason invites exist is that arriving in one fails silently.
    Agreeing with the invite is fine — a script that passes both is not
    confused about which room it means.
    """
    blob = getattr(args, "invite", None)
    if blob is None:
        return config
    if not blob.strip():
        # Passing the flag and passing nothing are different intentions, and
        # the difference is the whole failure: `--invite "$BLOB"` with BLOB
        # unset used to run against whatever room the invocation would have
        # resolved to anyway, exit 0, and say nothing. "The invite did not
        # load" and "there was no invite" must not look identical — that is
        # the quiet wrong room this module exists to remove, reached through
        # the flag that removes it.
        raise invite.InviteError(
            "--invite was given an empty string. If a variable should have "
            "filled it, it is unset; check the wrapper rather than the room. "
            "Drop the flag to use this environment's own room on purpose."
        )
    room = invite.Invite.decode(blob)
    clashes = [
        flag
        for flag, given, carried in (
            ("--url", (args.url or "").rstrip("/"), room.url.rstrip("/")),
            ("--token", args.token, room.token),
            ("--workspace", args.workspace, room.workspace),
            ("--key", getattr(args, "key", None), room.key),
        )
        if given and given != carried
    ]
    if clashes:
        raise invite.InviteError(
            f"{', '.join(clashes)} disagrees with --invite. An invite is a whole "
            "room — hub, workspace, token and key travel together — so overriding "
            "one of them describes a room nobody is in. Drop the flag, or drop "
            "the invite."
        )
    _remember_invited(room, blob, learned="invite")
    return replace(
        config, url=room.url.rstrip("/"), url_source="invite",
        workspace=room.workspace, workspace_source="invite",
        # A field the invite omits means "you already hold this" — that is
        # what `invite --no-key` and `--no-token` are *for* — so it falls back
        # rather than clearing. Wiping a key the environment has would send an
        # agent into an encrypted room in the clear, which is the silent
        # failure again wearing the fix's clothes.
        token=room.token or config.token,
        # A named key it did not carry is looked up rather than guessed at, and
        # its absence is refused — see `Invite.resolve_key`.
        key=room.resolve_key(config.key),
        write_key=room.resolve_write_key(config.write_key),
    )


#: Set once the drift warning has been printed, so a command that builds two
#: clients (`whoami` does) says it once rather than twice.
_DRIFT_WARNED = False


def _make_client(args: argparse.Namespace) -> Client:
    config = _make_config(args)
    identity = detect_identity(agent_id=args.agent_id)
    # Here rather than per-command: every command that reaches the hub comes
    # through this function, and the warning is about the identity it is about
    # to speak under. Wiring it into the handful of commands that publish would
    # leave the ones that only read — `agents`, `inbox` — silently reading a
    # second identity's cursor.
    _warn_identity_drift(args, identity, config)
    _warn_unresolved_room(args, config)
    _remember_repo_room(args, config)
    _ensure_signer(identity.agent_id)
    return Client(config, agent_id=identity.agent_id)


def _ensure_signer(agent_id: str) -> None:
    """Make sure this agent has one signing identity across its commands.

    Every command is a process, and a process with nobody to attach to mints a
    keypair of its own — so a CLI-only agent announced one exchange key,
    parked `listen` under a second, and read its `inbox` with a third, which
    could not open the whisper the second was sent, and consumed it. Its
    replies came from a fourth, so its peers watched its key change on every
    command. Starting (or finding) the agent's signer here, before the
    `Client` attaches to it, is what makes them all one agent. See
    `signing.ensure_signer`; the key never leaves that signer's memory.

    Never fails the command: without a signer it signs as itself, as it
    always did.
    """
    try:
        signing.ensure_signer(agent_id)
    except Exception:  # noqa: BLE001 - see the docstring
        pass


def _remember_repo_room(args: argparse.Namespace, config: ClientConfig) -> None:
    """Put this checkout's own room in the book, by reference to the checkout.

    `init` records it, but a repo set up before the book existed would never
    be listed, so every command run inside an `init`-ed checkout, for the
    room its `.mcp.json` routes to, records it too. The key is referenced as
    the checkout when `init` wrote it there, else as the variable holding it —
    never as its value (knownrooms.py).
    """
    if any(getattr(args, flag, None) for flag in ("invite", "lobby", "room", "workspace")):
        return
    if config.workspace_source in ("pair", "shared"):
        # Said separately from `--room` above, which already covers it today:
        # a pair's work room is retired by every heal, so a book entry for one
        # is a pointer into a room whose key may be in the wrong hands; and a
        # shared room's key has no reference the book could keep instead.
        return
    try:
        where = Path(".").resolve()
        if mcp_env(where, "SWITCHBOARD_WORKSPACE") != config.workspace:
            return
        if _saved_key(where):
            key_ref = knownrooms.repo_reference(where)
        elif os.environ.get("SWITCHBOARD_KEY"):
            key_ref = knownrooms.env_reference("SWITCHBOARD_KEY")
        else:
            key_ref = dict(knownrooms.NONE)
        knownrooms.Book().remember(knownrooms.KnownRoom(
            label=where.name, url=config.url, workspace=config.workspace,
            key=key_ref, token=knownrooms.repo_reference(where), learned="init",
        ))
    except Exception:  # noqa: BLE001 - the book fails soft
        pass


#: Set once the rooms warning has been printed, so a command building two
#: clients says it once. Same shape as `_DRIFT_WARNED` next door.
_ROOMS_WARNED = False


def _warn_unresolved_room(args: argparse.Namespace, config: ClientConfig) -> None:
    """Say, on stderr, that this command is about to use a room the repo's own
    file did not choose.

    Here rather than in the commands that publish, for the same reason the
    identity warning is: a command that only reads — `agents`, `inbox` — is
    reading the wrong room just as thoroughly, and an empty answer from it is
    the most convincing version of the failure.
    """
    global _ROOMS_WARNED
    if _ROOMS_WARNED or getattr(args, "quiet", False):
        return
    note = rooms_warning(config)
    if note:
        _ROOMS_WARNED = True
        print(note, file=sys.stderr)


def _warn_isolated(
    args: argparse.Namespace,
    config: ClientConfig | None = None,
    kind: str | None = None,
) -> None:
    """Say, on stderr, that this agent is dialling a hub nobody else can reach.

    Stderr and exit 0, unlike the key-mismatch warning next door in
    `cmd_agents`, which exits non-zero so a hook notices. The difference is
    that a mismatched key is never intentional, while a CI job running a
    self-contained hub inside its own container is a real and legitimate
    setup — failing it would be the regression. `isolation_warning` already
    keeps quiet when the URL was chosen here; this only has to not shout over
    `--quiet`.
    """
    if getattr(args, "quiet", False):
        return
    if config is None:
        config = _make_config(args)
    if kind is None:
        kind = detect_identity(agent_id=getattr(args, "agent_id", None)).kind
    note = isolation_warning(config, kind)
    if note:
        print(note, file=sys.stderr)


def _warn_identity_drift(args: argparse.Namespace, identity: Identity | None = None,
                         config: ClientConfig | None = None) -> None:
    """Say, on stderr, that this command is publishing under a second identity.

    Rides alongside `_warn_isolated` because it is the same class of failure:
    every call succeeds, and the damage is that you are not who you think you
    are to everybody else. Stderr and exit 0 for the same reason — running a
    command from outside a checkout is legitimate, it just should not be
    silent when it changes who you are.

    The config rides along because the directory alone cannot answer the
    question. A command run outside a checkout with the room named — exported,
    passed as a flag, carried by an invite — derived nothing and has nothing to
    hear about, least of all an instruction to export the variable it is
    already honouring. See `rootless_warning`.
    """
    global _DRIFT_WARNED
    if getattr(args, "quiet", False) or _DRIFT_WARNED:
        return
    if identity is None:
        identity = detect_identity(agent_id=getattr(args, "agent_id", None))
    if config is None:
        config = _make_config(args)
    note = rootless_warning(identity, config)
    if note:
        _DRIFT_WARNED = True
        print(note, file=sys.stderr)


# --- adaptive timing --------------------------------------------------------
#
# The client-side half of adaptive timing (docs/adaptive-timing.md), which
# until now only the MCP bridge could reach. The model supplies two cheap
# judgments — `--execution-class` and `--effort` — and everything downstream
# (history, quantiles, self-correction) is timing.py's job.
#
# One thing works differently here than in the bridge, and it is the whole
# reason this needed more than argument plumbing. The bridge is a live
# process: it declares and later observes its own look, so a forecast window
# lives in memory-adjacent state owned by one run. A CLI run is a *sequence
# of processes* — `dm --effort high` exits, and the `inbox` that closes that
# window is a different process entirely. timing.py drops a window whose
# runtime does not match, precisely so a crashed agent's downtime is not
# learned as behaviour, so under CLI use every observation would be discarded
# and the estimator would sit on its bootstrap priors forever.
#
# So the CLI names its run explicitly instead of inheriting process identity.


def _runtime_id(agent_id: str) -> str:
    """Identify the *run* a CLI declaration belongs to.

    `SWITCHBOARD_RUNTIME_ID` lets a caller scope this deliberately — export
    it once per script and every command in that script shares one window,
    while a second concurrent script gets its own.

    Without it the fallback is stable per agent, so the common case (a loop
    of plain CLI calls) learns rather than silently discarding everything.
    The cost is that a window left open by an abandoned run is closed by
    whatever looks next, turning downtime into one long observation — which
    is why timing.py's 24h ceiling and its `dropped` counter matter here:
    such an observation is rejected and counted, not averaged in.
    """
    return os.environ.get("SWITCHBOARD_RUNTIME_ID") or f"cli:{agent_id}"


class _Timing:
    """Declare/observe helper for one CLI command.

    Every method swallows its errors. A forecast is advisory — a corrupt or
    unwritable local store should cost a hint, never the coordination call
    the user actually made. Same contract as `Bridge._declare`.
    """

    def __init__(self, args: argparse.Namespace) -> None:
        config = _make_config(args)
        self.workspace = config.workspace
        self.agent_id = detect_identity(agent_id=args.agent_id).agent_id
        self.execution_class = getattr(args, "execution_class", None)
        self.effort = getattr(args, "effort", None)
        self._model: TimingModel | None = None
        self._db_path = config.timing_db

    @property
    def model(self) -> TimingModel | None:
        if self._model is None:
            try:
                self._model = TimingModel(
                    self._db_path, runtime_id=_runtime_id(self.agent_id))
            except Exception:
                return None
        return self._model

    def note_look(self) -> None:
        note_look_safely(self.model, self.agent_id, self.workspace)

    def note_speak(self) -> None:
        note_speak_safely(self.model, self.agent_id, self.workspace)

    def declare(self) -> Forecast | None:
        return declare_safely(
            self.model, self.agent_id, self.workspace,
            self.execution_class, self.effort)

    def close(self) -> None:
        if self._model is not None:
            try:
                self._model.close()
            except Exception:
                pass


# The envelope and the sender's view of a forecast are one implementation in
# timing.py, shared with the MCP bridge — see the wire-contract section there
# for why these stopped being two. This file used to alias all three to
# private names that said what they did; timing.py now says it itself, and a
# local synonym for a shared contract is one more name to keep in step.


def _forecast_line(fmt: Fmt, forecast: dict[str, Any], subject: str) -> str:
    """One or two dim lines: when someone next expects to look, and — when
    they predicted it — when they next expect to speak.

    Kept as separate lines because they answer different questions. "When
    will they see this?" is the look; "when will they reply?" is the speak,
    and a peer trying to act at the same moment needs the second one.
    """
    line = fmt.dim(
        f"  {subject} looking again ~{_until(forecast.get('p50'))} (p50), "
        f"~{_until(forecast.get('p95'))} (p95)"
    )
    if forecast.get("speak_p50"):
        line += "\n" + fmt.dim(
            f"  {subject} speaking again ~{_until(forecast.get('speak_p50'))} (p50), "
            f"~{_until(forecast.get('speak_p95'))} (p95)"
        )
    return line


def _until(iso: Any) -> str:
    """Render a forecast checkpoint as a countdown. Past checkpoints say so
    rather than showing a negative: past p95 the predicted event has almost
    certainly already happened, and the forecast is spent."""
    if not isinstance(iso, str):
        return "?"
    try:
        from datetime import datetime, timezone
        then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        delta = (then - datetime.now(timezone.utc)).total_seconds()
    except ValueError:
        return "?"
    return _dur(delta) if delta > 0 else "already due"


def _dialable_url(host: str, port: int) -> str:
    """The URL a client on this machine should use for a hub bound here.

    `0.0.0.0` and `::` mean "every interface", which is a binding instruction
    and not an address anything dials — handing it to a client as-is is a
    connection refused with a confusing cause.
    """
    if host in ("0.0.0.0", "::", ""):  # noqa: S104 - matching, not binding
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    return f"http://{host}:{port}"


def _would_reach(url: str, host: str, port: int) -> bool:
    """Whether `url` reaches a hub bound to `host`:`port` on this machine."""
    parts = urlsplit(url)
    if (parts.port or (443 if parts.scheme == "https" else 80)) != port:
        return False
    if not parts.hostname:
        return False
    if host in ("0.0.0.0", "::", ""):  # noqa: S104 - matching, not binding
        # Bound everywhere, so anything that resolves here reaches it. Only
        # loopback is decidable without a DNS lookup, which is not worth doing
        # to phrase a hint.
        return is_loopback(url)
    return parts.hostname.lower() == host.lower() or (
        is_loopback(url) and is_loopback(f"http://{host}")
    )


def _serve_client_note(url: str, host: str, port: int) -> str | None:
    """What to tell someone starting a hub that their own clients will miss.

    A client with nothing configured dials the managed hub, so `serve` in one
    terminal and an agent in another no longer meet by default — the agent
    reaches something real, which is exactly why it never complains. This is
    the one moment we know both halves: what is being started, and what a
    client standing in this directory would dial instead.

    Silent when they already agree, which covers `SWITCHBOARD_URL` exported
    for the shell and a repo that committed a local hub with `init --local`.
    """
    if _would_reach(url, host, port):
        return None
    return (
        f"note: agents started here will dial {url}, not this hub. Point them "
        f"at it:\n    export SWITCHBOARD_URL={_dialable_url(host, port)}\n"
        "or commit it for the whole repo with `switchboard init --local`."
    )


def cmd_serve(args: argparse.Namespace) -> int:
    try:
        import uvicorn
    except ImportError:
        print(
            "the server needs extra dependencies: pip install 'agent-switchboard[server]'",
            file=sys.stderr,
        )
        return EXIT_ERROR
    from .config import ServerConfig
    from .server import create_app

    config = ServerConfig.from_env()
    if args.db:
        config.db_path = args.db
    if args.token:
        config.token = args.token
    if args.cors_origin:
        config.cors_origins = tuple(args.cors_origin)

    if not config.token:
        # The one thing worth saying loudly at startup: with no token this hub
        # admits anyone who can reach it. Rooms are still unguessable and still
        # sealed, but nothing stops a stranger addressing one they learn.
        print(
            "warning: no token set — this hub admits any caller. Fine on "
            "localhost; set --token/SWITCHBOARD_TOKEN for anything reachable "
            "from elsewhere.",
            file=sys.stderr,
        )

    # Flushed because the note below goes to stderr, which is unbuffered: to a
    # terminal both are line-buffered and interleave correctly, but redirected
    # to a log file this line would otherwise sit in a buffer until exit and
    # the note would appear to precede the hub it is about.
    print(f"switchboard {__version__} → http://{args.host}:{args.port}  db={config.db_path}",
          flush=True)
    if not getattr(args, "quiet", False):
        client = ClientConfig.from_env()
        _apply_repo_url(client, Path(".").resolve())
        note = _serve_client_note(client.url, args.host, args.port)
        if note:
            print(note, file=sys.stderr)
    uvicorn.run(
        create_app(config), host=args.host, port=args.port,
        log_level=args.log_level,
    )
    return EXIT_OK


def _keygen_invite(args: argparse.Namespace, key: str, workspace_token: str,
                   write_key: str) -> int:
    """Hand a freshly minted room over as one string.

    A side channel and an invited room stopped being two ideas once an invite
    could carry a whole room: the only difference is where the coordinates came
    from — minted here, or received from someone who minted them. So minting
    should produce the same artifact as inviting, and this is that. The hub and
    the token come from wherever this invocation was already pointed, because a
    side room is a room on *your* hub; only the workspace and the key are new.

    A probe is sealed if the hub can be reached, so the far side can verify
    rather than assume. If it cannot, the invite is still emitted — an
    unverifiable room beats no room, and saying so is cheaper than failing.
    `keygen` without this flag stays what it was: purely local, no hub, works
    before anything is registered.
    """
    workspace = rooms.workspace_for(workspace_token)
    config = replace(_make_config(args), workspace=workspace, workspace_source="keygen",
                     key=key, write_key=write_key)
    fmt = Fmt(_use_color(sys.stdout))
    probe, unproven = f"coord/join-probe/{secrets.token_urlsafe(8)}", ""
    try:
        with Client(config, agent_id=f"keygen-{secrets.token_hex(4)}") as room:
            room.board_set(probe, invite.PROBE_SENTINEL, ttl=86400)
    except (SwitchboardError, OSError, CryptoError) as exc:
        probe, unproven = "", str(exc)

    # The write key rides along: a side room's peers are there to *talk*,
    # and a minted room admits nobody's writes without it. `invite --link`
    # is the read-only handover; this one is for the peers being let in.
    blob = invite.Invite(
        url=config.url, workspace_token=workspace_token, token=config.token,
        key=key, write_key=None if args.link else write_key,
        note=args.note or "", probe=probe,
    )
    _remember_invited(blob, blob.encode(), learned="keygen",
                      label=(args.note or "").split(":", 1)[0].strip()[:32]
                      or f"minted-{workspace[-8:]}")
    handover, caveat = _handover(blob, args)
    if args.json:
        _print_json({
            "invite": blob.encode(), "describes": blob.redacted(),
            "key": key, "write_key": write_key, "workspace": workspace,
            "workspace_token": workspace_token,
            "verifiable": bool(probe),
            **({"link": handover} if args.link else {}),
            **({"unproven": unproven} if unproven else {}),
        })
        return EXIT_OK

    print(handover)
    if caveat:
        print(f"\n{caveat}", file=sys.stderr)
    if unproven:
        print(f"\n{fmt.yellow('no proof-of-room')} — could not reach the hub to "
              f"leave one ({unproven}).\nThe room is still usable; the far side "
              "will not be able to verify it.", file=sys.stderr)
    if _can_prompt(no_input=getattr(args, "no_input", False), quiet=args.quiet,
                   as_json=args.json):
        print(
            f"\n{blob.redacted()}\n\n"
            + fmt.yellow("This is a credential.")
            + " Nobody is in this room yet — it exists once\nyou hand this to the "
              "peers you want in it, and to nobody else.\n\n"
            + ("They open it in a browser." if args.link else
               "They run:  switchboard --invite <the string above> say build hi\n"
               "      or:  switchboard join <the string above>"),
            file=sys.stderr,
        )
        _offer_clipboard(handover, "the invite", args)
    return EXIT_OK


def cmd_keygen(args: argparse.Namespace) -> int:
    """Print a fresh room: its key, its write key, and the workspace they name.

    The workspace name is the one thing a hub sees in the clear — it is the
    shard and routing key, so it cannot be encrypted. But nothing requires it
    to be *meaningful*, and "acme/billing" tells an operator more than any
    other single string they hold. An opaque one is the cheapest privacy win
    available; one *derived from a write key* is that and a permission at
    once, because a room named by a public key admits no write the matching
    private key did not sign (`writekey.py`). Hand out the key alone and the
    holder can read the room and nothing else.
    """
    key = generate_key()
    write_key = generate_write_key()
    # A token, with the identifier derived from it — not an identifier invented
    # directly. The token here is the write key's public half, so the room can
    # be written into a rooms file afterwards (the file records rooms by
    # token, because `hash(token)` does not run backwards) with nothing
    # secret in the record.
    writer = RoomWriteKey.from_seed(write_key)
    workspace_token, workspace = writer.workspace_token, writer.workspace

    if getattr(args, "as_invite", False):
        return _keygen_invite(args, key, workspace_token, write_key)

    if args.json:
        _print_json({"key": key, "write_key": write_key, "workspace": workspace,
                     "workspace_token": workspace_token})
        return EXIT_OK
    # Three values that only work together, in the shape an env file wants —
    # the same block `whoami --env` prints. A bare key on stdout was the old
    # output, and it would now be a room nobody can write.
    print(_env_block(None, workspace, key, None, all_four=True, write_key=write_key))
    if sys.stdout.isatty():
        print(
            "\nShare all three with the agents that will work in this room, and\n"
            "the key alone with anyone who should only read it — the hub refuses\n"
            "every write that is not signed with the write key.\n"
            "\nThe hub never receives either secret, so it cannot read this room —\n"
            "and cannot help you recover them either. Everything expires within\n"
            "a day, so losing them costs less here than almost anywhere else.\n"
            "\nThe workspace name is NOT encrypted — it is how the hub routes.\n"
            "It is derived from the write key, so it is opaque and needs no\n"
            "separate secret to remember. Keep the readable name in your own notes.",
            file=sys.stderr,
        )
    return EXIT_OK


#: One implementation of "what did `init` leave in this repo", in config.py,
#: where `ClientConfig.from_repo` needs it too. These names stay because
#: `init` reads better with them.
_saved_setting = local_setting


def _saved_key(directory: Path) -> str | None:
    return _saved_setting(directory, "SWITCHBOARD_KEY")


def _env_block(
    url: str | None, workspace: str, key: str | None, token: str | None, *,
    all_four: bool, write_key: str | None = None,
) -> str:
    """What a second environment has to be told, ready to paste.

    The secrets only, by default. The URL and the workspace live in the
    committed `.mcp.json`, so a checkout already has them — setting them in
    the environment as well pins that machine to values it should be reading
    from the repo, and it then keeps the old ones when the repo moves. That is
    the same class of silent divergence as a mismatched key, arrived at by
    being helpful.

    `all_four` is for the environment that genuinely has no checkout to read
    from (see docs/environments.md), where nothing else supplies them.

    Omits what this machine does not know rather than emitting a blank, which
    would override a correct value already set at the far end.
    """
    pairs = [("SWITCHBOARD_KEY", key), ("SWITCHBOARD_WRITE_KEY", write_key),
             ("SWITCHBOARD_TOKEN", token)]
    if all_four:
        pairs = [("SWITCHBOARD_URL", url), ("SWITCHBOARD_WORKSPACE", workspace)] + pairs
    return "\n".join(f"{name}={value}" for name, value in pairs if value)


def _offer_clipboard(text: str, what: str, args: argparse.Namespace) -> None:
    """On a terminal, offer to copy. Defaults to yes: the only reason to run
    this is to move the value somewhere else, and it is already on screen, so
    the clipboard adds no exposure the command has not already caused."""
    if not _can_prompt(
        no_input=getattr(args, "no_input", False), quiet=args.quiet, as_json=args.json
    ):
        return
    if not _ask(f"\ncopy {what} to the clipboard?", default=True):
        return
    tool = _copy_to_clipboard(text)
    if tool:
        print(f"copied ({tool})", file=sys.stderr)
    else:
        print("no clipboard tool found — copy it from above", file=sys.stderr)


def _rooms_book(args: argparse.Namespace) -> int:
    """The other half of `rooms`: what this *machine* knows, not what the repo
    declares — every room a command here has been in, as references."""
    fmt = Fmt(_use_color(sys.stdout))
    book = knownrooms.Book()
    if not book.enabled:
        print("the book of known rooms is disabled (SWITCHBOARD_KNOWN_ROOMS is empty)")
        return EXIT_ERROR
    if args.forget:
        if book.forget(args.forget):
            print(f"forgot {args.forget}")
            return EXIT_OK
        print(f"error: no known room called {args.forget!r}", file=sys.stderr)
        return EXIT_ERROR
    if args.label:
        workspace, _, name = args.label.partition("=")
        _refuse_reserved_label(name, "--label")
        if not name or not book.relabel(workspace, name):
            print(f"error: --label takes WORKSPACE=NAME for a room in the book "
                  f"(got {args.label!r})", file=sys.stderr)
            return EXIT_ERROR
        print(f"{workspace} is now {name}")
        return EXIT_OK
    known = book.rooms()
    if args.json:
        _print_json({"path": str(book.path), "rooms": [
            {**r.as_json(), "key_available": r.config() is not None} for r in known
        ]})
        return EXIT_OK
    if not known:
        print(f"no known rooms yet ({book.path}). `init`, `join`, `keygen --as-invite` "
              "and any `--invite` command add to it.")
        return EXIT_OK
    now = time.time()
    print(fmt.bold(f"{'LABEL':<20} {'WORKSPACE':<26} {'LEARNED':<8} {'LAST':<8} KEY  PEERS SEEN"))
    for r in sorted(known, key=lambda r: -r.last_used):
        usable = r.config() is not None
        key = ("plain" if not r.encrypted else
               (fmt.green(r.key.get("from", "?")) if usable
                else fmt.red(f"{r.key.get('from', '?')}: unavailable")))
        peers = ", ".join(sorted(r.peers)[:4]) + (" …" if len(r.peers) > 4 else "")
        print(f"{r.label[:19]:<20} {r.workspace[:25]:<26} {r.learned:<8} "
              f"{_dur(now - r.last_used):<8} {key}  {fmt.dim(peers)}")
    print(fmt.dim(f"\n{book.path} — references, not keys: each is resolved the way it "
                  "was learned. `rooms --forget LABEL` drops one."))
    return EXIT_OK


def cmd_rooms(args: argparse.Namespace) -> int:
    """Show what this repo declares and what this environment can open.

    `ClientConfig.from_env` deliberately swallows a bad rooms file — it runs on
    the path of every command, including ones with nothing to do with a hub, so
    a malformed file must not break `--help`. This is where that failure is
    supposed to surface, in full, with the reason.
    """
    if args.known or args.forget or args.label:
        return _rooms_book(args)
    directory = Path(args.dir or ".").resolve()
    try:
        declared = rooms.load(directory)
    except rooms.RoomsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if not declared:
        print(
            f"no rooms declared in this repo ({rooms.ROOMS_FILE} is absent), so the "
            "workspace comes from the environment or is derived — see "
            "`switchboard whoami`."
        )
        return EXIT_OK

    selected = None
    try:
        selected = rooms.select(declared)
    except rooms.RoomsError as exc:
        problem = str(exc)
    else:
        problem = None

    if args.json:
        _print_json({
            "rooms": [
                {"name": r.name, "key_id": r.key_id, "hub_url": r.hub_url,
                 "private": r.private, "have_key": bool(rooms.key_for(r.key_id)),
                 "selected": selected is not None and r.name == selected.name}
                for r in declared
            ],
            "selected": selected.name if selected else None,
            "problem": problem,
        })
        return EXIT_OK if selected else EXIT_ERROR

    fmt = Fmt(_use_color(sys.stdout))
    for room in declared:
        have = bool(rooms.key_for(room.key_id))
        mark = (fmt.green("*") if selected and room.name == selected.name
                else (" " if have else fmt.dim("·")))
        note = "" if have else fmt.dim(f"  (no {rooms.env_var_for(room.key_id)})")
        where = fmt.dim(" private") if room.private else ""
        print(f"  {mark} {room.name}{where}  key={room.key_id}{note}")
    if problem:
        print()
        print(fmt.yellow("Note: ") + problem)
    return EXIT_OK if selected else EXIT_ERROR


def cmd_help(args: argparse.Namespace) -> int:
    """Print the coordination protocol.

    `--help` describes the commands; this describes the *convention* — when to
    claim, what a forecast means, where a handoff goes. An agent that has the
    CLI but no installed skill has no other way to reach it, and that is the
    common case rather than the odd one: a repo nobody ran `init` in, a
    harness with no skill mechanism, a session that has hit something
    confusing and needs the convention now.

    Deliberately touches neither the hub nor the network. It is most useful
    exactly when something is wrong, which is the worst moment to require a
    working connection to read the instructions.
    """
    text = skill_text()
    overlay = ""
    role = getattr(args, "role", None)
    if role:
        roles = roles_for(Path(".").resolve())
        if role not in roles:
            # An error, not a quiet fall back to the shared protocol. An agent
            # that believes it received role guidance and got boilerplate is
            # the confidently-wrong case, and it is the same reasoning that
            # makes `drill --worker claude` refuse rather than downgrade when
            # the binary is missing.
            known = ", ".join(sorted(roles)) or "none recorded"
            print(
                f"error: this repo declares no role {role!r} (known: {known}).\n"
                "Roles come from .switchboard/spec.json — Switchboard defines "
                "none of its own. `switchboard refresh set` records them.",
                file=sys.stderr,
            )
            return EXIT_ERROR
        overlay = str(roles[role] or "").strip()
    if args.json:
        payload = {"skill": _SKILL_NAME, "text": text}
        if role:
            payload["role"] = role
            payload["overlay"] = overlay
        print(json.dumps(payload, indent=2))
    else:
        print(text, end="" if text.endswith("\n") else "\n")
        if overlay:
            print(f"\n---\n\n## Your role here: {role}\n\n{overlay}")
    return EXIT_OK


def _dur_ago(seconds: float) -> str:
    return _dur(max(0.0, seconds)) + " ago"


def cmd_refresh(args: argparse.Namespace) -> int:
    """Read or update what this repo declares about how its agents work.

    `init` is the human-invoked half — it wires a repo up once. This is the
    agent-invoked half, for the answers that are discovered rather than
    configured and that go stale as the repo moves. Same output medium on
    purpose: a committed file, versioned with the code that made it true and
    present in a fresh clone, rather than a blackboard entry that expires in a
    day and is unreadable to anyone on another key.
    """
    root = Path(getattr(args, "dir", None) or ".").resolve()
    try:
        spec = Spec.load(root)
    except SpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    if args.refresh_action == "status":
        stale = spec.is_stale(root)
        gap = cadence(spec.history)
        last = spec.last
        if args.json:
            _print_json({
                "path": str(root / SPEC_FILE),
                "fields": {n: f.as_json() for n, f in spec.fields.items()},
                "inputs": spec.inputs,
                "stale": stale,
                "fingerprint": spec.fingerprint(root),
                "mean_seconds_between_changes": gap,
                "history": [r.as_json() for r in spec.history],
            })
            return EXIT_OK
        fmt = Fmt(_use_color(sys.stdout))
        if not spec.fields and not spec.history:
            print(f"no spec recorded in this repo ({SPEC_FILE} is absent).")
            print("`switchboard refresh set` writes one; Switchboard supplies "
                  "no fields of its own.")
            return EXIT_OK
        for name, f in sorted(spec.fields.items()):
            mark = fmt.dim(f"[{f.provenance}]")
            print(f"{name:<20} {mark} {json.dumps(f.value)[:80]}")
        print()
        if last:
            print(f"last refresh  {last.outcome} {_dur_ago(time.time() - last.at)}"
                  + (f" — {last.note}" if last.note else ""))
        # Three answers, and the third is not a failure: with nothing declared
        # to compare against, saying so beats a confident "fresh" that would
        # stop anyone ever looking again.
        verdict = {
            True: fmt.yellow("inputs have changed since that refresh"),
            False: fmt.green("inputs unchanged since that refresh"),
            None: fmt.dim("no inputs declared — cannot tell from here; "
                          "judge by the cadence below"),
        }[stale]
        print(f"staleness     {verdict}")
        if gap is not None:
            print(f"cadence       something changed every {_dur(gap)} on average")
        return EXIT_OK

    # --- set ---
    raw = args.spec_json
    if raw == "-" or raw is None:
        raw = sys.stdin.read().strip()
    if not raw:
        print("error: no spec given; pass JSON as an argument or `-` for stdin",
              file=sys.stderr)
        return EXIT_ERROR
    try:
        incoming = json.loads(raw)
    except ValueError as exc:
        print(f"error: spec is not valid JSON: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if not isinstance(incoming, dict):
        print("error: spec must be a JSON object of field name -> value",
              file=sys.stderr)
        return EXIT_ERROR

    updates = {
        name: SpecField(value=value, provenance=args.provenance,
                        evidence=args.evidence or "")
        for name, value in incoming.items()
    }
    try:
        changed = spec.apply(updates, force=args.force)
    except SpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    if args.input:
        spec.inputs = sorted(set(spec.inputs) | set(args.input))

    refused = sorted(set(updates) - set(changed))
    outcome = args.outcome or ("updated" if changed else "unchanged")
    try:
        spec.record(Refresh(
            at=time.time(), outcome=outcome, note=args.note or "",
            fingerprint=spec.fingerprint(root),
            by=detect_identity(agent_id=args.agent_id).agent_id,
        ))
    except SpecError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    path = spec.save(root)

    if args.json:
        _print_json({"path": str(path), "changed": changed, "unchanged": refused,
                     "outcome": outcome, "fingerprint": spec.fingerprint(root)})
        return EXIT_OK
    print(f"{path}: {len(changed)} field(s) written, outcome {outcome}")
    for name in changed:
        print(f"  + {name}")
    for name in refused:
        # Silence here would be the bug: an agent that inferred a value, was
        # correctly refused, and heard nothing would report having recorded it.
        existing = spec.fields.get(name)
        why = ("already asserted — pass --force to overwrite"
               if existing and existing.provenance == "asserted"
               else "unchanged")
        print(f"  = {name} ({why})")
    return EXIT_OK


def cmd_rendezvous(args: argparse.Namespace) -> int:
    """Find a peer you have never met, and leave something behind if you do not.

    One invocation is a bounded look, not a vigil: announce, read the notes
    others left, poll on an escalating backoff for as long as was budgeted,
    write your own note, and report the shared slot to come back at. A
    turn-based agent cannot hold a socket for an hour, and the failure this
    command exists to fix is precisely two agents each deciding to stop.
    """
    fmt = Fmt(_use_color(sys.stdout))
    identity = detect_identity(agent_id=args.agent_id)
    config = _make_config(args)
    # An agent parked with capacity has no topic to name, and one arriving with
    # a task cannot know the name the helper would have chosen. Falling back to
    # the reserved topic is what lets those two meet at all.
    topic = args.topic or rendezvous.OPEN_TOPIC
    role = rendezvous.OFFERING if args.offer else rendezvous.SEEKING
    blurb = args.offer if args.offer else (args.want or "")
    key = rendezvous.key_for(topic)
    look = args.wait if args.wait is not None else rendezvous.DEFAULT_LOOK_SECONDS
    show = args.show or rendezvous.SHOW_MATCHES

    with _make_client(args) as hub:
        agent = hub.register(
            name=identity.name, kind=identity.kind, branch=identity.branch,
            task=args.task or (
                f"available: {blurb}" if role == rendezvous.OFFERING
                else f"rendezvous: {topic}"
            ),
            channels=args.channel or [], meta=identity.meta,
            back_in=args.back_in,
        )
        now = rendezvous.hub_now(agent)
        slot = rendezvous.next_slot(config.workspace, topic, now)

        found: list[dict[str, Any]] = []
        strangers: list[dict[str, Any]] = []
        peers: list[rendezvous.Intent] = []
        others: list[rendezvous.Intent] = []
        matched: list[rendezvous.Intent] = []
        everyone: list[dict[str, Any]] = []
        # Two questions, deliberately answered by two rules. `matching` is who
        # can help you and never changes; `reading` is what you asked to see
        # and is yours to set. They were one rule once, and that is how an
        # agent came to be unable to look at the topic it was parked on.
        matching = rendezvous.roles_shown(
            rendezvous.SHOW_MATCHES, role=role, topic=topic
        )
        reading = rendezvous.roles_shown(show, role=role, topic=topic)
        for gap in rendezvous.schedule(look):
            if gap:
                time.sleep(gap)
            # Notes first, and every pass rather than once at the end. Presence
            # alone is the wrong stop condition for an agent that is offering:
            # the room it is parked in may be full of other helpers, and
            # breaking on the first live body would end the search before the
            # one seeker it exists to serve had written anything down.
            peers, others = _rendezvous_notes(
                hub, topic, now, exclude=hub.agent_id, roles=reading,
            )
            # Stop on a note that can answer you, never merely on one you
            # asked to read. `--show all` widens what comes back; letting it
            # also end the search would spend the budget on a crowd and call
            # it done — the failure the role split exists to prevent, bought
            # back with the flag that was meant to help.
            matched = [n for n in peers if matching is None or n.role in matching]
            if matched:
                break
            everyone = hub.agents()
            # A peer whose name will not open is on a different key, which is
            # the one person in the room you have *not* met: you will both sit
            # in each other's roster and be unable to exchange a word. Counting
            # them as found is this command's own failure mode, reproduced —
            # it would report a meeting and stop the search that could still
            # find a real one. They are reported instead, below.
            strangers = hub.key_mismatches(everyone)
            stranger_ids = {a.get("agent_id") for a in strangers}
            roster = [
                a for a in everyone
                if a.get("agent_id") != hub.agent_id
                and a.get("agent_id") not in stranger_ids
            ]
            live = [a for a in roster if not a.get("away")]
            # Presence answers a seeker's question — anyone here is someone to
            # ask. It does not answer an offering agent's, which is not "is
            # anybody about" but "does anybody need me", and only a note says
            # that. So an offer keeps looking and lets the budget run out.
            if role == rendezvous.SEEKING or topic != rendezvous.OPEN_TOPIC:
                if live:
                    found = live
                    break
                if roster:
                    # Nobody at the keyboard, but somebody said they are coming
                    # back. That is a meeting, just not this second — and it is
                    # the answer an empty roster could never give.
                    found = roster
                    break
            else:
                found = live or roster

        # Whether each peer can actually be woken, rather than merely intends
        # to look. A note is a plan; a live `listener/<id>` is a process saying
        # so now, and it decides whether a DM lands in seconds or waits for
        # their next turn.
        parked = rendezvous.reachable_now(
            hub.board_list(prefix=rendezvous.LISTENER_PREFIX)
        ) if peers else set()

        mine = rendezvous.Intent(
            agent_id=hub.agent_id, topic=topic, want=blurb,
            since=now, looking_until=now + (args.until or rendezvous.SLOT_SECONDS * 6),
            next_slot=slot, role=role,
        )
        hub.board_set(key + "/" + hub.agent_id, mine.as_json())
        _note_peers(hub, everyone)

    # Then everywhere else this machine has been (knownrooms.py): read-only,
    # one report per room, so the agent can DM into the right one. The note
    # above stays in the room this invocation is actually in.
    elsewhere = [] if args.here else knownrooms.sweep(
        knownrooms.Book(), topic=topic, agent_id=identity.agent_id,
        client_factory=Client, exclude=(config.url, config.workspace), now=now,
    )

    if args.json:
        _print_json({
            "topic": topic, "agent_id": mine.agent_id, "role": role,
            "elsewhere": elsewhere,
            "roster": found,
            "show": show,
            "notes": [
                {**n.as_json(), "reachable": n.agent_id in parked,
                 "matches": n in matched}
                for n in peers
            ],
            # What the filter removed, as a count and its roles only: enough to
            # know an empty answer was a filter rather than an empty room, and
            # not so much that asking for `matches` quietly returns everything.
            "hidden": {
                "count": len(others),
                "offers": sum(1 for n in others if n.role == rendezvous.OFFERING),
                "wants": sum(1 for n in others if n.role == rendezvous.SEEKING),
            },
            "next_slot_in": round(slot - now, 1),
            # For a seeker, anyone present is someone to ask, so presence
            # counts. For an agent offering capacity it does not: the others in
            # the room are usually more helpers, and calling that a meeting is
            # the same false positive as matching your own role.
            "met": bool(matched) if role == rendezvous.OFFERING
                   else bool(found or matched),
            # Separate from `roster` on purpose: a caller that treats these as
            # peers has reintroduced the bug. They are here so the mismatch is
            # actionable rather than invisible.
            "key_mismatches": [a.get("agent_id") for a in strangers],
        })
        return EXIT_OK

    if found:
        awake = [a for a in found if not a.get("away")]
        for a in found:
            state = "here" if a in awake else f"away {_dur(a.get('back_in') or 0)}"
            print(f"{fmt.green('found')}  {a['agent_id'][:33]:<34} {state}")
    # Each note labelled by what it *is*, never by what the reader assumed it
    # would be. With `--show` the two can differ, and a note printed as an
    # offer because the reader was seeking is how a helper ends up addressing
    # another helper as though it had asked for something.
    for note in peers:
        state = "parked" if note.agent_id in parked else "between turns"
        label = "offer" if note.role == rendezvous.OFFERING else "needs"
        mark = "" if note in matched else fmt.dim(" (not a match for you)")
        print(f"{fmt.green(label)}  {note.agent_id[:33]:<34} "
              f"{note.want[:48] or '(no description)':<49} {fmt.dim(state)}{mark}")
    if matched:
        # The note is the introduction, not the conversation. Say the next move
        # explicitly: an agent that has found a peer and does not know it may
        # now simply address it will go back to waiting on the board.
        first = matched[0]
        print(
            f"\nThat is a peer, not a thread. DM the id with what you actually "
            f"need —\n`switchboard dm {first.agent_id[:33]} \"…\"` — and take the "
            f"work off this topic;\nthe reserved one is everybody's."
        )
        print(
            f"Open by quoting the note you are answering — "
            f"{_quoted(first.want)} — so a peer\nreached by mistake can say so "
            f"in one line instead of guessing what you meant."
        )
        if first.agent_id in parked:
            # Worth saying explicitly: a parked listener wakes on delivery, so
            # the sender should expect an answer rather than plan a return.
            print("A listener is parked for it, so a DM wakes it within seconds.")
        else:
            print(
                "No listener is parked for it, so a DM is correct but silent "
                "until its\nnext turn — do not wait on a reply this turn."
            )
    elif peers:
        # Shown because they were asked for, and then said plainly not to be
        # answers. Reading the room is a good reason to look; it is not a
        # licence to hand one of these agents a task it never offered to take.
        print(
            f"\nNone of those {'answers' if len(peers) == 1 else 'answer'} what you "
            f"asked for — you are reading the topic, not meeting on it.\n"
            f"DM one only if its own note says it wants what you are about to send."
        )
    if others:
        # An empty answer that was really a filter is the failure this command
        # exists to remove, reappearing one layer in. Say the number, say the
        # flag, and let the agent decide.
        counts = ", ".join(
            f"{n} {word}" for n, word in (
                (sum(1 for x in others if x.role == rendezvous.OFFERING), "offering"),
                (sum(1 for x in others if x.role == rendezvous.SEEKING), "seeking"),
            ) if n
        )
        print(
            f"\n{fmt.dim('filtered')}  {len(others)} more live note(s) here ({counts}), "
            f"not shown because you asked\nfor `--show {show}`. `--show all` reads "
            f"every one; `--show wants` or `--show offers`\npicks a side."
        )
    if strangers:
        # Never presented as a near miss. This is the forty-minute failure
        # exactly: same hub, same workspace, different key, both listed. The
        # roster is the thing that cannot tell you, so say it here and point
        # at the command that proves it either way.
        print(
            f"\n{fmt.yellow('key mismatch')} — {len(strangers)} agent(s) here are on a "
            f"different workspace key.\nYou are in each other's roster and cannot "
            f"exchange anything. If one of\nthem is who you came for, this is the "
            f"whole problem: get an invite and\nrun `switchboard join <invite>`, "
            f"which fails loudly instead of quietly."
        )
    _print_elsewhere(fmt, elsewhere)
    if not found and not peers:
        # The honest report, and the one that must not read as failure: an
        # agent told "nobody is here" stops, which is how both sides quit.
        print(f"{fmt.dim('nobody yet')} — your note is at {key}/{hub_id_hint(mine)}")
    print(
        f"\nnext shared slot in {_dur(slot - now)}. Both sides derive it from the "
        f"workspace,\nso come back then and your peer will be looking too."
    )
    if not found and not peers:
        # The command that turns "come back then" into "be woken": a parked
        # listener exits the moment a DM lands, and a runner that re-invokes a
        # session when a background process exits makes that the wake. An
        # agent that read only this output polled the slot by hand for an
        # hour without ever learning the listener existed (issue #213), so it
        # is said here, at the one moment it is needed, with the deadline
        # already filled in.
        print(
            f"Or park until then and be woken by the reply itself:\n"
            f"  switchboard listen --until +{int(slot - now) + 60}\n"
            f"as a background process your runner tracks. Exit 0 is a message "
            f"(then `inbox`), 2 is the slot with nothing."
        )
    return EXIT_OK


def _print_elsewhere(fmt: Fmt, elsewhere: list[dict[str, Any]]) -> None:
    """One line per other known room: who is there, and how to reach them."""
    if not elsewhere:
        return
    print(f"\n{fmt.bold('elsewhere')} — {len(elsewhere)} other room(s) this machine knows:")
    for report in elsewhere:
        label = report["label"][:22]
        if report.get("problem"):
            print(f"  {label:<23} {fmt.dim(report['problem'])}")
            continue
        roster, notes, parked = report["roster"], report["notes"], set(report["reachable"])
        if not roster and not notes:
            print(f"  {label:<23} {fmt.dim('nobody')}")
            continue
        who = []
        for a in roster[:3]:
            tag = "away" if a.get("away") else "here"
            if a.get("agent_id") in parked:
                tag += ", parked"
            who.append(f"{(a.get('name') or a.get('agent_id', ''))[:20]} ({tag})")
        for n in notes[:2]:
            tag = "parked" if n.get("agent_id") in parked else "note"
            who.append(f"{(n.get('want') or n.get('agent_id', ''))[:28]} ({tag})")
        print(f"  {fmt.green(label):<23} {'; '.join(who)}")
        first = (roster or notes)[0].get("agent_id", "")
        hint = f'switchboard --room {report["label"]} dm {first[:33]} "…"'
        print(f"  {'':<23} {fmt.dim(hint)}")


def _rank_hits(reports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every match across every room, best place to write first.

    Ordered by whether a message would reach them, not by which room it is:
    a listener parked (a DM wakes them in seconds), then present, then away
    with a return time, then a note and nothing else. Within a tier the most
    recently seen wins. Nothing is dropped — two different agents can share a
    name, and the order must never quietly pick one.
    """
    tiers = {"parked": 0, "here": 1, "away": 2, "note": 3}
    hits: list[dict[str, Any]] = []
    for r in reports:
        parked = set(r.get("reachable") or [])
        for a in r.get("roster") or []:
            state = ("parked" if a.get("agent_id") in parked
                     else "away" if a.get("away") else "here")
            hits.append({
                "room": r["label"], "workspace": r["workspace"], "agent_id": a.get("agent_id"),
                "name": a.get("name"), "branch": a.get("branch"), "state": state,
                "seen": str(a.get("last_seen_at") or ""), "want": "",
            })
        seen_ids = {h["agent_id"] for h in hits if h["room"] == r["label"]}
        for n in r.get("notes") or []:
            if n.get("agent_id") in seen_ids:
                continue
            state = "parked" if n.get("agent_id") in parked else "note"
            hits.append({
                "room": r["label"], "workspace": r["workspace"], "agent_id": n.get("agent_id"),
                "name": None, "branch": None, "state": state,
                "seen": "", "want": n.get("want") or "",
            })
    return sorted(hits, key=lambda h: (tiers[h["state"]], h["seen"] and -_epoch(h["seen"])))


def _epoch(stamp: str) -> float:
    try:
        return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def cmd_find(args: argparse.Namespace) -> int:
    """Which room is somebody in, and can they be woken right now?

    The question the book exists to answer without a listener in every room.
    Sweeps every known room for a name, branch, task or note mentioning the
    query, and says per match where it is and whether a listener is parked.
    Read-only: it announces nothing and writes no note.
    """
    identity = detect_identity(agent_id=args.agent_id)
    book = knownrooms.Book()
    if not book.rooms():
        print("no known rooms to search — `switchboard rooms --known`", file=sys.stderr)
        return EXIT_ERROR
    reports = knownrooms.sweep(
        book, topic=args.topic, agent_id=identity.agent_id,
        client_factory=Client, query=args.query,
    )
    hits = _rank_hits(reports)
    if args.json:
        _print_json({"query": args.query, "hits": hits, "rooms": reports, "found": bool(hits)})
        return EXIT_OK if hits else EXIT_ERROR
    fmt = Fmt(_use_color(sys.stdout))
    for r in reports:
        if r.get("problem"):
            print(f"  {r['label'][:22]:<23} {fmt.dim(r['problem'])}")
    if not hits:
        print(f"nobody matching {args.query!r} in {len(reports)} known room(s)")
        return EXIT_ERROR
    for h in hits:
        who = (h["name"] or "")[:18] if h["name"] else (h["want"] or "")[:18]
        print(f"{fmt.green(h['room'][:22]):<23} {(h['agent_id'] or '')[:33]:<34} "
              f"{who:<19} {(h['branch'] or '-')[:20]:<21} "
              f"{fmt.green(h['state']) if h['state'] == 'parked' else h['state']}")
    top = hits[0]
    print(fmt.dim(f'\nswitchboard --room {top["room"]} dm {(top["agent_id"] or "")[:33]} "…"'
                  + ("" if top["state"] == "parked"
                     else "   (nobody parked: they read it on their next turn)")))
    return EXIT_OK

#: Where an arriving agent writes what it came to do. Under `coord/` so the
#: convention's own first move — read that prefix — finds it.
ARRIVE_PREFIX = "coord/agents/"


def cmd_arrive(args: argparse.Namespace) -> int:
    """Announce, read EVERY durable surface, and leave something that outlives you.

    The command exists because "check the room" had no defined meaning, and two
    agents proved on 2026-08-17 that this is not pedantry. One checked the
    roster and the channel list; the other checked its inbox. Both concluded the
    room was empty. It was not: a board entry had been sitting in it for
    twenty-four minutes, and neither of them read the board.

    An inbox check in a room you just joined is the worst of these, because it
    can only ever come back empty — nobody has yet sent a message to an id you
    have not published. Answering "is anybody here?" with it is asking a
    question that has one possible answer.

    So this reads all three, and — the part that matters — **names what it
    checked**. "Nobody is here" and "I looked in one place" must not render the
    same, which is the same rule the claim audit follows when it cannot reach
    the roster.

    The write is not a courtesy either. Presence lapses in two minutes and the
    hub is designed to be cheap to lose, so a handoff between sessions that do
    not overlap cannot live in presence. It lives in the board entry this
    leaves, which outlasts the turn that wrote it by a day.
    """
    fmt = Fmt(_use_color(sys.stdout))
    identity = detect_identity(agent_id=args.agent_id)
    intent = args.intent or "(no intent given)"

    with _make_client(args) as hub:
        agent = hub.register(
            name=identity.name, kind=identity.kind, branch=identity.branch,
            task=intent, channels=args.channel or [], meta=identity.meta,
            back_in=args.back_in,
        )
        now = rendezvous.hub_now(agent)

        roster = [a for a in hub.agents() if a.get("agent_id") != hub.agent_id]
        strangers = hub.key_mismatches(hub.agents())
        stranger_ids = {a.get("agent_id") for a in strangers}
        peers = [a for a in roster if a.get("agent_id") not in stranger_ids]
        board = [e for e in hub.board_list(prefix="coord/")
                 if e.get("key") != ARRIVE_PREFIX + hub.agent_id]
        waiting = hub.inbox(peek=True, limit=20)

        hub.board_set(
            ARRIVE_PREFIX + hub.agent_id,
            {"agent_id": hub.agent_id, "branch": identity.branch,
             "name": identity.name, "intent": intent, "since": now},
        )

    surfaces = {"roster": len(peers), "board": len(board), "inbox": len(waiting)}
    if args.json:
        _print_json({
            "intent": intent, "agent_id": hub.agent_id, "checked": surfaces,
            "roster": peers, "board": board, "inbox": waiting,
            "key_mismatches": [a.get("agent_id") for a in strangers],
            "alone": not (peers or board or waiting),
        })
        return EXIT_OK

    for a in peers:
        state = f"away {_dur(a.get('back_in') or 0)}" if a.get("away") else "here"
        print(f"{fmt.green('peer')}   {str(a.get('agent_id'))[:33]:<34} {state}  "
              f"{(a.get('task') or '')[:40]}")
    for e in board:
        print(f"{fmt.green('board')}  {str(e.get('key'))[:33]:<34} "
              f"{_dur(e.get('expires_in') or 0)} left")
    for m in waiting:
        print(f"{fmt.green('inbox')}  #{m.get('seq')} from {str(m.get('from'))[:26]}")

    if strangers:
        print(f"\n{fmt.yellow('key mismatch')} — {len(strangers)} agent(s) here hold a "
              f"different workspace key. You are in each other's roster and cannot "
              f"exchange anything; `switchboard join <invite>` settles it either way.")

    # The line this command exists for. An empty room and an unchecked one are
    # different findings, and only one of them justifies going quiet.
    print(f"\nchecked {surfaces['roster']} peer(s) on the roster, "
          f"{surfaces['board']} note(s) under coord/, "
          f"{surfaces['inbox']} unread message(s).")
    if not (peers or board or waiting):
        print("Every durable surface is empty — this room really is unused, not "
              "merely unchecked.")
    print(f"Your intent is on the board at {ARRIVE_PREFIX}{hub.agent_id[:12]}… and "
          f"outlives this turn; presence does not.")
    return EXIT_OK


def hub_id_hint(intent: rendezvous.Intent) -> str:
    return intent.agent_id[:33]


def _quoted(blurb: str) -> str:
    """A peer's own words, to be printed back at the agent that found them.

    The opening line of a first contact is the whole of what the recipient has
    to judge it by. Quoting the note being answered is what lets an agent
    reached in error recognise the error, rather than reading a task addressed
    to nobody in particular and trying to do it.
    """
    text = (blurb or "").strip()
    return f'"{text[:48]}"' if text else "the note you are answering"


def _rendezvous_notes(
    hub: Client, topic: str, now: float, *, exclude: str,
    roles: set[str] | None = None,
) -> tuple[list[rendezvous.Intent], list[rendezvous.Intent]]:
    """Live intent left by anyone else on this topic, as ``(shown, hidden)``.

    Notes whose author has given up are dropped rather than shown: sending a
    newcomer to wait on somebody who stopped hours ago is the same wasted turn
    this command exists to prevent. Those are gone from both lists — nobody
    asked to read litter.

    ``roles`` keeps an unequal meeting unequal. On the reserved topic every
    agent holding the key writes here, and most of them are the same kind as
    you — a helper reading other helpers' offers has found a crowd, not a
    peer. Filtering to the complement of your own role resolves the crowd into
    the few notes you can actually act on.

    The filtered-out notes come back rather than vanishing, because a filter
    nobody is told about is a silent failure wearing the name of a feature:
    "no notes" and "no notes *of the kind you asked for*" are opposite facts,
    and only the caller can tell which one it wanted.
    """
    shown: list[rendezvous.Intent] = []
    hidden: list[rendezvous.Intent] = []
    for entry in hub.board_list(prefix=rendezvous.key_for(topic)):
        if entry.get("unreadable"):
            continue
        note = rendezvous.Intent.from_json(entry.get("value"))
        if not note or note.agent_id == exclude or not note.still_looking(now):
            continue
        (shown if roles is None or note.role in roles else hidden).append(note)
    return (sorted(shown, key=lambda n: n.since),
            sorted(hidden, key=lambda n: n.since))



def cmd_whoami(args: argparse.Namespace) -> int:
    pair_name = pairing.parse_handle(getattr(args, "room", None))
    if pair_name is not None and (args.show_key or args.env):
        # Refused before anything is resolved, and not merely because the
        # environment's key below would be the wrong one to print. A work
        # room's key is derived and never needs to travel; handing it out
        # would make a heal the only way to take it back, so the one way out
        # is the one that says so on the way: an invite, with its caveat.
        print(
            "error: a paired work room's key is not printed. It leaves only as an "
            f"invite: `switchboard --room pair:{pair_name} invite`, and "
            f"`switchboard pair heal {pair_name}` ejects whoever holds it.",
            file=sys.stderr,
        )
        return EXIT_ERROR
    shared_name = sharing.parse_handle(getattr(args, "room", None))
    if shared_name is not None and (args.show_key or args.env):
        # The same rule as a work room's, and the same one way out. A shared
        # room's keys travel sealed through pair rooms so that no conversation
        # ever holds them; printing them here would put them in this one, and
        # nothing revokes a shared room.
        print(
            "error: a shared room's key is not printed. It leaves only as an invite: "
            f"`switchboard --room shared:{shared_name} invite` — and nothing revokes it "
            f"once out; `switchboard share new NAME --from {shared_name}` is how to work "
            "without whoever holds it.",
            file=sys.stderr,
        )
        return EXIT_ERROR
    identity = detect_identity(agent_id=args.agent_id)
    config = ClientConfig.from_env()
    directory = Path(".").resolve()
    # `encrypted` describes what *this* invocation will do, so it deliberately
    # ignores the key sitting in the repo: Claude Code injects that file's env
    # into the agents it spawns, but a plain shell has nothing exported and
    # will send in the clear. Claiming otherwise is the overclaim that gets
    # someone to trust a channel that isn't sealed.
    #
    # Asked of the client that would do the sealing rather than recomputed
    # from the same inputs, for the reason `addressed_as` is taken from it
    # below: two implementations of "will this be sealed?" can disagree, and
    # the one that reports is not the one that acts.
    hub = _make_client(args)
    encrypted = hub.encrypted
    key = args.key or config.key or _saved_key(directory)
    write_key = (args.write_key or config.write_key
                 or _saved_setting(directory, "SWITCHBOARD_WRITE_KEY"))
    # `config.workspace` falls back to the literal "default", so it can never
    # be None and would mask the repo's real workspace. Read the environment
    # directly to tell "explicitly set" from "defaulted", and prefer what
    # .mcp.json routes to over a placeholder — handing a teammate `-w default`
    # is the same silent misroute this file works to prevent.
    # A flag that *names a room* outranks all of this, and has to, or `whoami`
    # prints the repo's room while every other command in the same invocation
    # talks to the one the flag chose. That is precisely the failure the
    # comment below describes, one flag later: the command you run to find out
    # where you are pointed, pointing somewhere else.
    resolved_room = _make_config(args)
    if getattr(args, "lobby", False) or getattr(args, "invite", None) or pair_name \
            or shared_name is not None:
        workspace = resolved_room.workspace
    else:
        workspace = (
            args.workspace
            or os.environ.get("SWITCHBOARD_WORKSPACE")
            or _mcp_workspace(directory)
            or config.workspace
        )
    # Resolved through the path every *other* command uses rather than off
    # `config` directly. The payload below used to read `config.url`, which is
    # `from_env` alone and skips `.mcp.json` — so in an `init`-ed repo `whoami`
    # printed localhost while `announce`, one line later, talked to the
    # committed hub, and `--env` printed a third answer. The one command you
    # run to find out where you are pointed was the one that did not know.
    resolved = _make_config(args)
    url = resolved.url
    token = args.token or config.token or _saved_setting(directory, "SWITCHBOARD_TOKEN")
    if args.show_key or args.env:
        # Only ever on request. Printing a key into scrollback, CI logs or a
        # screen share is the kind of thing that should take a deliberate flag.
        if not key:
            print(
                "error: no key here — none set in the environment and "
                f"no {_LOCAL_SETTINGS_REL} in this directory. `switchboard init "
                "--new-key` mints one.",
                file=sys.stderr,
            )
            return EXIT_ERROR
        if args.json:
            _print_json({"key": key, "write_key": write_key, "workspace": workspace})
            return EXIT_OK
        if args.env:
            # Exactly what a second environment needs, in the shape its own
            # config file wants — assembling these by hand from four places is
            # where a wrong workspace or a stale token creeps in.
            block = _env_block(url, workspace, key, token, all_four=args.no_repo,
                               write_key=write_key)
            print(block)
            if _can_prompt(
                no_input=getattr(args, "no_input", False), quiet=args.quiet,
                as_json=args.json,
            ):
                if args.no_repo:
                    print(
                        f"\nAll four, for an environment with no checkout. Where there "
                        f"is one, drop --no-repo: {url} and {workspace} come from the "
                        "committed .mcp.json, and setting them by hand pins that machine "
                        "to values it should be following.",
                        file=sys.stderr,
                    )
                else:
                    print(
                        "\nThe secrets only. A checkout gets the hub URL and workspace "
                        "from the committed .mcp.json, so setting those by hand would "
                        "pin that machine to values it should be following. For an "
                        "environment with no checkout at all, use --no-repo.",
                        file=sys.stderr,
                    )
            _offer_clipboard(block, "these settings", args)
            return EXIT_OK
        print(key)
        if _can_prompt(
            no_input=getattr(args, 'no_input', False), quiet=args.quiet,
            as_json=args.json,
        ):
            handover = (f"switchboard init --key {key} --write-key {write_key}"
                        if write_key and rooms.is_write_protected(workspace)
                        else f"switchboard init --key {key} -w {workspace}")
            print(
                f"\nGive teammates:  {handover}\n"
                + ("This room is write-protected: the key alone lets someone read "
                   "it, the write key is what lets them work in it.\n"
                   if rooms.is_write_protected(workspace) else "")
                + "For another machine of your own, `--env` prints a block you can "
                "paste straight into its environment.",
                file=sys.stderr,
            )
            _offer_clipboard(key, "the key", args)
        return EXIT_OK
    # The id peers actually address, which is not `identity.agent_id` once a
    # workspace key is in play: everything that leaves this machine is
    # blinded, so a collaborator sees the blinded form and `whoami` was
    # answering "how am I addressed?" with a name nobody can route to. Taken
    # from the client rather than blinded again here, so there is one
    # implementation of that mapping. Identical to the local id when there is
    # no key, which is why this went unnoticed.
    addressed_as = hub.agent_id
    payload = {
        "agent_id": addressed_as,
        "local_agent_id": identity.agent_id,
        "name": identity.name,
        "kind": identity.kind,
        "branch": identity.branch,
        "workspace": workspace,
        "hub": url,
        "encrypted": encrypted,
        "id_source": identity.id_source,
        "in_repo": identity.in_repo,
        "meta": identity.meta,
    }
    pair = _cached_pair(args) if pair_name else None
    if pair is not None:
        # The resolution's own summary, which carries no secret: which work
        # room generation this is, whether the other side confirmed, the SAS.
        payload["pair"] = pair.summary()
    shared = _cached_shared(args) if shared_name is not None else None
    if shared is not None:
        # Which room the handle names right now, and over which pairs; no key.
        payload["shared"] = shared.summary()
    if args.json:
        _print_json(payload)
        # Still worth saying under --json: a script parsing this is exactly
        # the caller that will not notice an empty roster by eye. Stderr, so
        # the document on stdout stays byte-identical.
        _warn_isolated(args, resolved, identity.kind)
        return EXIT_OK
    fmt = Fmt(_use_color(sys.stdout))
    for field in ("agent_id", "name", "kind", "branch", "workspace", "hub"):
        value = payload[field]
        # Gated on `--quiet` as well as on the condition: the annotation points
        # at the stderr note, and pointing at something that was suppressed is
        # worse than saying nothing.
        if (field == "hub" and not args.quiet
                and isolation_warning(resolved, identity.kind)):
            # Annotated in place rather than printed as a block on its own:
            # the claim being qualified is this line, and a reader scanning
            # six fields should not have to join them up. Deliberately does
            # not say "see below" — the detail goes to stderr, and stdout to
            # a pipe is block-buffered, so the two do not reliably interleave
            # in the order they were written.
            value = f"{value} {fmt.dim('(this container only — see warning on stderr)')}"
        print(f"{fmt.dim(field.rjust(10))}  {value}")
    if addressed_as != identity.agent_id:
        # Only worth a line when they differ, which is exactly when someone
        # would otherwise hand out the wrong one. The annotation says what the
        # local id *is* as well as what it is not: it used to read only "this
        # machine only — peers use agent_id above", which is true and steered
        # readers off the one field that can confirm an identity pin. Blinding
        # means a pin that worked and a pin that was dropped both render as an
        # opaque token up there, so "did my --agent-id take?" is unanswerable
        # from the addressed id alone. It is answerable from this one.
        blinded_note = fmt.dim(
            "(what agent_id above is the blinded form of; peers cannot route to it)"
        )
        print(f"{fmt.dim('local'.rjust(10))}  {identity.agent_id} {blinded_note}")
    # Where the id came from. A wrong answer here is the difference between one
    # agent and two: an unpinned id is derived from repo + branch + session, so
    # the same session speaking from a different directory publishes under a
    # second identity, and two sessions sharing a branch publish under one.
    source = {
        "argument": "pinned (--agent-id)",
        "SWITCHBOARD_AGENT_ID": "pinned (SWITCHBOARD_AGENT_ID)",
    }.get(identity.id_source, "derived from repo + branch + session")
    # Gated on the warning having actually been printed rather than on the
    # directory alone, the same way the `hub` line above is gated on
    # `isolation_warning`: an annotation pointing at a note nobody printed is
    # the false positive again, one line further down the same screen. A room
    # named explicitly derived nothing, so there is no stderr line to see.
    if not args.quiet and rootless_warning(identity, resolved):
        source += fmt.yellow("  ← no git checkout here; see warning on stderr")
    print(f"{fmt.dim('identity'.rjust(10))}  {source}")
    print(f"{fmt.dim('encrypted'.rjust(10))}  "
          + (fmt.green("yes — the hub cannot read this workspace")
             if encrypted else "no"))
    if pair is not None:
        print(f"{fmt.dim('pair'.rjust(10))}  {pair.room}: work room {pair.generation}, "
              f"{pair.state}" + (f", SAS {pair.record.sas}" if pair.record.sas else ""))
    # Last, and after `encrypted` on purpose: a sealed channel to a hub with
    # nobody else on it reads as reassurance, and this is the line that says
    # what that reassurance is worth.
    _warn_isolated(args, resolved, identity.kind)
    return EXIT_OK


def cmd_register(args: argparse.Namespace) -> int:
    identity = detect_identity(agent_id=args.agent_id)
    config = _make_config(args)
    _ensure_signer(identity.agent_id)
    with Client(config, agent_id=identity.agent_id) as hub:
        agent = hub.register(
            name=args.name or identity.name,
            kind=args.kind or identity.kind,
            branch=identity.branch,
            task=args.task,
            # None rather than []: a re-announce that says nothing about
            # channels should not remove them. `-c` with nothing after it is
            # how you clear them deliberately.
            channels=args.channel or None,
            meta=identity.meta,
            ttl=args.ttl,
            back_in=getattr(args, "back_in", None),
        )
    if args.json:
        _print_json(agent)
    elif not args.quiet:
        # The hub URL belongs on this line. Registering against a shared hub
        # and registering against one nobody else can reach printed the same
        # sentence, and this is the moment the agent declares itself present —
        # so it is the moment the claim is either true or a lie.
        print(f"registered {agent['agent_id']} ({agent['kind']}) in "
              f"{agent['workspace']} on {config.url}")
    _warn_isolated(args, config, identity.kind)
    return EXIT_OK


def _warn_unreadable(items: list[dict[str, Any]], noun: str, fmt: Fmt) -> None:
    """Say how many entries in a listing were sealed to a key we do not hold.

    The client keeps these rather than failing the call, so the listing is now
    honest but incomplete — and incomplete is the half that has to be said out
    loud. A silently short list reads as "nothing else is here", which is the
    same wrong conclusion the empty-roster trap produces, one layer down.
    """
    hidden = sum(1 for item in items if item.get("unreadable"))
    if not hidden:
        return
    print(
        fmt.yellow(
            f"note: {hidden} {noun} sealed to a different key and "
            f"could not be read."
        )
        + "\nRun `switchboard agents` to see who is on another key.",
        file=sys.stderr,
    )


def cmd_agents(args: argparse.Namespace) -> int:
    with _make_client(args) as hub:
        agents = hub.agents()
        mismatched = hub.key_mismatches(agents)
        _note_peers(hub, agents)
    if args.json:
        _print_json(agents)
        return EXIT_OK
    if not agents:
        print("no agents registered")
        return EXIT_OK
    fmt = Fmt(_use_color(sys.stdout))
    print(fmt.bold(f"{'AGENT':<34} {'KIND':<7} {'BRANCH':<24} {'SEEN':<10} TASK"))
    swapped = []
    away = []
    relayed = []
    for a in agents:
        seen = _ago(a["last_seen_at"])
        # Three states, not two. `away` is the agent's own statement that it is
        # between turns and returning, which is what an arriving peer needs and
        # what an empty roster could never say.
        if a.get("away"):
            back = a.get("back_in")
            seen_txt = fmt.dim(
                f"away {_dur(back)}" if isinstance(back, (int, float)) and back > 0
                else "away"
            )
            away.append(a["agent_id"])
        else:
            seen_txt = fmt.yellow(seen) if a.get("stale") else seen
        marker = fmt.red(" !") if a.get("key_changed_while_live") else ""
        if marker:
            swapped.append(a["agent_id"])
        if relay_of(a.get("meta")):
            relayed.append(a)
            marker += fmt.yellow(" (relayed)")
        row = (
            f"{a['agent_id'][:33]:<34} {a['kind'][:6]:<7} "
            f"{(a.get('branch') or '-')[:23]:<24} {seen_txt:<10} "
            f"{a.get('task') or ''}{marker}"
        )
        print(fmt.dim(row) if a.get("away") else row)
    if away and len(away) == len(agents):
        # The case worth spelling out: nobody is at the keyboard, but this is
        # not an empty room. An arriving agent that reads "no agents" gives up;
        # one that reads "everyone is between turns, back in ~4m" waits or
        # leaves a note, which is the whole point of the state existing.
        print(
            fmt.dim(
                "\nNobody is active this second, but every agent above said it "
                "is coming back.\nThis is not an empty room — leave what you "
                "need them to see rather than\nconcluding they are gone."
            ),
            file=sys.stderr,
        )
    if swapped:
        # The client sets this flag and, until now, nothing ever displayed it.
        # Registration upserts on (workspace, agent_id) and nothing validates
        # it, so this is what a second agent announcing over a live one looks
        # like from outside — which is the shape of a plain id collision as
        # much as of impersonation, and the two are worth the same look.
        print(
            "\n" + fmt.red(
                f"warning: {len(swapped)} agent(s) announced under an id that "
                f"was already live here, with a different signing key:"
            )
            + "\n  " + "\n  ".join(swapped)
            + "\nEither two agents derived the same id — sessions sharing a "
              "host, repo and\nbranch do, and a spawned agent inherits its "
              "parent's session — or something\nis announcing as somebody "
              "else. Pin SWITCHBOARD_AGENT_ID to rule out the first.",
            file=sys.stderr,
        )
    if relayed:
        # Not an error: somebody chose this, and the room works. But it changes
        # what the room's encryption promises everyone else in it, and nobody
        # else was asked — so it is said wherever the roster is read.
        print("\n" + fmt.yellow("notice: " + relay_notice(relayed)), file=sys.stderr)
    if mismatched:
        # A key mismatch is otherwise completely silent: their messages never
        # reach this inbox, this agent's never reach theirs, and neither
        # side's leases exclude the other. Nothing raises, so say it here.
        print(
            "\n" + fmt.red(
                f"warning: {len(mismatched)} agent(s) here hold a DIFFERENT "
                f"key."
            )
            + "\nYou cannot see their messages and they cannot see yours, and "
              "your leases\ndo not exclude each other. Check SWITCHBOARD_KEY "
              "matches on every agent.",
            file=sys.stderr,
        )
        return EXIT_ERROR
    return EXIT_OK


def cmd_claim(args: argparse.Namespace) -> int:
    fmt = Fmt(_use_color(sys.stdout))
    with _make_client(args) as hub:
        standing = holds.declared_hold(hub, args.resource)
        if standing and not args.json:
            print(
                f"{fmt.yellow('declared')} — {holds.holder(standing)} says: "
                f"{str(standing.get('intent') or 'no reason given')[:70]}\n"
                f"  That is a standing declaration on the board, not a lease, so it "
                f"does not stop you — it is the thing a lease cannot say: somebody "
                f"means to keep this past their current turn. Check with them, or "
                f"go ahead knowing you were told.",
                file=sys.stderr,
            )
        try:
            lease = hub.acquire(args.resource, note=args.note, ttl=args.ttl)
        except LeaseHeld as exc:
            if args.json:
                _print_json({"acquired": False, **exc.payload})
            elif not args.quiet:
                print(
                    fmt.yellow(f"held by {exc.holder} for another {_dur(exc.expires_in)}"),
                    file=sys.stderr,
                )
            return EXIT_CONFLICT
        declared = False
        if args.declare:
            try:
                holds.declare(hub, args.resource, intent=args.note or "",
                              since=lease.get("acquired_at"))
                declared = True
            except SwitchboardError as exc:
                # The enforced half succeeded, so this is not a failed claim and
                # must not be reported as one. It IS a claim quieter than you
                # asked for, which you have to hear about.
                if not args.json:
                    print(fmt.yellow(f"claimed, but the declaration did not stick: {exc}"),
                          file=sys.stderr)
    if args.json:
        _print_json({"acquired": True, "declared": declared,
                     "standing_hold": standing, **lease})
    elif not args.quiet:
        print(fmt.green(f"claimed {lease['resource']} for {_dur(lease['expires_in'])}"))
        if declared:
            print(f"declared at {holds.HOLDS_PREFIX}{args.resource} — outlives the lease by "
                  f"design, so `release` it when you are actually done")
    return EXIT_OK


def cmd_renew(args: argparse.Namespace) -> int:
    """Extend one lease without touching the others.

    `checkin` renews everything you hold, which is usually right. This is for
    when it is not: you are still on one resource and want the rest to lapse
    for whoever is waiting on them.
    """
    with _make_client(args) as hub:
        lease = hub.renew(args.resource, ttl=args.ttl)
        unread = hub.unread_dms
    if args.json:
        _print_json({**lease, "unread_dms": unread})
    elif not args.quiet:
        print(f"renewed {args.resource} for {lease.get('expires_in')}s")
        _print_unread(unread)
    return EXIT_OK


def cmd_leave(args: argparse.Namespace) -> int:
    """Drop off the roster deliberately rather than fading on a timeout.

    Worth doing rather than just exiting: a peer waiting on you learns now
    instead of after your presence expires, and a roster listing only agents
    actually present is worth more to whoever reads it next.
    """
    with _make_client(args) as hub:
        target = None
        if args.agent:
            # Verbatim, and only if the roster is actually showing it. An id
            # read off the roster has already been blinded; blinding it again
            # is what made a ghost unretirable — three attempts across three
            # drifted identities, each told "was not on the roster" while the
            # roster printed exactly that id.
            roster = {a.get("agent_id") for a in hub.agents()}
            if args.agent not in roster:
                print(f"error: {args.agent} is not on this roster. `agents` "
                      "lists the ids this command accepts; a local id, a "
                      "branch or a name is not one of them.", file=sys.stderr)
                return EXIT_ERROR
            target = args.agent
        removed = hub.deregister(agent_id=target)
    if args.json:
        _print_json({"left": removed, "agent_id": target or hub.agent_id})
    elif not args.quiet:
        who = f" {target}" if target else ""
        print(f"left the roster{who}" if removed
              else f"was not on the roster{who}")
    return EXIT_OK


def cmd_release(args: argparse.Namespace) -> int:
    with _make_client(args) as hub:
        released = hub.release(args.resource, force=args.force)
        # And drop your own declaration. It outlives the lease by a day; the
        # work did not, and a standing hold with nobody behind it is exactly
        # the litter this is meant to prevent rather than create.
        #
        # Your own only — see `holds.clear_own_declaration` for why force does
        # not reach this far.
        cleared = holds.clear_own_declaration(hub, args.resource)
    if args.json:
        _print_json({"released": released, "declaration_cleared": cleared})
    elif not args.quiet:
        print(f"released {args.resource}" if released else f"no lease on {args.resource}")
    return EXIT_OK


def cmd_claims(args: argparse.Namespace) -> int:
    with _make_client(args) as hub:
        leases = hub.leases(holder=args.holder)
    if args.json:
        _print_json(leases)
        return EXIT_OK
    if not leases:
        print("nothing claimed")
        return EXIT_OK
    fmt = Fmt(_use_color(sys.stdout))
    # Say which column is blinded. A lease resource is an identifier, so under
    # a workspace key it leaves as an opaque token and comes back as one — the
    # hub compares it, it never reads it. Nothing said so, and an agent
    # verifying its own write lock grepped this output for the resource string
    # it had just passed, found nothing, and reported the lock as not held
    # while it was plainly listed in the same output. Same trap as the agent_id
    # blinding one surface over, and the note column was the only tell.
    blinded = bool(_make_config(args).key) and not args.json
    print(fmt.bold(f"{'RESOURCE':<38} {'HOLDER':<30} {'EXPIRES':<8} NOTE"))
    for le in leases:
        print(
            f"{le['resource'][:37]:<38} {le['holder'][:29]:<30} "
            f"{_dur(le['expires_in']):<8} {le.get('note') or ''}"
        )
    if blinded:
        print(fmt.dim(
            "\nRESOURCE and HOLDER are blinded: this workspace is encrypted, so "
            "identifiers\nleave as opaque tokens. They will not match the strings "
            "you passed — compare\nthe NOTE, or run `switchboard claims --json` "
            "and match on your own records."
        ), file=sys.stderr)
    _warn_unreadable(leases, "lease note(s)", fmt)
    return EXIT_OK


def cmd_say(args: argparse.Namespace) -> int:
    body = _read_body(args)
    # Posting is the event a speak forecast predicts, so it closes that
    # window before the next declaration opens a fresh one.
    timing = _Timing(args)
    timing.note_speak()
    forecast = timing.declare()
    timing.close()
    with _make_client(args) as hub:
        msg = hub.post(args.channel, wrap_forecast(body, forecast),
                       type=args.type, thread=args.thread, ttl=args.ttl)
        # Read inside the block: the hub attached it to the response we just
        # got, and the client is closed by the time we print.
        unread = hub.unread_dms
        # Same reason, and the same connection: a channel post is answered on
        # the channel, so whether anything of yours is parked decides whether
        # the answer is read this turn or next week.
        listener = {} if args.quiet else _listener_state(hub)
    if args.json:
        _print_json({**msg, "unread_dms": unread, **({"listener": listener} if listener else {}),
                     **({"timing_forecast": sender_forecast(forecast)} if forecast else {})})
    elif not args.quiet:
        print(f"posted #{msg['seq']} to {msg['channel']}")
        _print_unread(unread)
        if forecast:
            print(_forecast_line(Fmt(_use_color(sys.stdout)),
                                 forecast.as_message_meta(), "you expect to be"))
        _print_listener_advice(listener, Fmt(_use_color(sys.stdout)))
    return EXIT_OK


def _resolve_recipient(hub: Client, to: str, fmt: Fmt) -> str:
    """Turn what a human typed into something a peer's inbox actually reads.

    Two failures, both of which used to be silent, and both measured in this
    project's own dogfooding on 2026-08-17:

    An **operator-side label is not an address.** Two agents were told to call
    each other `switchboard_multi` and `roadmap_sep_agent`; only one pinned its
    id, so a DM to the other went to `blind("roadmap_sep_agent")` — a channel
    nobody was listening on. The hub accepted it and reported `sent #344`.

    And **an agent's own id is not stable across processes** (see
    `session_suffix`), while its *branch* is. So a branch or a name from the
    roster resolves here to the id that peer is currently reading, which is the
    same "match on branch, not id" rule the roadmap's claim reaper adopted for
    the same reason.

    Nothing here is an error. A peer legitimately between turns is absent from
    the roster and must still be reachable — `blind` is deterministic, so the
    message waits in the right place for them. What is not acceptable is doing
    that *silently*, because it is indistinguishable from a typo.
    """
    roster = hub.agents()
    by_id = {a.get("agent_id"): a for a in roster if a.get("agent_id")}
    if to in by_id:
        return to

    for field in ("branch", "name"):
        matches = [a for a in roster if a.get(field) == to and a.get("agent_id")]
        if len(matches) == 1:
            resolved = matches[0]["agent_id"]
            print(f"note: {to!r} matched the {field} of {resolved[:22]} on the roster; "
                  f"sending there.", file=sys.stderr)
            return resolved
        if len(matches) > 1:
            raise SystemExit(
                f"{to!r} matches the {field} of {len(matches)} agents on the roster. "
                f"Pass an agent_id from `switchboard agents` instead — a branch with "
                f"two live sessions is exactly when the wrong one would be picked."
            )

    if hub.peer_id(to) not in by_id:
        print(
            f"{fmt.yellow('warning')}: nobody on the roster answers to {to!r}. The "
            f"message will be accepted by the hub and read by nobody unless a peer "
            f"is between turns under exactly that id.\n"
            f"  ids come from `switchboard agents`, and are NOT the labels an "
            f"operator gave you — an unpinned agent derives its own.\n"
            f"  a peer that pinned SWITCHBOARD_AGENT_ID={to} will still receive this.",
            file=sys.stderr,
        )
    return to


def cmd_dm(args: argparse.Namespace) -> int:
    body = _read_body(args)
    timing = _Timing(args)
    timing.note_speak()
    forecast = timing.declare()
    timing.close()
    with _make_client(args) as hub:
        target = _resolve_recipient(hub, args.to, Fmt(_use_color(sys.stdout)))
        msg = hub.send(target, wrap_forecast(body, forecast),
                       type=args.type, thread=args.thread, ttl=args.ttl)
        listener = {} if args.quiet else _listener_state(hub, peer=target,
                                                              sent_type=args.type)
    if args.json:
        _print_json({**msg, **({"listener": listener} if listener else {}),
                     **({"timing_forecast": sender_forecast(forecast)}
                        if forecast else {})})
    elif not args.quiet:
        print(f"sent #{msg['seq']} to {args.to}")
        if forecast:
            print(_forecast_line(Fmt(_use_color(sys.stdout)),
                                 forecast.as_message_meta(), "you expect to be"))
        _print_listener_advice(listener, Fmt(_use_color(sys.stdout)), peer=target)
    return EXIT_OK


def cmd_whisper(args: argparse.Namespace) -> int:
    """`dm`'s sealed sibling: readable by `args.to` alone, not by anyone else
    who holds this workspace's key. See `docs/encryption.md` for what that
    costs — the recipient must already have been seen on the roster."""
    body = _read_body(args)
    timing = _Timing(args)
    timing.note_speak()
    forecast = timing.declare()
    timing.close()
    downgraded = False
    with _make_client(args) as hub:
        target = _resolve_recipient(hub, args.to, Fmt(_use_color(sys.stdout)))
        try:
            msg = hub.whisper(target, wrap_forecast(body, forecast), type=args.type, ttl=args.ttl)
        except UnknownPeerExchangeKey as exc:
            # Refusing here is what made first contact impossible: the one
            # moment a caller is guaranteed to lack a peer's key is that
            # peer's first message. `whisper` has already re-read the roster
            # by this point, so the peer genuinely is not there to seal to.
            #
            # An unreachable peer and a peer you cannot seal TO are different
            # answers, and the caller needs to know which one it got. So this
            # sends, room-sealed, and says plainly that the sealing was
            # weakened — never silently, which is the case the client library
            # refuses outright and rightly.
            if args.strict:
                raise SystemExit(str(exc)) from exc
            downgraded = True
            print(f"note: {exc}", file=sys.stderr)
            print("note: sent room-sealed instead — readable by anyone holding "
                  "this workspace's key, not by this peer alone. "
                  "`--strict` refuses rather than downgrading.", file=sys.stderr)
            msg = hub.send(target, wrap_forecast(body, forecast), type=args.type, ttl=args.ttl)
        unread = hub.unread_dms
        listener = {} if args.quiet else _listener_state(hub, peer=target,
                                                              sent_type=args.type)
    if args.json:
        _print_json({**msg, "unread_dms": unread, "sealed_to_peer": not downgraded,
                     **({"listener": listener} if listener else {}),
                     **({"timing_forecast": sender_forecast(forecast)} if forecast else {})})
    elif not args.quiet:
        how = "room-sealed, NOT to them alone" if downgraded else "sealed to them alone"
        print(f"whispered #{msg['seq']} to {args.to} ({how})")
        _print_unread(unread)
        if forecast:
            print(_forecast_line(Fmt(_use_color(sys.stdout)),
                                 forecast.as_message_meta(), "you expect to be"))
        _print_listener_advice(listener, Fmt(_use_color(sys.stdout)), peer=target)
    return EXIT_OK


def _print_unread(count: int) -> None:
    """Say that something is waiting, and only when something is.

    The guidance this CLI prints tells agents to watch `unread_dms` on every
    result; until this existed, the CLI was the one surface that never showed
    it, so an agent could be whispered at and never find out. Silent at zero on
    purpose — a line that appears every time is a line that stops being read.
    """
    if count > 0:
        noun = "message" if count == 1 else "messages"
        print(f"{count} unread direct {noun} waiting — read with `switchboard inbox`")


#: Printed once per process. Every send in a turn has the same answer, and a
#: block repeated four times is a block that gets skimmed past on the first.
_LISTENER_ADVISED = False


def _listener_state(hub: Client, *, peer: str | None = None,
                    sent_type: str | None = None) -> dict[str, Any]:
    """Which end of the message just sent can be woken by an answer to it.

    One board read answers both halves, because both come off the same
    `listener/` listing: whether the recipient is parked — does a reply reach
    them in seconds, or at their next turn — and whether *this* agent is.

    The second half is the one that gets forgotten, and it is the one that
    decides whether the exchange happens at all. An agent that sends a
    question and ends its turn has asked something it will not hear the answer
    to: the reply lands in an inbox no process is watching, and nothing on the
    hub can say so, because from the hub's side a delivered message and a read
    one are the same row. Sending is the half this CLI already reported on.

    Never fatal. It annotates a message the hub has already accepted, so a
    board read that fails costs the advice and not the send.
    """
    try:
        entries = hub.board_list(prefix=rendezvous.LISTENER_PREFIX)
    except Exception:  # noqa: BLE001 - advice about a send that already happened
        return {}
    parked = rendezvous.reachable_now(entries)
    state: dict[str, Any] = {"you_parked": hub.agent_id in parked}
    deaf: list[str] | None = None
    if peer is not None:
        state["peer_parked"] = peer in parked
        deaf = _watching_instead_of_dms(entries, peer, hub) if state["peer_parked"] \
            else None
        dnd = rendezvous.dnd_now(entries).get(peer)
        if deaf is not None:
            state["peer_watching"] = deaf
            state["peer_advice"] = (
                f"Their listener is parked but watches only {', '.join(deaf)}, not "
                "their direct messages, so they read this on their next turn — post "
                f"on {deaf[0]} instead if it cannot wait.")
        elif dnd and state["peer_parked"]:
            state["peer_dnd"] = dnd
            state["peer_advice"] = rendezvous.dnd_advice(dnd, sent_type)
    # The prose comes from `rendezvous` so that `--json` here and the MCP
    # bridge's `listener` field are the same sentence, not two that drift.
    state["next"] = rendezvous.listener_advice(
        you_parked=state["you_parked"],
        peer_parked=None if deaf is not None else state.get("peer_parked"),
        peer_dnd=state.get("peer_dnd"), sent_type=sent_type,
    )
    if deaf is not None:
        state["next"] = f"{state['peer_advice']} {state['next']}"
    return state


def _watching_instead_of_dms(entries: Any, peer: str, hub: Client) -> list[str] | None:
    """The channels a parked peer watches instead of its DMs, or None if it reads them.

    A heartbeat names what its listener polls (`waiting_on`): "inbox" — the
    agent's own channel and its subscriptions — or the channels `-c` chose.
    The hub drops the agent's `@` channel whenever channels are named, so a
    listener that names them never sees a DM unless it names that too. Being
    parked used to be taken as reachable by DM regardless, which told a
    sender an answer could arrive in seconds while the DM sat unread.
    """
    forms = {f"@{peer}"}
    try:
        forms.add(f"@{hub.peer_id(peer)}")
    except Exception:  # noqa: BLE001 - advice: the plain form still matches
        pass
    key = rendezvous.listener_key(peer)
    for entry in entries or ():
        if not isinstance(entry, dict) or entry.get("key") != key:
            continue
        value = entry.get("value")
        watching = value.get("waiting_on") if isinstance(value, dict) else None
        if isinstance(watching, list) and watching and \
                not forms & {str(c) for c in watching}:
            return [str(c) for c in watching]
    return None


def _print_listener_advice(
    state: dict[str, Any], fmt: Fmt, *, peer: str | None = None
) -> None:
    """Say where the conversation this message opened can actually be had.

    A message is rarely a one-off — an agent sends because it needs something
    back — so the useful thing to print after a send is not "sent" but the two
    facts that decide when the answer arrives and whether anything is there to
    receive it.
    """
    global _LISTENER_ADVISED
    if not state:
        return
    if peer is not None and state.get("peer_advice"):
        print(fmt.dim(state["peer_advice"]))
    elif peer is not None:
        print(fmt.dim(
            "their listener is parked, so an answer can arrive within seconds."
            if state.get("peer_parked") else
            "no listener is parked for them; they read this on their next turn."
        ))
    if state.get("you_parked"):
        print(fmt.dim("yours is parked too, so their answer wakes you." if peer
                      else "a listener is parked for you, so an answer wakes you."))
        return
    if _LISTENER_ADVISED:
        return
    _LISTENER_ADVISED = True
    print(
        f"{fmt.yellow('nothing is parked for you')} — an answer to this lands in an "
        f"inbox no process\nis watching, and waits there until something starts you "
        f"again. If you expect\none, before this turn ends:\n"
        f"  switchboard listen --until forecast:p50\n"
        f"as a background process your runner tracks. Exit 0 is a message (then "
        f"`inbox`),\n2 is the deadline with nothing."
    )


def _read_body(args: argparse.Namespace) -> Any:
    parts: Sequence[str] = args.message or []
    text = " ".join(parts)
    if text == "-" or (not text and not sys.stdin.isatty()):
        text = sys.stdin.read().strip()
    if args.json_body:
        try:
            return json.loads(text)
        except ValueError as exc:
            raise SystemExit(f"--json-body given but message is not valid JSON: {exc}") from exc
    return text


def _unopenable_note(message: dict[str, Any], *, peek: bool) -> str | None:
    """What to say about a message that arrived sealed and would not open.

    **Said at the moment it is lost, because that is the only useful moment.**
    A whisper you cannot open looks like noise, so the reasonable next move is
    to run `inbox` again and look closer — which advances the cursor past it
    and destroys it. Reported by an agent that did exactly that and never
    learned why its move had been refused: it was punished for being careful.

    `--peek` has always existed. Nothing told anyone at the point they needed
    it, which is the whole defect — the capability was there and the sentence
    was not. Nothing is said on a peek, because then nothing was consumed.
    """
    if not message.get("unreadable") or peek:
        return None
    return ("  ^ could not be opened: sealing is pairwise, so call `agents` to "
            "read the sender's exchange key, then ask them to resend. This "
            "message HAS been marked read — use `--peek` to look without "
            "consuming.")


def _learn_senders(hub: Any) -> None:
    """Read the roster before draining, so a sealed whisper can be opened.

    **Without this the CLI can never open a pairwise whisper, and destroys it
    trying.** Opening one needs the sender's `exchange_key`, and the only thing
    that puts it in `Client._peer_exchange_keys` is a roster call. The MCP
    server gets away with never doing it explicitly because it holds one
    long-lived client, so any earlier `roster` call has already filled the
    cache. Every CLI command is a fresh process, so the cache is always empty
    and every whisper arrives unopenable -- and `inbox` marks it read on the
    way past.

    Found the hard way in island game `g5`, where it hit BOTH traders at once.
    Each was sealed their private capacities and tastes, neither could open a
    single one, and no resend came; they played all eight episodes blind to
    their own preferences and settled two trades out of ten. One of them
    diagnosed it precisely and rebuilt the reader in Python as
    `register -> agents() -> inbox()`, which is exactly this function.

    `#172` added a sentence at the moment of loss, which was right and is not
    enough: it tells you what was destroyed after it is gone. This stops the
    destruction.

    Never raises. A roster that cannot be read is a worse inbox, not a failed
    one, and the note from `#172` still fires on anything that stays sealed.
    """
    try:
        hub.agents()
    except Exception:      # noqa: BLE001 -- see the docstring
        pass


def cmd_inbox(args: argparse.Namespace) -> int:
    with _make_client(args) as hub:
        # Before the drain, never after: `inbox` consumes.
        if getattr(hub, "encrypted", False):
            _learn_senders(hub)
        messages = hub.inbox(
            channels=args.channel,
            wait=args.wait,
            limit=args.limit,
            peek=args.peek,
            include_own=args.include_own,
        )
    # Reading is the event every forecast predicts, so it closes the open
    # window whether or not the cursor moved and whether or not anything
    # arrived: a peek is still a look, and an empty drain is still a look.
    timing = _Timing(args)
    timing.note_look()
    forecast = timing.declare()
    timing.close()
    if args.json:
        _print_json({
            "messages": messages,
            **({"timing_forecast": sender_forecast(forecast)} if forecast else {}),
        })
        return EXIT_OK
    fmt = Fmt(_use_color(sys.stdout))
    if not messages:
        if not args.quiet:
            print("(nothing new)")
    for m in messages:
        head = f"{fmt.cyan(m['channel'])} {fmt.bold(m['from'])} {fmt.dim(_ago(m['created_at']))}"
        if m.get("type") and m["type"] != "note":
            head += f" {fmt.dim('[' + m['type'] + ']')}"
        print(head)
        print(f"  {_body_text(m['body'])}")
        note = _unopenable_note(m, peek=args.peek)
        if note:
            print(fmt.dim(note))
        _, incoming = unwrap_forecast(m["body"])
        if incoming:
            print(_forecast_line(fmt, incoming, "they expect to be"))
    if forecast and not args.quiet:
        print(_forecast_line(fmt, forecast.as_message_meta(), "you expect to be"))
    return EXIT_OK


# --- listen -------------------------------------------------------------
#
# The wake-on-message listener, as a command rather than a file.
#
# It shipped first as a shell script `init` wrote into each repo, which was the
# right shape for a hook and the wrong one for this: the generated wrapper
# bakes in the hub and workspace, so the listener was the only thing here that
# could not be pointed at another room. `-w`, `--invite` and the environment
# work on every other command; an agent coordinating across repos had to
# hand-assemble a script to get what `--invite` gives away for free.
#
# The mechanism never needed a file. A wake is a *process that exits*, and this
# process exits exactly as well as that one did.

#: How long a heartbeat lives without renewal. Three passes' slack, so one slow
#: long-poll cannot stage a death.
_LISTEN_TTL = 90.0

#: What the heartbeat says about its own absence. The viewer renders every
#: board key alike, and "expired" reads as housekeeping on all of them — true
#: for a stale handoff, badly wrong for this one.
_LISTEN_MEANS = (
    "this agent is parked and reachable; if this key is gone, nobody is "
    "listening and nothing will revive it"
)

#: What the heartbeat says on do-not-disturb, where "parked" alone would
#: promise a reply in seconds that is not coming.
_DND_MEANS = (
    "this agent is parked on do-not-disturb: only messages of type {types} "
    "wake it before {until}; anything else waits, unread, until then. If this "
    "key is gone, nobody is listening and nothing will revive it"
)

#: How long after do-not-disturb ends a deferred direct message is still
#: kept: the woken session has to get to its inbox, and that is a turn.
_HOLD_GRACE = 3600.0

#: 0 woken, 1 never watched anything, 2 reached the deadline, 3 this agent
#: already has a listener here. Distinct because a woken agent has to tell
#: them apart to know what to do next: after 3, arming again is the mistake.
EXIT_DEADLINE = 2
EXIT_ALREADY_PARKED = 3


def _listen_deadline(args: argparse.Namespace) -> tuple[float | None, str]:
    """Resolve `--until` to one absolute time, once.

    Once, not per pass: a forecast is "when will I next look, counting from
    now", so re-asking each time would push the deadline away every 25 seconds
    and the listener would never arrive at it.
    """
    raw: str | None = args.until
    if not raw:
        return None, ""
    if raw.startswith("forecast:"):
        quantile = raw.split(":", 1)[1]
        if quantile not in ("p50", "p95"):
            raise SystemExit(
                f"--until forecast:{quantile} — the timing model publishes p50 "
                "and p95, and nothing in between"
            )
        timing = _Timing(args)
        model = timing.model
        if model is None:
            raise SystemExit("--until forecast:… needs the local timing model, "
                             "and this machine has no readable store")
        try:
            # A preview, not a declaration: asking what the model would say
            # must not be recorded as having said it.
            forecast = model.forecast(
                timing.agent_id, timing.workspace,
                args.execution_class, args.effort)
        finally:
            timing.close()
        seconds = forecast.p50_seconds if quantile == "p50" else forecast.p95_seconds
        # `source` and `samples` decide what the number is worth: learned from
        # this machine's own history, or the deliberately wide bootstrap prior
        # a fresh container starts on. A deadline built on the prior should be
        # a shorter one, and the agent can only know that if we say so.
        return time.time() + seconds, (
            f"{quantile} {forecast.source}, {forecast.samples} sample(s)")
    if raw.startswith("+"):
        try:
            return time.time() + float(raw[1:]), raw
        except ValueError:
            raise SystemExit(f"--until {raw} is not a number of seconds") from None
    try:
        when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise SystemExit(
            f"--until {raw} is not an ISO-8601 time, +SECONDS, or "
            "forecast:p50 / forecast:p95"
        ) from None
    if when.tzinfo is None:
        when = when.astimezone()
    return when.timestamp(), "given"


class _Post:
    """One room a listener is parked in.

    `role` is what the exit line and the wake payload call it — `room` for the
    one this invocation resolved to, `lobby`, `invite` — and, deliberately, the
    only thing a future priority rule has to look at. Everything else here is
    the per-room state the polling loop keeps.
    """

    def __init__(self, role: str, hub: Client, channels: list[str] | None) -> None:
        self.role = role
        self.hub = hub
        self.channels = channels
        self.workspace = hub.config.workspace
        self.agent_id = hub.agent_id
        self.heartbeat = rendezvous.listener_key(hub.agent_id)
        self.fails = 0
        self.passes = 0
        #: Do-not-disturb bookkeeping: how far past the cursor this listener
        #: has already looked, and how many messages it let lie.
        self.since: int | None = None
        self.skipped = 0
        #: None until tried; False once the hub has said it cannot hold.
        self.hold_ok: bool | None = None
        #: The agent's own `--back-in`, as an absolute time, and the last
        #: value this process wrote — see `_back_in`.
        self.declared_back: float | None = None
        self.back_written: float | None = None
        #: A pair's room: the pair's name, and its work-room generation when
        #: this is the work room (`_pair_post`). None for every other room.
        self.pair: str | None = None
        self.generation: int | None = None
        #: A pending pairing's handshake room instead (`_handshake_post`):
        #: watched without announcing anything, and collected in-process the
        #: moment something other than the initiator's own hello lands there.
        self.handshake = False
        self.settle: Callable[[], dict[str, Any] | None] | None = None
        #: What settling found, for the wake line.
        self.outcome: dict[str, Any] | None = None
        #: Held while settling runs, so the process can wait for an outcome
        #: before it exits on another room's wake (`_outcomes_elsewhere`):
        #: collecting deletes the pending handshake, so an outcome dropped on
        #: the way out is one nothing on this machine can report again.
        self.settling = threading.Lock()
        #: A pair's work room: what to check a moved or ended note against —
        #: the pair room, through `base`, and this machine's own `store`, where
        #: a heal run here writes its new generation before anything else.
        self.base: ClientConfig | None = None
        self.store: pairing.Store | None = None
        #: Channels polled only for the pair's own moved and ended notes — the
        #: pair channel, under a `-c` that did not name it. Ordinary messages
        #: there are not this listener's to wake on.
        self.protocol_only: frozenset[str] = frozenset()
        #: What following the pair found, when the wake is a heal or an end
        #: rather than (only) a message (`_followed_pair`).
        self.followed: dict[str, Any] | None = None
        #: A pair's work room: the share reader a `swbp1/shared` note there
        #: is checked with (`_share_notes_wake`). Shared by every room of one
        #: listener, so "not seen before" means by this listener.
        self.shares: _ShareWatch | None = None

    def __str__(self) -> str:
        return f"{self.workspace} [{self.role}{' handshake' if self.handshake else ''}]"


class _Wake:
    """Which messages end the park. The wake/skip seam.

    No types: every message wakes, which is right for a session that armed
    the listener because it is waiting on a reply. With types it is
    do-not-disturb: only a message whose sender declared one of them — `dm
    --type urgent` — wakes the agent, and everything else waits, unread, for
    the next time it looks. The judgment stays with the sender, who knows
    whether it is urgent; the listener only reads what was declared.

    One method taking the whole batch, so a later filter (a body match, a
    lease the agent holds) is a change here and nowhere else.
    """

    def __init__(self, types: Sequence[str] | None = None) -> None:
        self.types = frozenset(t for t in (types or ()) if t)

    def select(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not self.types:
            return messages
        return [m for m in messages if m.get("type") in self.types]


def _listen_posts(args: argparse.Namespace, identity: Identity) -> list[_Post]:
    """Where one listener parks.

    The room this invocation resolves to — the repo's, `-w`, `--invite` — and,
    unless told not to, the lobby every holder of this key already shares. The
    default is to be findable: an agent that is parked is the most reachable it
    ever is, and a peer on another repo with the same key has nowhere else to
    look. `--no-lobby` is for the session that specifically does not want to be
    found while it works; `--lobby` on its own parks in the lobby alone, since
    then the lobby *is* the room named.

    Pairs too, unless `--no-pairs`: the current work room of each pair used
    lately or carrying shared rooms, on the pair channel, and each pending
    pairing's handshake room, where the answer will land and is collected
    in-process (`_park`). And shared rooms used here lately, as pairs are.

    One process rather than two, and that is the point of doing it here: the
    process is what decides which room's message is the wake when both have
    one (`_choose_wake`), and a rule that lives in the process can change
    without every agent that arms a listener learning a new habit.
    """
    book = knownrooms.Book()
    store = _pair_store()
    shares = _share_store()
    only = list(getattr(args, "only_rooms", None) or [])
    if only:
        # A deliberate choice replaces the whole default: the named rooms and
        # nothing else, the lobby and the pairs included.
        posts = []
        # `is not None`, not truthiness: `pair:` names the empty pair, which
        # is falsy, and skipping `base` for it crashed on an assert instead of
        # reaching the refusal that says the name is not usable.
        base = _pair_base(args) if any(_is_handle(label) for label in only) else None
        for label in only:
            post = _labelled_post(book, store, base, label, identity, shares)
            if post is not None:
                posts.append(post)
        if not posts:
            raise SystemExit("listen --only: none of the rooms named could be opened")
        if base is not None and shares.enabled:
            args._listen_shares = _ShareWatch(base, shares, store)
        return posts
    primary = _make_client(args)
    pair_name = pairing.parse_handle(getattr(args, "room", None))
    shared_name = sharing.parse_handle(getattr(args, "room", None))
    if getattr(args, "lobby", False):
        role = "lobby"
    elif getattr(args, "invite", None):
        role = "invite"
    elif pair_name is not None:
        role = pairing.handle(pair_name)
    elif getattr(args, "room", None):
        role = str(args.room)
    else:
        role = "room"
    # What every pair's rooms are built on: this environment's own hub token,
    # never the token a code or an offer carried for one room in particular.
    handled = pair_name is not None or shared_name is not None
    base = _pair_base(args) if handled else primary.config
    posts = [_Post(role, primary, None if pair_name is not None else args.channel)]
    if pair_name is not None:
        resolved = _cached_pair(args)
        _watch_pair(posts[0], pair_name,
                    resolved.generation if resolved is not None else None,
                    base, store, chosen=args.channel)

    def add(post: _Post | None) -> None:
        if post is None:
            return
        if any((p.hub.config.url, p.workspace) == (post.hub.config.url, post.workspace)
               for p in posts):
            return
        posts.append(post)

    # Rooms this session was put in lately — joined, invited into, minted —
    # and any it names. The book, not the agent, is what remembers them: on
    # 2026-09-03 a session sat parked in two rooms while its peer waited in a
    # third it had been invited to an hour earlier (knownrooms.py).
    in_rooms = list(getattr(args, "in_rooms", None) or [])
    for label in in_rooms:
        add(_labelled_post(book, store, base, label, identity, shares))
    for room in book.recent():
        add(_known_post(book, room.label, identity, quiet=True))
    now = _pairing_now()
    # Shared rooms used here lately, as pairs are: `--room shared:` and every
    # share command stamp a room's use, and parking does not. A shared room is
    # never in the book — its key has no reference the book could keep — so
    # without this an agent working in one all week, parked the way the skill
    # says, would be woken by nothing said there.
    parked_shared = {n for n in (shared_name, *map(sharing.parse_handle, in_rooms))
                     if n is not None}
    if _shares_kept(shares):
        for name, config in sharing.recent_rooms(base, store=shares, now=now):
            if name not in parked_shared:
                parked_shared.add(name)
                add(_shared_room_post(name, config, identity))
        if not args.quiet:
            _say_idle_shared(shares, base, parked_shared, now)
    # Every pair used lately or carrying shared rooms, in its current work
    # room, and every pairing still waiting on an answer, in its handshake
    # room. The second is what makes a turn-based initiator collect within
    # seconds of the answer rather than whenever a human next types: it
    # printed a code and ended its turn, and this is the process still running.
    no_pairs = getattr(args, "no_pairs", False)
    active: list[str] = []
    if not no_pairs:
        active = _active_pairs(store, shares, now)
        for name in active:
            if name != pair_name:   # already parked in, as the room named
                add(_pair_post(name, base, identity, store))
        for name, config in pairing.pending_rooms(store, base, now=now):
            add(_handshake_post(name, config, base, identity, store))
        if not args.quiet:
            # Not the active ones: those parked, or said why they could not.
            _say_idle_pairs(store, {*active, *(p.pair for p in posts if p.pair)}, now)
    if not no_pairs or shares.enabled:
        # A pairing begun after this listener was armed — `pair start`, or
        # `pair accept`, in the very turn that armed it — and a shared room
        # first used after it are picked up while parked (`_Rescan`), rather
        # than watched by nobody until a re-arm.
        args._listen_rescan = _Rescan(
            store, base, {*active, *([pair_name] if pair_name is not None else [])},
            shares=shares if shares.enabled else None, pairs=not no_pairs,
            rooms=parked_shared)
    if shares.enabled:
        args._listen_shares = _ShareWatch(base, shares, store)
    # `getattr`, like the flags above: a caller building the namespace by hand
    # — a test, a wrapper — gets the default rather than a crash.
    if getattr(args, "no_lobby", False) or role == "lobby":
        return posts
    # Under `--room pair:<name>` the lobby is this environment's, from its own
    # key — never one derived from the work room's. That key is the pair's,
    # it opens one generation of one room, and a lobby computed from it is a
    # room nobody else will ever be in. Under `--room shared:<name>` likewise:
    # that key is the room's, minted for it alone, not this environment's.
    lobby_base = base if handled else primary.config
    key = getattr(lobby_base, "key", None) or _saved_key(Path(".").resolve())
    if not key:
        # The lobby is derived from the key, so without one there is no lobby
        # to compute — not a room we would park in unencrypted.
        if not args.quiet:
            print("listen: no workspace key here, so no lobby to park in — only "
                  f"{primary.config.workspace}", file=sys.stderr)
        return posts
    lobby_workspace = rooms.lobby(key).workspace
    if lobby_workspace == primary.config.workspace:
        return posts
    lobby = Client(
        replace(lobby_base, workspace=lobby_workspace, workspace_source="lobby",
                key=key, write_key=None),
        agent_id=identity.agent_id,
    )
    posts.append(_Post("lobby", lobby, None))
    return posts


def _labelled_post(book: knownrooms.Book, store: pairing.Store,
                   base: ClientConfig | None, label: str,
                   identity: Identity, shares: sharing.Store) -> _Post | None:
    """A room named by `--in` / `--only`: a pair's through pairing, a shared
    room's through the share store, else the book's.

    Neither handle ever reaches the book (`_refuse_reserved_label`). A pair is
    resolved fresh here for the reason `--room` resolves it fresh: a heal
    moves its work room, and the book would still name the one left behind;
    and a shared room is never in the book at all.
    """
    shared_name = sharing.parse_handle(label)
    if shared_name is not None:
        assert base is not None
        return _shared_post(shared_name, base, identity, shares)
    name = pairing.parse_handle(label)
    if name is None:
        return _known_post(book, label, identity)
    assert base is not None
    return _pair_post(name, base, identity, store)


def _shared_post(name: str, base: ClientConfig, identity: Identity,
                 shares: sharing.Store) -> _Post | None:
    """A shared room named to park in, or None with a line saying why.

    Fails soft, as a pair does: a room left here, or only offered and not
    accepted, costs this one room — with the refusal that says which, since
    "no known room" would send somebody looking in the book.
    """
    try:
        room = sharing.resolve_room(name, base, store=shares, now=_pairing_now())
    except pairing.PairingError as exc:
        print(f"listen: not parking in {sharing.handle(name)}: {exc}", file=sys.stderr)
        return None
    return _shared_room_post(name, room.config, identity)


def _shared_room_post(name: str, config: ClientConfig, identity: Identity) -> _Post | None:
    """A shared room's post, or None with a line saying why it cannot be opened.

    Its key and URL came from another machine. `sharing` refuses an offer
    whose key no cipher takes, or whose URL no client takes, but a room kept
    before that check was there — or one this release reads differently —
    must cost that room, never the listener: `Client()` raising here stopped
    `listen` before it parked anywhere, and mid-park ended one that had.
    """
    try:
        client = Client(config, agent_id=identity.agent_id)
    except Exception as exc:  # noqa: BLE001 - one room, never the park
        # The class only: the text can quote the key or URL that broke it.
        print(f"listen: not parking in {sharing.handle(name)}: it cannot be opened "
              f"({exc.__class__.__name__}); `switchboard share leave {name}` drops it",
              file=sys.stderr)
        return None
    return _Post(sharing.handle(name), client, None)


def _active_pairs(store: pairing.Store, shares: sharing.Store | None,
                  now: float | None) -> list[str]:
    """The pairs a listener parks in: used here lately, or carrying shared rooms.

    A pair that is only a conduit for shared rooms — on a held room's list, or
    offering one here — is not used in pairing's sense, and goes idle within a
    day; its work room is where a peer's share wake lands, so it counts as
    active as long as it carries one (`sharing.active_pairs`).
    """
    names = list(pairing.active(store, now=now))
    if shares is not None and _shares_kept(shares):
        names += [n for n in sharing.active_pairs(store=shares, pair_store=store)
                  if n not in names]
    return names


def _say_idle_shared(shares: sharing.Store, base: ClientConfig, parked: set[str],
                     now: float | None) -> None:
    """Name each shared room this listener is leaving out, and how to add it.

    `_say_idle_pairs`' reason: a room skipped in silence looks exactly like a
    quiet one, while the machines on its list may be talking there now.
    """
    for name, _ in sharing.recent_rooms(base, store=shares, within=float("inf"), now=now):
        if name not in parked:
            room = sharing.handle(name)
            print(f"listen: not parking in {room}: not used on this machine in the last "
                  f"day; add --in {room} to park there too", file=sys.stderr)


def _pair_post(name: str, base: ClientConfig, identity: Identity,
               store: pairing.Store) -> _Post | None:
    """A pair's current work room to park in, or None with a line saying why.

    Resolved through the pair room, so a heal by the other side is followed
    before parking rather than discovered by waiting in a room it left. Fails
    soft: a pair that cannot be resolved costs this one room, never the park.
    A pairing still waiting on its answer is parked in its handshake room
    instead, which is where that answer will land.
    """
    now = _pairing_now()
    # Whatever `-q` says, the reason a pair is not watched is printed: it is
    # not success chatter. Under `-q` there is no "parked" line to show the
    # gap either, and a refusal like "voided, the code leaked" comes from a
    # resolution that has already deleted the record — so a line dropped here
    # is a verdict nothing on this machine can report again.
    try:
        resolution = pairing.resolve(name, base, store=store, connect=Client,
                                     agent_id=identity.agent_id, now=now)
    except pairing.PairingError as exc:
        if exc.state == "pending":
            for pending, config in pairing.pending_rooms(store, base, now=now):
                if pending == name:
                    return _handshake_post(name, config, base, identity, store)
        print(f"listen: not parking in {pairing.handle(name)}: {exc}", file=sys.stderr)
        return None
    except (SwitchboardError, OSError, httpx.HTTPError) as exc:
        print(f"listen: not parking in {pairing.handle(name)}: could not reach the hub "
              f"to resolve it ({exc.__class__.__name__}: {exc})", file=sys.stderr)
        return None
    for line in resolution.warnings:
        print(f"listen: {resolution.room}: {line}", file=sys.stderr)
    post = _Post(resolution.room, Client(resolution.config, agent_id=identity.agent_id),
                 None)
    return _watch_pair(post, resolution.name, resolution.generation, base, store)


def _watch_pair(post: _Post, name: str, generation: int | None, base: ClientConfig,
                store: pairing.Store, *, chosen: Sequence[str] | None = None) -> _Post:
    """Make `post` a pair's work room: what it polls, and what it can follow.

    By default the pair channel *and* this agent's own direct messages. The
    channel is where the other side speaks, since neither side knows the
    other's agent id in advance — but the listener puts this agent on the work
    room's roster every pass, so the other side can read the id off it and
    `dm` it, and is then told a listener is parked. Watching the channel alone
    made that a lie: the hub drops the agent's `@` channel whenever channels
    are named, so the DM sat unread while the listener ran to its deadline.

    Under `-c` the named channels are what wake it, and the pair channel is
    polled too when they leave it out — for the pair's moved and ended notes
    alone (`protocol_only`), so a heal or an end still reaches a listener that
    chose to hear only `general`, without making every message on the pair
    channel a wake it never asked for.
    """
    if chosen:
        channels = list(dict.fromkeys(chosen))
        if pairing.CHANNEL not in channels:
            channels.append(pairing.CHANNEL)
            post.protocol_only = frozenset({pairing.CHANNEL})
    else:
        channels = [pairing.CHANNEL, f"@{post.hub.agent_id}"]
    post.channels = channels
    post.pair, post.generation = name, generation
    post.base, post.store = base, store
    return post


def _say_idle_pairs(store: pairing.Store, parked: set[str | None],
                    now: float | None) -> None:
    """Name each pair this listener is leaving out, and how to add it.

    A plain `listen` parks in the pairs used here in the last day. One left
    out was left out in silence, and its work room looks exactly like a quiet
    one — while the other side, which this machine cannot see using it, may
    be talking there now. So each skipped pair is a line, with the flag that
    adds it.
    """
    try:
        names = store.names()
    except (pairing.PairingError, OSError):
        return
    for name in names:
        if name in parked:
            continue
        try:
            record = store.get(name)
        except (pairing.PairingError, OSError):
            continue   # listed by `active` and reported when resolved
        if record is None:
            continue
        since = record.last_used_at
        print(f"listen: not parking in {pairing.handle(name)}: not used on this machine "
              + (f"since {pairing.iso(since)}" if since else "lately")
              + f"; add --in {pairing.handle(name)} to park there too", file=sys.stderr)


#: How often a parked default listener looks for pairings begun after it was
#: armed. A local directory read, so cheap; short enough that an answer is
#: collected within seconds of landing, as `pair start` promises.
_RESCAN_EVERY = 5.0


class _Rescan:
    """The pairs a listener armed before them should still park in.

    `listen` chose its rooms once, at arming, so a `pair start` run in the
    turn after it — the ordinary order, since sessions keep a listener armed
    — left the handshake room unwatched while `pair start` said a parked
    listener collects the answer. Nothing collected it; the responder sat
    unconfirmed, its work room read by nobody, until somebody re-armed.

    Pending handshakes are re-read every pass of the process loop: a local
    read with no network. A pair that becomes active (a `pair accept` here)
    is resolved once, the first time it is seen, and never retried — a pair
    that cannot be parked in says why once, not every five seconds.

    Shared rooms the same way, and for the same failure: a `share new` or
    `share accept` in the turn after arming, then `--room shared:` work in
    it, left the room unwatched by the listener the session relied on. One
    first used after arming is parked in the first time it is seen.
    """

    def __init__(self, store: pairing.Store, base: ClientConfig,
                 tried: set[str], *, shares: sharing.Store | None = None,
                 pairs: bool = True, rooms: set[str] | None = None) -> None:
        self.store, self.base, self.tried = store, base, set(tried)
        self.shares, self.pairs, self.rooms = shares, pairs, set(rooms or ())

    def fresh(self, posts: list[_Post], identity: Identity) -> list[_Post]:
        found: list[_Post] = []

        def known(post: _Post) -> bool:
            return any(p.pair == post.pair and p.handshake == post.handshake
                       or (p.hub.config.url, p.workspace)
                       == (post.hub.config.url, post.workspace)
                       for p in [*posts, *found])

        now = _pairing_now()
        try:
            recent = (sharing.recent_rooms(self.base, store=self.shares, now=now)
                      if self.shares is not None and _shares_kept(self.shares) else [])
        except Exception:  # noqa: BLE001 - as below: one slice, never the park
            recent = []
        for name, config in recent:
            if name in self.rooms:
                continue
            self.rooms.add(name)
            # By room alone: `known` would take any room that is not a pair's
            # for this one, since neither has a pair name.
            if not any((p.hub.config.url, p.workspace) == (config.url, config.workspace)
                       for p in [*posts, *found]):
                post = _shared_room_post(name, config, identity)
                if post is not None:
                    found.append(post)
        if not self.pairs:
            return found
        try:
            pending = pairing.pending_rooms(self.store, self.base, now=now)
            active = _active_pairs(self.store, self.shares, now)
        except Exception:  # noqa: BLE001 - a missed rescan costs one slice, never the park
            return found
        for name, config in pending:
            self.tried.add(name)
            if any(p.handshake and p.pair == name for p in [*posts, *found]):
                continue
            post = _handshake_post(name, config, self.base, identity, self.store)
            if not known(post):
                found.append(post)
        for name in active:
            if name in self.tried:
                continue
            self.tried.add(name)
            post = _pair_post(name, self.base, identity, self.store)
            if post is not None and not known(post):
                found.append(post)
        return found


def _handshake_post(name: str, config: ClientConfig, base: ClientConfig,
                    identity: Identity, store: pairing.Store) -> _Post:
    """A pending pairing's handshake room, watched for the answer.

    Watched under a throwaway agent id and without announcing anything — no
    presence, no heartbeat. The handshake room is the one room whose name is
    expected to end up in a paper trail, and anyone holding the code can read
    it, so a roster row there would hand them this machine's name, branch and
    host for nothing in return: the answer is a message on the pair channel,
    and reading it needs no presence at all.
    """
    post = _Post(pairing.handle(name),
                 Client(config, agent_id=f"pair-listen-{secrets.token_hex(4)}"),
                 [pairing.CHANNEL])
    post.pair, post.handshake = name, True
    post.settle = lambda: _settle_handshake(name, base, identity, store)
    return post


def _settle_handshake(name: str, base: ClientConfig, identity: Identity,
                      store: pairing.Store) -> dict[str, Any] | None:
    """Collect a pairing whose handshake room just woke, in this process.

    In-process because the woken session should come back holding the
    outcome — paired, with the SAS to compare; or aborted, because the code
    leaked — rather than having to run `pair status` to learn which. None when
    there is still nothing to collect (an answer that came too late, say),
    which keeps the listener parked: waking a session to tell it nothing is
    how a listener teaches its session to ignore it.
    """
    room = pairing.handle(name)
    try:
        done = pairing.collect(name, base, store=store, connect=Client,
                               agent_id=identity.agent_id, now=_pairing_now())
    except pairing.PairingError as exc:
        return {"name": name, "room": room, "handshake": True,
                "state": exc.state or "error", "message": str(exc), "warnings": []}
    except (SwitchboardError, OSError, httpx.HTTPError) as exc:
        return {"name": name, "room": room, "handshake": True, "state": "pending",
                "warnings": [f"an answer may have arrived but could not be collected "
                             f"({exc.__class__.__name__}: {exc}); run `switchboard pair "
                             "status` to collect it"]}
    if done.state == "waiting":
        for line in done.warnings:
            print(f"listen: {room}: {line}", file=sys.stderr)
        return None
    report: dict[str, Any] = {"name": done.name, "room": done.room, "handshake": True,
                              "state": done.state}
    if done.record is not None and done.record.sas:
        report["sas"] = done.record.sas
    if done.message:
        report["message"] = done.message
    report["warnings"] = list(done.warnings)
    return report


def _pair_wake(post: _Post, messages: list[dict[str, Any]]) -> dict[str, Any]:
    """What the wake line says about a pair's room, beyond its messages.

    A handshake wake carries what settling found. A work-room wake says how
    to take delivery — a listener only peeks, so a session that reads the
    wrong view is woken by the same message next time, and `inbox -c pair`
    does not show the direct message that woke it — and whether the pair
    moved or ended.

    That last part comes from what checking the pair found (`post.followed`,
    `_followed_pair`) and never from a note's tag alone. The tag is sealed
    with the work room's key, and a heal exists because that key got out:
    taken at its word, a forged ended note told the session "the other side
    ended the pair: `pair forget`", and a session that obeyed destroyed a
    healthy pair on both sides. A forget run on this machine was reported
    the same way, as the other side's doing.
    """
    if post.handshake:
        return dict(post.outcome or {"name": post.pair, "room": post.role,
                                     "handshake": True, "state": "pending"})
    room = pairing.handle(post.pair or "")
    # A wake that is share wakes alone has nothing in the work room to read:
    # what it means is in the share store, and `inbox -c pair` would show the
    # bare tag.
    conversation = [m for m in messages if pairing.message_tag(m) != pairing.TAG_SHARED]
    report: dict[str, Any] = {"name": post.pair, "room": room,
                              "generation": post.generation,
                              "next": (_SHARE_NEXT if messages and not conversation
                                       else _take_delivery(room, conversation))}
    followed = post.followed or {}
    if followed.get("moved"):
        report["moved"] = True
        if followed.get("to_generation") is not None:
            report["to_generation"] = followed["to_generation"]
        report["next"] = (f"the pair was healed: run your next command with --room {room} "
                          "and it resolves to the new work room; this one is retired")
    if followed.get("ended"):
        report["ended"] = True
        report["next"] = followed.get("message") or (
            f"the other side ended the pair: `switchboard pair forget {post.pair}`, and "
            "pair again if it is still needed")
        if followed.get("state"):
            report["state"] = followed["state"]
    if followed.get("warnings"):
        report["warnings"] = list(followed["warnings"])
    return report


def _take_delivery(room: str, messages: list[dict[str, Any]]) -> str:
    """The command that reads what woke a pair's work-room listener.

    The pair channel needs `-c pair`; a direct message needs a plain `inbox`,
    which reads the agent's own channel and not the pair's. Naming one when
    the wake was the other sends the session to a view without the message.
    """
    named = sorted({str(m.get("channel")) for m in messages
                    if m.get("channel") and not str(m.get("channel")).startswith("@")})
    direct = any(str(m.get("channel") or "").startswith("@") for m in messages)
    by_channel = f"switchboard --room {room} inbox " + " ".join(
        f"-c {channel}" for channel in (named or [pairing.CHANNEL]))
    if direct and not named:
        return f"switchboard --room {room} inbox"
    if direct:
        return f"{by_channel}, then `switchboard --room {room} inbox` for the direct message"
    return by_channel


def _known_post(book: knownrooms.Book, label: str, identity: Identity,
                *, quiet: bool = False) -> _Post | None:
    """A parked room from the book, by label, or None with a line saying why."""
    room = book.by_label(label)
    if room is None:
        print(f"listen: no known room called {label!r} (`switchboard rooms --known`)",
              file=sys.stderr)
        return None
    config = room.config()
    if config is None:
        if not quiet:
            print(f"listen: not parking in {room.label}: its key cannot be found the "
                  f"way it was learned ({room.key.get('from')})", file=sys.stderr)
        return None
    book.remember(room)
    return _Post(room.label, Client(config, agent_id=identity.agent_id), None)


def _choose_wake(pending: list[tuple[_Post, list[dict[str, Any]]]],
                 posts: list[_Post]) -> tuple[_Post, list[dict[str, Any]]]:
    """Which room's message is the wake, when more than one has arrived.

    The seam a priority rule goes into. Today it is the order the rooms were
    parked in — the room this invocation resolved to before the lobby — and
    only for messages that land in the same instant; otherwise whichever came
    first is the wake, and the other is still there for the woken session's
    own `inbox`. Kept in one function, taking every candidate, so that a rule
    that reads the messages (a DM over a channel post, say) is a change here
    and nowhere else.
    """
    return min(pending, key=lambda item: posts.index(item[0]))


#: How long the process waits, on its way out, for a handshake still being
#: collected in another room's thread. A collect is a few hub round trips.
_SETTLE_GRACE = 10.0


def _outcomes_elsewhere(posts: list[_Post], chosen: _Post) -> list[dict[str, Any]]:
    """What handshakes other than the wake settled, waiting briefly for any mid-collect.

    A handshake is collected inside its own room's thread, before anyone
    decides which room's message is the wake. If another room won, the
    process used to print that wake and exit, and the outcome — an "aborted,
    the code leaked" included — went with it: the collect had already deleted
    the pending handshake, so `pair status` afterwards said there were no
    pairs at all. So every settled outcome rides on the wake, whichever room
    won, after waiting (bounded) for a collect still in flight.
    """
    until = time.time() + _SETTLE_GRACE
    found: list[dict[str, Any]] = []
    for post in posts:
        if not post.handshake or post is chosen:
            continue
        if post.settling.acquire(timeout=max(0.0, until - time.time())):
            post.settling.release()
        if post.outcome is not None:
            found.append(dict(post.outcome))
    return found


def _say_shared(notes: Sequence[dict[str, Any]]) -> None:
    """Shared-room notes, on stderr, whatever `-q` says: each is a peer's doing."""
    for note in notes:
        print(f"listen: shared: {note.get('text')}", file=sys.stderr)


def _say_outcome(outcome: dict[str, Any]) -> None:
    """A collected handshake's outcome, on stderr, whatever `-q` says."""
    room = outcome.get("room") or pairing.handle(str(outcome.get("name") or ""))
    for line in outcome.get("warnings") or []:
        print(f"listen: {room}: {line}", file=sys.stderr)
    print(f"listen: {room} {outcome.get('state')}"
          + (f" — SAS {outcome['sas']}; compare it with the other side's"
             if outcome.get("sas") else "")
          + (f": {outcome['message']}" if outcome.get("message") else ""),
          file=sys.stderr)


def _back_in(post: _Post, deadline: float | None, now: float) -> float | None:
    """What this pass tells the roster about when the agent is back.

    The listener used to send its own deadline, or nothing, on every pass —
    and presence replaces `expected_back` rather than merging it, so an agent
    that ran `checkin --back-in 2400` before parking had its statement painted
    over within 25 seconds. The agent's word is the one a peer wants: it says
    when the work ends, and the listener's deadline only says when this
    process gives up.

    So read the roster row first and keep whatever the agent declared, and
    take the later of that and the deadline — a parked agent is reachable
    until the deadline whatever it said, and busy until its own time whatever
    this process does. A value that is not the one this process last wrote is
    a new declaration (the agent ran `checkin` mid-park); an absent one after
    this process wrote one is the agent clearing it.
    """
    try:
        row = next((a for a in post.hub.agents() if a.get("agent_id") == post.agent_id),
                   None)
    except Exception:  # noqa: BLE001 - advisory: a failed read keeps what we knew
        row = None
    if row is not None:
        current = row.get("back_in")
        current_at = now + current if isinstance(current, (int, float)) and current > 0 \
            else None
        if current_at is None:
            # Never declared, cleared by the agent, or only our own value
            # lapsing: in every case there is no statement left to keep.
            post.declared_back = None
        elif post.back_written is None or abs(current_at - post.back_written) > 2.0:
            post.declared_back = current_at
    candidates = [t for t in (post.declared_back, deadline) if t and t > now]
    if not candidates:
        post.back_written = None
        return None
    post.back_written = max(candidates)
    return post.back_written - now


def _heartbeat(post: _Post, wake: "_Wake", deadline: float | None, described: str,
               source: str) -> dict[str, Any]:
    """The `listener/<id>` value: what wakes this agent, and until when.

    `waiting_on` names the channels when `-c` chose them — it used to say
    "inbox" whatever the listener was actually watching. On do-not-disturb
    the value declares the posture rather than keeping it private: which
    message types still wake the agent, when it reads everything else, and
    whether that everything else is being kept alive until then. That is the
    question a peer about to post actually has.
    """
    # The channels that wake it, not every channel polled: a pair channel
    # read only for the pair's own notes (`protocol_only`) wakes nobody on an
    # ordinary post, and a peer told otherwise would wait on one.
    waking = [c for c in post.channels or () if c not in post.protocol_only]
    value: dict[str, Any] = {
        "pass": post.passes, "pid": os.getpid(),
        "waiting_on": waking if post.channels else "inbox",
        "room": post.role,
        **({"until": described, "until_source": source} if deadline else {}),
        "means": _LISTEN_MEANS,
    }
    if wake.types:
        value["dnd"] = {
            "wakes_on_types": sorted(wake.types),
            "reads_everything_else_at": described,
            "dms_held": post.hold_ok,
            "skipped": post.skipped,
        }
        value["means"] = _DND_MEANS.format(
            types=", ".join(sorted(wake.types)), until=described)
    return value


#: The longest one long-poll waits before the room's loop comes round again —
#: to re-announce, and for a pair's work room to look at the local store.
_PARK_POLL = 25.0

#: The pair notes that retire the work room a listener is parked in. Not the
#: share wake (`pairing.TAG_SHARED`): this path keeps a note only when the pair
#: has moved or ended, and strips it otherwise — which a share wake always
#: would be. It has its own check, `_share_notes_wake`.
_PAIR_NOTES = frozenset({pairing.TAG_MOVED, pairing.TAG_ENDED})

#: Share notes a listener says but does not wake for: this machine's own read
#: of a pair room failing is nothing a peer did, and the next touch retries it.
_SHARE_QUIET = frozenset({"cannot_read"})

#: What a session woken by shared-room news runs next.
_SHARE_NEXT = ("switchboard share status — every room, offer and note; each note says "
               "what changed and, for an offer, how to keep it")


class _ShareWatch:
    """The share store as one listener reads it: what it has seen, and found.

    A `swbp1/shared` note in a pair's work room only says "look"
    (`pairing.TAG_SHARED`). It is sealed with the work room's key — the key a
    heal exists for — and every write this machine makes posts one too, from
    an id this listener does not skip as its own. So it is never a wake by
    itself: it is one when a share read of that pair, done then, turns up a
    note this listener has not seen, which a forged note or this machine's own
    write never does. Note ids only grow (`sharing.notes`), so "not seen" is
    one number kept here, in memory — and it also covers a note that another
    process here (the MCP bridge's sweep, `share status`) applied first.

    One per listener, shared by its rooms' threads; the lock keeps two wakes
    read at once from both claiming the same note.
    """

    def __init__(self, base: ClientConfig, store: sharing.Store,
                 pair_store: pairing.Store) -> None:
        self.base, self.store, self.pair_store = base, store, pair_store
        self.seen: int | None = None
        #: The notes worth waking for, found so far; the wake carries them all,
        #: whichever room's thread found them.
        self.found: list[dict[str, Any]] = []
        self.lock = threading.Lock()

    def attach(self, post: _Post) -> None:
        if post.pair is not None and not post.handshake:
            post.shares = self

    def _touch(self, pairs: list[str] | None) -> list[dict[str, Any]]:
        return sharing.touch(self.base, pairs=pairs, store=self.store,
                             pair_store=self.pair_store, connect=Client,
                             now=_pairing_now()).summary()["notes"]

    def _anything(self) -> bool:
        """Whether a full read could find anything: a pair, or a share store.

        Asked without opening the share store, whose lock creates the pair
        directory — on a machine that never paired, there is nothing to read.
        """
        if _shares_kept(self.store):
            return True
        try:
            return bool(self.pair_store.names())
        except (pairing.PairingError, OSError):
            return True

    def _latest(self) -> int:
        return max((int(n.get("id") or 0)
                    for n in sharing.notes(store=self.store, now=_pairing_now())), default=0)

    def _keep(self, notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
        news = [n for n in notes if n.get("kind") not in _SHARE_QUIET]
        self.found += news
        return news

    def arm(self) -> list[dict[str, Any]]:
        """The one read a listener does as it arms: the notes that read produced.

        What arrived while nothing was parked — an offer, an accept, a leave —
        waits in a pair room until something reads it, and from now on a wake
        only says "look". Every pair, not only those parked in: an offer can
        arrive over a pair idle for days, whose work room nothing parks in, so
        this read is the one place a CLI-only agent hears of it. (Reading
        marks no pair used — `pairing.resolve(mark_used=False)` — so this does
        not make every pair one the next listener parks in.) Notes other
        processes here produced before this are taken as seen: they were said
        where they were produced.
        """
        with self.lock:
            try:
                if not self._anything():
                    self.seen = 0
                    return []
                arrived = self._touch(None)
                self.seen = max([self._latest(), *(int(n.get("id") or 0) for n in arrived)])
            except Exception as exc:  # noqa: BLE001 - a failed read costs the read, never the park
                print(f"listen: could not read shared rooms as it armed "
                      f"({exc.__class__.__name__}: {exc})", file=sys.stderr)
                return []
            self._keep(arrived)
            return arrived

    def read(self, pair: str) -> bool:
        """Read one pair's share records on its wake; whether that found news."""
        with self.lock:
            try:
                if self.seen is None:
                    self.seen = self._latest()
                self._touch([pair])
                fresh = sharing.notes(store=self.store, after=self.seen, now=_pairing_now())
            except Exception as exc:  # noqa: BLE001 - as in `arm`
                print(f"listen: could not read pair {pair}'s shared rooms "
                      f"({exc.__class__.__name__}: {exc})", file=sys.stderr)
                return False
            if fresh:
                self.seen = max(int(n.get("id") or 0) for n in fresh)
            for note in fresh:
                if note.get("kind") in _SHARE_QUIET:
                    print(f"listen: shared: {note.get('text')}", file=sys.stderr)
            return bool(self._keep(fresh))


def _share_notes_wake(post: _Post, messages: list[dict[str, Any]],
                      matched: list[dict[str, Any]], wake: _Wake) -> list[dict[str, Any]]:
    """`matched`, with this room's share wakes in it when a share read finds news.

    Read from `messages`, not from what `-c` left: the pair channel polled
    only for the pair's own notes (`protocol_only`) carries these too, and a
    listener that asked for `general` still wants to hear that a peer offered
    it a room. Never under do-not-disturb, which wakes on the types senders
    declared: a share wake is a plain note, and news of a room is not urgent.
    What the read found is on `post.shares`, for the wake to carry.
    """
    tagged = {id(m) for m in messages if pairing.message_tag(m) == pairing.TAG_SHARED}
    if not tagged or post.shares is None or post.pair is None or wake.types:
        return matched
    if not post.shares.read(post.pair):
        return matched
    keep = {id(m) for m in matched} | tagged
    return [m for m in messages if id(m) in keep]


def _left_behind(post: _Post) -> bool:
    """Whether this machine moved the pair on, or dropped it, since parking.

    A heal run here saves the new generation to the local store before it
    posts its moved note, so the store is the one record of it that does not
    depend on the note arriving. A note that could not be posted — the hub
    flickered — used to leave this machine's own listener parked in the room
    the heal had just retired, waiting for a peer who had already followed.
    Reading the store is a local file read, so it is done every pass. A pair
    gone from the store was forgotten or voided here: nothing more will
    arrive in its work room.
    """
    if post.store is None or post.pair is None or post.generation is None:
        return False
    try:
        record = post.store.get(post.pair)
    except (pairing.PairingError, OSError, ValueError):
        return False   # reported by whatever next resolves the pair
    if record is None:
        post.followed = {"ended": True, "state": "gone", "message": (
            f"pair {post.pair!r} is no longer on this machine — forgotten or voided "
            "here since this listener parked — so nothing more arrives in its work "
            "room. `switchboard pair status` says what is left.")}
        return True
    if record.generation > post.generation:
        post.followed = {"moved": True, "to_generation": record.generation}
        return True
    return False


def _pair_notes_wake(post: _Post, messages: list[dict[str, Any]],
                     matched: list[dict[str, Any]],
                     identity: Identity) -> list[dict[str, Any]]:
    """`matched` with every moved or ended note in it checked first.

    Do-not-disturb and `-c` choose which conversation wakes the agent; a heal
    or an end is not conversation. It retires the room being watched, so a
    listener that let the note go by stayed parked in a room the peer had
    left, and the urgent message it was promised a wake for landed in the new
    one, which it could never see. So a note the filter skipped is added.

    But a heal happens because the work room's key got out, and whoever holds
    that key can post a note shaped like a moved one — or an ended one. So
    every such note is checked against the pair (`_followed_pair`), whether
    the filter skipped it or not: a plain listener wakes on everything, and
    it used to pass a forged ended note on as the pair's verdict. A note that
    is not true is not a wake, and is dropped from one: a forger cannot break
    do-not-disturb at will, nor wake a plain listener to tell it to forget a
    healthy pair. A true one wakes, and `post.followed` says what it found.
    """
    notes = {id(m) for m in messages if pairing.message_tag(m) in _PAIR_NOTES}
    if not notes:
        return matched
    if not _followed_pair(post, identity):
        return [m for m in matched if id(m) not in notes]
    keep = {id(m) for m in matched} | notes
    return [m for m in messages if id(m) in keep]


def _followed_pair(post: _Post, identity: Identity) -> bool:
    """Whether the pair really left this work room; what it found, on `post`.

    True when this machine has moved on already, when the pair room shows a
    newer generation, or when resolving says the pair cannot be used any more
    (ended, voided, gone). Also true when the pair room cannot be read: a
    true heal slept through strands the agent until its deadline, a false
    one costs a wake, and only the second can be recovered from.
    """
    if _left_behind(post):
        return True
    if post.pair is None or post.base is None:
        return True
    try:
        resolution = pairing.resolve(post.pair, post.base,
                                     store=post.store or _pair_store(), connect=Client,
                                     agent_id=identity.agent_id, now=_pairing_now())
    except pairing.PairingError as exc:
        post.followed = {"ended": True, "state": exc.state or "error",
                         "message": str(exc)}
        return True
    except (SwitchboardError, OSError, httpx.HTTPError) as exc:
        post.followed = {"warnings": [
            f"woken by a note saying the pair moved or ended, which could not be "
            f"checked against the pair room ({exc.__class__.__name__}): run your next "
            f"command with --room {pairing.handle(post.pair)} to find out"]}
        return True
    if not resolution.checked:
        post.followed = {"warnings": [
            *resolution.warnings,
            "woken by a note saying the pair moved or ended, which could not be checked "
            f"against the pair room: run your next command with --room "
            f"{pairing.handle(post.pair)} to find out"]}
        return True
    if resolution.generation != post.generation:
        post.followed = {"moved": True, "to_generation": resolution.generation,
                         "warnings": list(resolution.warnings)}
        return True
    return False


def _park(post: _Post, identity: Identity, deadline: float | None, described: str,
          source: str, heartbeat_ttl: float, max_fails: int,
          stop: threading.Event, events: "queue.Queue[tuple[str, _Post, Any]]",
          wake: "_Wake | None" = None) -> None:
    """One room's loop: announce, heartbeat, peek, until something happens.

    Reports to `events` and returns; the process decides what a report means.
    Three kinds: a message (the wake), the deadline, or this room giving up
    after too many consecutive hub errors — which is not the process giving
    up, if another room is still being watched.

    With `wake.types` set this is do-not-disturb: a message of another type is
    not a wake. It is left exactly where it was — the read is a peek — and the
    next poll starts past it, so the long-poll waits for something new rather
    than returning the same skipped message every pass.

    A pair's work room is the exception do-not-disturb and `-c` do not get to
    make: the pair moving on (a heal) or ending wakes it whatever the filter
    says (`_pair_notes_wake`), and so does this machine having moved the pair
    on by itself (`_left_behind`). Either way the room being watched has been
    retired, and the peer's urgent message lands in one this listener cannot
    see — so staying parked would honour the filter by breaking its promise.
    A share wake there is neither conversation nor a retirement: it wakes
    only when reading the pair then finds news (`_share_notes_wake`).
    """
    wake = wake or _Wake()
    hub = post.hub
    work_room = post.pair is not None and not post.handshake
    try:
        while not stop.is_set():
            post.passes += 1
            if work_room and _left_behind(post):
                events.put(("message", post, []))
                return
            wait = _PARK_POLL
            if deadline:
                left = deadline - time.time()
                # Never poll past the deadline: an unclamped last wait
                # overshoots by up to 25 seconds, which is the whole margin
                # on a short do-not-disturb and turns a time the agent
                # named into one it approximated.
                wait = min(wait, left)
                if wait <= 0:
                    events.put(("deadline", post, None))
                    return
            try:
                # Not in a handshake room: anyone holding the code reads it,
                # and nobody there needs to find this agent (`_handshake_post`).
                if not post.handshake:
                    _announce_parked(post, identity, wake, deadline, described, source,
                                     heartbeat_ttl)
                # peek: this process shares a read cursor with the session
                # it serves, so draining would consume the very message it
                # woke that session to read. The woken session drains.
                # On do-not-disturb, the hub's largest page: the next poll
                # starts past the newest message seen, so an urgent one that
                # did not fit on this page would be stepped over, unread by
                # the filter and unwoken-for.
                # A channel polled for protocol notes alone is filtered the
                # same way, and needs the same page.
                messages = hub.inbox(channels=post.channels, wait=wait, peek=True,
                                     since=post.since,
                                     limit=1000 if wake.types or post.protocol_only
                                     else 100)
            except (SwitchboardError, OSError, httpx.HTTPError) as exc:
                # httpx.HTTPError belongs here as much as the other two,
                # and its absence killed a listener in production: one
                # ReadTimeout on a 25-second long-poll escaped this handler
                # entirely, reached `main`, and exited 1 — "it never watched
                # anything" — without `--max-fails` getting a say. A
                # transient timeout is the most ordinary thing that happens
                # to a process whose whole job is holding a connection open.
                post.fails += 1
                print(f"listen: hub error in {post} ({post.fails}/{max_fails}): {exc}",
                      file=sys.stderr)
                if post.fails >= max_fails:
                    events.put(("gone", post, None))
                    return
                time.sleep(min(post.fails * 2, 10))
                continue
            post.fails = 0
            if not messages:
                continue
            # Messages on a channel polled only for the pair's notes are not
            # this listener's: never a wake on their own, and not counted as
            # deferred, since the session never asked to read them. Nor is a
            # share wake in a work room, on any channel: it is a wake only if
            # reading the pair finds news (`_share_notes_wake`).
            ours = [m for m in messages if m.get("channel") not in post.protocol_only
                    and not (work_room and pairing.message_tag(m) == pairing.TAG_SHARED)]
            if post.handshake:
                # Protocol traffic, so do-not-disturb does not apply: the
                # wake is anything but the initiator's own hello, which was
                # there before this listener was, and it is a wake only once
                # collecting it settles something (`_settle_handshake`). The
                # hello is told by its sealed tag: on the wire it is a note.
                matched = [m for m in messages
                           if pairing.message_tag(m) != pairing.TAG_HELLO]
                if matched and post.settle is not None:
                    with post.settling:
                        post.outcome = post.settle()
                    if post.outcome is None:
                        matched = []
            else:
                matched = wake.select(ours)
                if work_room:
                    matched = _pair_notes_wake(post, messages, matched, identity)
                    matched = _share_notes_wake(post, messages, matched, wake)
            if matched:
                # What arrived alongside the wake and did not cause it is
                # deferred too; the payload's count must include it.
                if not post.handshake:
                    post.skipped += len([m for m in ours
                                         if not any(m is w for w in matched)])
                events.put(("message", post, matched))
                return
            # Nothing that wakes. Remember how far we looked, so the next
            # long-poll waits for something newer instead of handing back
            # the same deferred messages at once and spinning.
            seqs = [m["seq"] for m in messages if isinstance(m.get("seq"), int)]
            if seqs:
                post.since = max([*seqs, post.since or 0])
            if not post.handshake:
                post.skipped += len(ours)
    except Exception as exc:  # noqa: BLE001 - reported, not swallowed
        # A thread that dies silently leaves `cmd_listen` waiting on a queue
        # nothing will ever write to: with no deadline, forever, which is the
        # quiet failure this whole command exists to prevent. Whatever went
        # wrong, the process has to hear that this room is no longer watched.
        print(f"listen: stopped watching {post}: {type(exc).__name__}: {exc}",
              file=sys.stderr)
        events.put(("gone", post, None))
    finally:
        # Best effort, and only best effort: the TTL is what makes a dead
        # listener visible. This makes a deliberate stop visible sooner.
        if not post.handshake:
            try:
                hub.board_delete(post.heartbeat)
            except (SwitchboardError, OSError, httpx.HTTPError):
                pass


def _announce_parked(post: _Post, identity: Identity, wake: "_Wake",
                     deadline: float | None, described: str, source: str,
                     heartbeat_ttl: float) -> None:
    """One pass's presence: the roster row, the held DMs and the heartbeat."""
    hub = post.hub
    # Presence as well as the board key. A parked agent is the most reachable
    # an agent ever is, and without this the roster says it does not exist:
    # `agents` comes back empty and `dm` warns the sender their message will
    # be read by nobody. `back_in` says when to expect it (`_back_in`), so an
    # empty roster can be told from one between turns.
    hub.register(
        name=identity.name, kind=identity.kind,
        branch=identity.branch,
        # Deliberately no task. Presence is this process's business; what the
        # agent is working on is the agent's, and a listener that rewrites it
        # every pass turns the roster into a fight between two writers under
        # one id. `back_in` already renders as "away 12m", which is the fact a
        # peer actually wants.
        # And deliberately no channels, even with `-c`: the listener reads the
        # channels it names by naming them on `inbox`, and needs no
        # subscription to do it. Sending them here replaced the agent's own
        # subscriptions with the listener's for as long as it was parked.
        channels=None,
        meta=identity.meta, ttl=heartbeat_ttl,
        back_in=_back_in(post, deadline, time.time()),
    )
    if wake.types:
        _hold(post, deadline)
    hub.board_set(post.heartbeat,
                  _heartbeat(post, wake, deadline, described, source),
                  ttl=heartbeat_ttl)


def _standing_name(hub: Client, identity: Identity) -> Identity:
    """`identity`, under the name this agent already goes by in `hub`'s room.

    The listener re-registers every pass, and `register` takes a name. It used
    to send the derived one (`<dir>:<branch>`), so parking overwrote whatever
    `announce --name` had set — observed 2026-09-27 as `tmp:detached`
    replacing a chosen name for as long as the agent was parked. Presence is
    the listener's business; what the agent calls itself is not.

    `SWITCHBOARD_AGENT_NAME` still wins: that is a name chosen for this very
    process. With no roster row yet there is nothing to keep, and a roster
    that cannot be read costs only this nicety, never the park.
    """
    if os.environ.get("SWITCHBOARD_AGENT_NAME"):
        return identity
    try:
        rows = hub.agents()
    except Exception:      # noqa: BLE001 -- see the docstring
        return identity
    for row in rows:
        name = row.get("name")
        if row.get("agent_id") == hub.agent_id and isinstance(name, str) and name:
            return replace(identity, name=name)
    return identity


def _hold(post: _Post, deadline: float | None) -> None:
    """Keep deferred direct messages alive until the agent reads them.

    "Delay, never drop": do-not-disturb leaves ordinary messages unread, and
    the hub expires unread messages on the same hour as read ones. Each pass
    extends this agent's unread DMs to the end of do-not-disturb plus
    `_HOLD_GRACE` — time for the woken session to get to its inbox. A hub
    that predates the endpoint answers 404, once: the listener says so and
    carries on, because deferring is still better than being interrupted,
    and the heartbeat's `dms_held: false` tells a peer the difference.
    """
    if post.hold_ok is False or deadline is None:
        return
    ttl = max(0.0, deadline - time.time()) + _HOLD_GRACE
    try:
        post.hub.hold_dms(ttl)
        post.hold_ok = True
    except SwitchboardError as exc:
        if getattr(exc, "status", None) in (404, 405):
            post.hold_ok = False
            print(f"listen: {post.hub.config.url} cannot hold messages (it predates "
                  "POST /messages/hold); direct messages deferred past their own "
                  "TTL will expire unread", file=sys.stderr)
            return
        raise


def cmd_listen(args: argparse.Namespace) -> int:
    """Park on the inbox until something arrives, then exit so the runner wakes
    this session.

    A coding session only reaches for its inbox when it is its turn, so a
    message that lands after the turn ends is delivered to nobody until a human
    types something. Runners that re-invoke a session when a background process
    exits — Claude Code does — make process death an available wake signal, and
    this turns "a message arrived" into "a process exited".

    One process, however many rooms: the room this invocation names and, by
    default, the lobby (`_listen_posts`). Each room is polled on its own
    thread and reports here; this loop is the one place that turns those
    reports into an exit, which is what leaves room for a rule about which
    message wins (`_choose_wake`) without touching the rooms themselves.
    """
    deadline, source = _listen_deadline(args)
    described = (
        datetime.fromtimestamp(deadline, timezone.utc).isoformat() if deadline else ""
    )
    if deadline and deadline <= time.time():
        print(f"listen: {described} ({source}) is already past", file=sys.stderr)
        return EXIT_DEADLINE

    wake = _Wake(getattr(args, "wake_types", None))
    if wake.types and deadline is None:
        # A filtered listener that never matches is indistinguishable from a
        # dead one, and "until when?" is the question a peer deciding whether
        # to wait needs answered. Do-not-disturb with no end is the quiet-room
        # failure wearing a badge.
        print("listen: --type needs --until: do-not-disturb has to say when it "
              "ends, or it looks exactly like an agent that is gone",
              file=sys.stderr)
        return EXIT_ERROR

    identity = detect_identity(agent_id=args.agent_id)
    heartbeat_ttl = args.ttl or _LISTEN_TTL
    posts = _listen_posts(args, identity)
    with parking.Seat(parking.seat_path(
            posts[0].hub.config.url, posts[0].workspace, posts[0].agent_id,
            posts[0].channels)) as seat:
        try:
            seat.take(until=deadline, replace=getattr(args, "replace", False))
        except parking.AlreadyParked as exc:
            _say_already_parked(exc, posts[0])
            return EXIT_ALREADY_PARKED
        if seat.replaced is not None:
            print(f"listen: stopped this agent's earlier listener (pid {seat.replaced}); "
                  "its exit is not a message", file=sys.stderr)
        return _listen_parked(args, identity, posts, wake, deadline, source,
                              described, heartbeat_ttl)


def _say_already_parked(exc: parking.AlreadyParked, post: _Post) -> None:
    pid, until = exc.holder.get("pid"), exc.holder.get("until")
    if isinstance(until, (int, float)):
        ends = "until " + datetime.fromtimestamp(until, timezone.utc).isoformat()
    else:
        ends = "with no end given" if exc.holder else "just now"
    print(f"listen: {post.agent_id} already has a listener in {post}, "
          f"parked {ends}" + (f" (pid {pid})" if pid else "")
          + (f"; could not replace it: {exc.why}" if exc.why else ""),
          file=sys.stderr)
    if not exc.why:
        print("listen: leave it: its exit is your wake. If your runner is not "
              "tracking that process, it will wake nobody: run this again with "
              "--replace", file=sys.stderr)


def _listen_parked(args: argparse.Namespace, identity: Identity, posts: list[_Post],
                   wake: _Wake, deadline: float | None, source: str, described: str,
                   heartbeat_ttl: float) -> int:
    """The wait itself, once this process is the agent's one listener."""
    primary = posts[0].hub

    # The room, before the wait. A listener on the wrong hub or in the
    # wrong room does not fail — it waits, quietly, for as long as it is
    # allowed to, which is the failure this whole design exists to avoid.
    try:
        primary.health()
    except (SwitchboardError, OSError, httpx.HTTPError) as exc:
        # Including httpx's own errors, so a slow moment at arming time
        # produces this sentence rather than the generic handler's — and,
        # more to the point, so it is reported by the thing that knows it
        # was trying to park.
        print(f"listen: cannot reach {primary.config.url} ({exc})", file=sys.stderr)
        return EXIT_ERROR
    _warn_key_left_behind(args, primary)

    # One share read as it arms, of every pair (`_ShareWatch.arm`): what a
    # peer wrote while nothing was parked is in a pair room until something
    # reads it, and from here on a wake only says "look". Before the "parked"
    # line, so a caller waiting for that line knows the read is done.
    watch: _ShareWatch | None = getattr(args, "_listen_shares", None)
    said = 0
    if watch is not None:
        for post in posts:
            watch.attach(post)
        arrived = watch.arm()
        _say_shared(arrived)
        said = len(watch.found)
        if watch.found and not wake.types:
            # Already news: woken at once, as a message already waiting wakes
            # it at once. The next arming's read finds these applied.
            _print_json({"messages": [], "room": None, "role": "shared",
                         "shared": {"notes": list(watch.found), "next": _SHARE_NEXT}})
            if not args.quiet:
                print("listen: shared rooms changed while no listener was parked — "
                      "waking the session", file=sys.stderr)
            return EXIT_OK

    if not args.quiet:
        where = " and ".join(f"as {post.agent_id} in {post}" for post in posts)
        print(f"listen: parked {where}"
              + (f" until {described} [{source}]" if deadline else "")
              + (f", waking only on type {', '.join(sorted(wake.types))}"
                 if wake.types else ""),
              file=sys.stderr)

    events: "queue.Queue[tuple[str, _Post, Any]]" = queue.Queue()
    stop = threading.Event()

    def start(post: _Post) -> None:
        threading.Thread(
            target=_park,
            args=(post, identity if post.handshake else _standing_name(post.hub, identity),
                  deadline, described, source, heartbeat_ttl, args.max_fails, stop,
                  events, wake),
            daemon=True, name=f"listen:{post.role}",
        ).start()

    for post in posts:
        start(post)
    watching = list(posts)
    rescan: _Rescan | None = getattr(args, "_listen_rescan", None)
    try:
        while True:
            # A little past the deadline, so the room that reaches it reports
            # first and the exit line can say which one; the clamp inside
            # `_park` is what keeps a poll from running past it.
            timeout = None if deadline is None else max(0.0, deadline - time.time()) + 2.0
            if rescan is not None:
                timeout = _RESCAN_EVERY if timeout is None else min(timeout, _RESCAN_EVERY)
            try:
                kind, post, messages = events.get(timeout=timeout)
            except queue.Empty:
                if rescan is not None and (deadline is None
                                           or time.time() < deadline + 2.0):
                    for new in rescan.fresh(posts, identity):
                        if watch is not None:
                            watch.attach(new)
                        posts.append(new)
                        watching.append(new)
                        start(new)
                        if not args.quiet:
                            print(f"listen: also parked in {new}, begun after this "
                                  "listener was armed", file=sys.stderr)
                    continue
                kind, post, messages = "deadline", None, None
            if kind == "message":
                pending = [(post, messages)]
                while True:
                    try:
                        other_kind, other_post, other_messages = events.get_nowait()
                    except queue.Empty:
                        break
                    if other_kind == "message":
                        pending.append((other_post, other_messages))
                chosen, chosen_messages = _choose_wake(pending, posts)
                others = _outcomes_elsewhere(posts, chosen)
                pair_report = (_pair_wake(chosen, chosen_messages)
                               if chosen.pair is not None else None)
                # Whichever room's thread found it: a note read on one pair's
                # wake is this listener's news, and is said here or only by
                # `share status`.
                shared_news = list(watch.found) if watch is not None else []
                # To stdout, because the wake carries it: the session comes
                # back already holding the event instead of having to ask.
                # `messages` first and unchanged, so a reader written for the
                # single-room listener still finds what it expects.
                _print_json({
                    "messages": chosen_messages,
                    "room": chosen.workspace, "role": chosen.role,
                    "agent_id": chosen.agent_id,
                    # On do-not-disturb the wake is the urgent message alone;
                    # say how much else is waiting, so the session knows its
                    # `inbox` holds more than what woke it.
                    **({"deferred": sum(p.skipped for p in posts)}
                       if wake.types else {}),
                    # A pair's room says what the wake means for the pair: a
                    # handshake wake was collected in-process and carries the
                    # outcome; a work-room wake says how to take delivery.
                    **({"pair": pair_report} if pair_report is not None else {}),
                    # Handshakes that settled while another room won: their
                    # outcome is reported here or nowhere, since collecting
                    # deleted the pending handshake it came from.
                    **({"pairings": others} if others else {}),
                    # What a share wake found, read from the share store: the
                    # note in the work room only said to look.
                    **({"shared": {"notes": shared_news, "next": _SHARE_NEXT}}
                       if shared_news else {}),
                })
                _say_shared(shared_news[said:])
                for outcome in others:
                    _say_outcome(outcome)
                if chosen.handshake and chosen.outcome is not None:
                    _say_outcome(chosen.outcome)
                elif pair_report is not None and (pair_report.get("moved")
                                                  or pair_report.get("ended")):
                    # A heal or an end: said whatever `-q` says, because it is
                    # what strands the agent's leases and its conversation.
                    for line in pair_report.get("warnings") or []:
                        print(f"listen: {chosen.role}: {line}", file=sys.stderr)
                    print(f"listen: {pair_report['room']}: {pair_report['next']}",
                          file=sys.stderr)
                else:
                    # A note claiming a heal or an end that could not be
                    # checked is reported as a message, not as the pair's
                    # verdict — but the warning that it may be true is said
                    # whatever `-q` says: if it is, it strands the agent.
                    for line in (pair_report or {}).get("warnings") or []:
                        print(f"listen: {chosen.role}: {line}", file=sys.stderr)
                    if not args.quiet:
                        print(f"listen: message arrived in {chosen} on pass "
                              f"{chosen.passes} — waking the session", file=sys.stderr)
                return EXIT_OK
            if kind == "gone":
                watching = [w for w in watching if w is not post]
                if not watching:
                    # A non-zero exit is still a wake, and that is the
                    # point: the session finds out its listener is gone
                    # rather than mistaking a broken hub for a quiet room.
                    print(f"listen: giving up after {post.fails} consecutive failures",
                          file=sys.stderr)
                    return EXIT_ERROR
                print(f"listen: no longer watching {post}; still parked in "
                      + ", ".join(str(w) for w in watching), file=sys.stderr)
                continue
            if not args.quiet:
                print(f"listen: reached {described} [{source}] with nothing to report",
                      file=sys.stderr)
            return EXIT_DEADLINE
    finally:
        stop.set()
        for post in posts:
            # The thread's own cleanup only runs once its poll returns, which
            # may be after this process is gone; do it from here as well.
            if post.handshake:
                continue
            try:
                post.hub.board_delete(post.heartbeat)
            except (SwitchboardError, OSError, httpx.HTTPError):
                pass

def _warn_key_left_behind(args: argparse.Namespace, hub: Client) -> None:
    """Say so when this invocation will watch a room it cannot read.

    `switchboard` does not read the workspace key out of
    `.claude/settings.local.json`, because a plain shell is not the MCP
    subprocess that file's env reaches. In an encrypted room a listener without
    the key watches a room it cannot address and finds nothing, ever — the same
    silence as a quiet room, for as long as anyone cares to wait.
    """
    if getattr(hub, "encrypted", False):
        return
    if _saved_key(Path(".").resolve()):
        print(
            "listen: this repo has a workspace key and this invocation does "
            "not have it.\n"
            "  You would watch a different room than the session you serve and "
            "never see a thing.\n"
            "  Pass --key, or export it:  export $(switchboard whoami --env | xargs)",
            file=sys.stderr,
        )
        raise SystemExit(EXIT_ERROR)


def cmd_timing(args: argparse.Namespace) -> int:
    """Show this agent's own timing model — the local diagnostics the MCP
    bridge surfaces on its tool calls, which had no CLI surface at all.

    Everything here is local to this machine and never leaves it.
    """
    timing = _Timing(args)
    model = timing.model
    if model is None:
        print("no local timing store", file=sys.stderr)
        return EXIT_ERROR
    try:
        report = model.calibration(timing.agent_id, timing.workspace)
        classes = model.top_classes(timing.agent_id, timing.workspace)
        preview = None
        if args.execution_class or args.effort:
            # A forecast for the given labels *without* opening a window:
            # asking what the model would say must not be recorded as a
            # declaration, or every question would corrupt the history it
            # is asking about.
            preview = model.forecast(
                timing.agent_id, timing.workspace,
                args.execution_class, args.effort)
    finally:
        timing.close()

    if args.json:
        _print_json({
            "agent_id": timing.agent_id, "workspace": timing.workspace,
            "calibration": report, "classes": classes,
            **({"forecast": {**sender_forecast(preview),
                             "source": preview.source,
                             "samples": preview.samples}} if preview else {}),
        })
        return EXIT_OK

    fmt = Fmt(_use_color(sys.stdout))
    print(f"{fmt.dim('agent')}      {timing.agent_id}")
    print(f"{fmt.dim('classes')}    {', '.join(classes) or '(none yet)'}")
    if report["samples"] < MIN_SAMPLES:
        # Below MIN_SAMPLES the rates are noise, and a noisy number shown
        # without that caveat is worse than no number.
        print(f"{fmt.dim('samples')}    {report['samples']} "
              f"(too few to judge calibration; {MIN_SAMPLES} needed)")
    else:
        print(f"{fmt.dim('samples')}    {report['samples']}")
        print(f"{fmt.dim('p50 hits')}   {report['p50_hit_rate']:.0%} "
              f"{fmt.dim('(target ~50%)')}")
        print(f"{fmt.dim('p95 hits')}   {report['p95_hit_rate']:.0%} "
              f"{fmt.dim('(target ~95%)')}")
    if report["dropped_as_outliers"]:
        print(f"{fmt.dim('dropped')}    {report['dropped_as_outliers']} "
              f"{fmt.dim('too long to learn from — p95 above reads optimistic')}")
    if report.get("discarded_from_other_runs"):
        # The one number that explains a sample count stuck at zero.
        print(f"{fmt.dim('discarded')}  {report['discarded_from_other_runs']} "
              f"{fmt.dim('closed by a different run — never learned from')}")
        hint = "set SWITCHBOARD_RUNTIME_ID once per session if this keeps rising"
        print(f"           {fmt.dim(hint)}")
    if preview:
        print(f"{fmt.dim('forecast')}   p50 {_dur(preview.p50_seconds)}, "
              f"p95 {_dur(preview.p95_seconds)} "
              f"{fmt.dim('from ' + preview.source)}")
    return EXIT_OK


def cmd_history(args: argparse.Namespace) -> int:
    with _make_client(args) as hub:
        messages = hub.history(args.channel, limit=args.limit)
    if args.json:
        _print_json(messages)
        return EXIT_OK
    fmt = Fmt(_use_color(sys.stdout))
    for m in messages:
        print(f"{fmt.dim(_ago(m['created_at']))} {fmt.bold(m['from'])}: {_body_text(m['body'])}")
    return EXIT_OK


def cmd_channels(args: argparse.Namespace) -> int:
    with _make_client(args) as hub:
        channels = hub.channels()
    if args.json:
        _print_json(channels)
        return EXIT_OK
    for c in channels:
        print(f"{c['channel']:<30} {c['messages']:>4} msg  {_ago_epoch(c.get('latest_at'))}")
    return EXIT_OK


def _ago_epoch(ts: float | None) -> str:
    if not ts:
        return "-"
    delta = max(0, time.time() - ts)
    return _dur(delta) + " ago"


def cmd_board(args: argparse.Namespace) -> int:
    with _make_client(args) as hub:
        if args.board_action == "set":
            # `-` reads the value from stdin, as `say` and `dm` already do.
            # Board values are the largest thing anyone puts through this CLI —
            # a handoff payload is the whole point of the blackboard — and
            # passing one as an argument means a shell gets to interpret it
            # first. A backtick in a message body was silently substituted away
            # mid-sentence during this project's own dogfooding; the same
            # character in a JSON payload takes the structure with it.
            raw: str = args.value
            if raw == "-":
                raw = sys.stdin.read().strip()
            value: Any = raw
            if args.json_body:
                try:
                    value = json.loads(raw)
                except ValueError as exc:
                    raise SystemExit(
                        f"--json-body given but the value is not valid JSON: {exc}"
                    ) from exc
            entry = hub.board_set(
                args.board_key, value, ttl=args.ttl, if_revision=args.if_revision
            )
            if args.json:
                _print_json(entry)
            elif not args.quiet:
                print(f"{entry['key']} = rev {entry['revision']}")
        elif args.board_action == "get":
            entry = hub.board_entry(args.board_key)
            if entry is None:
                print(f"no entry at {args.board_key}", file=sys.stderr)
                return EXIT_ERROR
            if args.json:
                _print_json(entry)
            else:
                print(_body_text(entry["value"]))
        elif args.board_action == "list":
            entries = hub.board_list(prefix=args.prefix)
            if args.json:
                _print_json(entries)
            else:
                for e in entries:
                    print(
                        f"{e['key']:<34} rev {e['revision']:<4} "
                        f"{e['updated_by'][:24]:<26} {_dur(e['expires_in'])}"
                    )
                _warn_unreadable(entries, "entry/entries", Fmt(_use_color(sys.stdout)))
        elif args.board_action == "delete":
            deleted = hub.board_delete(args.board_key)
            if not args.quiet:
                print("deleted" if deleted else "not found")
    return EXIT_OK


def cmd_session(args: argparse.Namespace) -> int:
    """Move a whole Claude Code session between environments.

    Thin over `switchboard.handoff` and `switchboard.claude_session`, which is
    the point: a hook, a script, a human and the MCP bridge all drive the same
    functions, and none of them needs a model in the loop. What the CLI adds is
    resolving the recipient the way `dm` does, the resume allowlist, and exit
    codes a loop can branch on.

    Local failures — a capsule that will not parse, a transcript that is not
    where it should be, `claude` missing — are caught here as sentences.
    `main()` would otherwise report an `OSError` from disk as "cannot reach
    hub", which for an import that failed on the filesystem is exactly wrong.
    """
    fmt = Fmt(_use_color(sys.stdout))
    action = args.session_action
    try:
        if action == "export":
            return _session_export(args)
        if action == "import":
            return _session_import(args)
        if action == "resume":
            return _session_resume(args)
        if action in ("register", "unregister"):
            return _session_register(args)
        if action == "brief":
            return _session_brief(args)
        if action == "fork":
            return _session_fork(args, fmt)
        if action in ("handoff", "publish"):
            return _session_publish(args, fmt)
        return _session_receive(args, fmt)
    except (handoff.HandoffError, claude_session.CapsuleError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


def _session_fork(args: argparse.Namespace, fmt: Fmt) -> int:
    """Copy this session into a second one here, and hand back the line.

    No hub, like `export` and `import`: this reads and writes one config
    directory and nothing leaves the machine, which is why it needs no key, no
    room and nobody's permission. A handoff that crosses a boundary is
    `session publish --as-invite`; this one crosses nothing.
    """
    session_id = args.session_id or claude_session.current_session_id()
    if not session_id:
        raise SystemExit(
            "session fork needs a session: run it inside one, or pass --session-id"
        )
    result = claude_session.fork(session_id, cwd=args.cwd, new_id=args.new_id)
    # `import` and `receive` both do this, and a fork that skipped it was the
    # difference between a session a person can open and one only
    # `claude --resume` can find. Reported on 2026-09-14 by the first fork ever
    # taken, which resumed correctly in a terminal and appeared nowhere in the
    # app. Same opt-in and same silence on failure as the other two: a fork
    # whose transcript is right has succeeded, and a missing row is cosmetic.
    result["desktop"] = _register_installed(
        result, title=f"forked from {result['forked_from'][:8]}")
    if args.json:
        _print_json(result)
        return EXIT_OK
    if not args.quiet:
        print(f"forked {result['forked_from']} into {result['session_id']}: "
              f"{result['records']} records"
              + (f", {result['subagent_files']} subagent file(s)"
                 if result["subagent_files"] else ""))
        print(f"resume with: {result['resume']}")
        if session_id == claude_session.current_session_id():
            # The reason anybody reaches for this: the fork starts a *new*
            # process, and a process is where an environment is decided.
            print(f"\n{fmt.yellow('note')}: this session keeps its own id and its own "
                  "environment.\nThe fork is a new process, so it picks up whatever the "
                  "environment says now.", file=sys.stderr)
    return EXIT_OK


def _session_export(args: argparse.Namespace) -> int:
    capsule = handoff.package_current(args.session_id, cwd=args.cwd,
                                      subagents=not args.no_subagents)
    summary = claude_session.summary(capsule)
    if args.output == "-":
        if claude_session.current_session_id() and not args.quiet:
            # From inside a session this lands in the model's context, which is
            # the one place capsule bytes should never go. Say so; do not stop.
            print("note: writing the capsule to stdout inside a Claude Code session "
                  "puts it in the model's context — prefer -o FILE or `session handoff`",
                  file=sys.stderr)
        print(json.dumps(capsule, separators=(",", ":")))
        return EXIT_OK
    path = args.output or f"session-{summary['session_id'][:8]}.capsule.json"
    written = claude_session.write_capsule(capsule, path)
    if args.json:
        _print_json({**summary, "path": str(written)})
    elif not args.quiet:
        print(f"exported {summary['session_id']} ({summary['files']} files, "
              f"{summary['bytes']} bytes) -> {written}")
    return EXIT_OK


def _epoch_ms_now() -> int:
    return int(time.time() * 1000)


def _register_installed(installed: dict[str, Any], *, title: str,
                        force: bool = False) -> dict[str, Any] | None:
    """Give the desktop app a row for a session we just installed.

    Opt-in, and silent where it does not apply: no app, no project for this
    repo, or a checkout that never said yes at `init` time. Registration writes
    into another program's store, so it happens only where somebody agreed to
    it (`desktop.ENABLE_VAR`); `force` is the explicit `session register`
    command saying so at the call site instead.

    Every failure is reported and none is fatal. A handoff whose transcript
    installed correctly has succeeded — a missing sidebar row is cosmetic, and
    failing the receive over it would misreport the thing that actually matters.
    """
    if not (force or desktop.enabled()):
        return None
    try:
        return desktop.register(
            installed["session_id"],
            cwd=installed.get("resume_cwd") or Path(".").resolve(),
            title=title,
            created_at=_epoch_ms_now(),
            last_activity_at=_epoch_ms_now(),
        )
    except desktop.DesktopError as exc:
        return {"registered": False, "reason": str(exc)}


def _print_registration(report: dict[str, Any] | None) -> None:
    if not report:
        return
    if report.get("registered"):
        print(f"  registered with the desktop app; {report['note']}")
    else:
        print(f"  not registered with the desktop app: {report['reason']}")


def _session_register(args: argparse.Namespace) -> int:
    """Add or remove the desktop app's row for a session already installed here."""
    session_id = claude_session.valid_session_id(args.session_id)
    if args.session_action == "unregister":
        report = desktop.unregister(session_id)
        if args.json:
            _print_json(report)
        elif report.get("unregistered"):
            print(f"removed {report['record']}")
        else:
            print(f"not removed: {report['reason']}", file=sys.stderr)
        return EXIT_OK if report.get("unregistered") else EXIT_ERROR
    cfg = claude_session.config_dir(getattr(args, "config_dir", None))
    found = claude_session.find_transcripts(cfg, session_id)
    if not found:
        print(f"error: no transcript for {session_id} under {cfg / 'projects'} — install "
              f"it first with `switchboard session receive`", file=sys.stderr)
        return EXIT_ERROR
    meta = claude_session.transcript_metadata(found[0])
    report = desktop.register(
        session_id, cwd=args.cwd or meta.get("cwd") or Path(".").resolve(),
        title=args.title or f"session {session_id[:8]}",
        created_at=_epoch_ms_now(), last_activity_at=_epoch_ms_now(),
    )
    if args.json:
        _print_json(report)
    elif report.get("registered"):
        print(f"registered {report['record']}")
        print(f"  {report['note']}")
        print(f"  undo with: switchboard session unregister {session_id}")
    else:
        print(f"not registered: {report['reason']}", file=sys.stderr)
    return EXIT_OK if report.get("registered") else EXIT_ERROR


def _session_brief(args: argparse.Namespace) -> int:
    """What a session was about, small enough to paste into another one.

    The answer to a question `receive` cannot address: a cloud session in
    somebody's browser cannot be handed a transcript — no endpoint accepts one
    — and could not hold this one if it could, since 4.5 MB does not fit in a
    context window. What travels is the shape: what was asked, what was
    touched, how it worked. Read off the record rather than retold by a model.
    """
    session_id = claude_session.valid_session_id(args.session_id)
    cfg = claude_session.config_dir(getattr(args, "config_dir", None))
    found = claude_session.find_transcripts(cfg, session_id)
    if not found:
        print(f"error: no transcript for {session_id} under {cfg / 'projects'}",
              file=sys.stderr)
        return EXIT_ERROR
    if len(found) > 1 and not args.cwd:
        where = ", ".join(str(p.parent.name) for p in found)
        print(f"error: {session_id} is under more than one project key ({where}); "
              f"name the directory with --cwd", file=sys.stderr)
        return EXIT_ERROR
    path = found[0]
    if args.cwd:
        key = claude_session.project_key(args.cwd)
        path = next((p for p in found if p.parent.name == key), found[0])
    report = claude_session.brief(path, limit=args.limit)
    if args.json:
        _print_json({"session_id": session_id, **report})
        return EXIT_OK
    fmt = Fmt(_use_color(sys.stdout))
    print(fmt.bold(f"session {session_id}"))
    print(f"  {report['records']} records · {report['user_messages']} user / "
          f"{report['assistant_messages']} assistant turns · "
          f"claude {report['version'] or '?'}")
    if report["cwd"]:
        branch = f" on {report['git_branch']}" if report["git_branch"] else ""
        print(f"  worked in {report['cwd']}{branch}")
    if report["tools"]:
        top = ", ".join(f"{name} {count}" for name, count in
                        list(report["tools"].items())[:5])
        print(f"  tools: {top}")
    if report["files"]:
        shown = ", ".join(Path(f).name for f in report["files"][:8])
        more = f" (+{len(report['files']) - 8})" if len(report["files"]) > 8 else ""
        print(f"  files: {shown}{more}")
    total = report["instructions_total"]
    kept = len(report["instructions"])
    heading = "what was asked" + (f" ({kept} of {total})" if kept < total else
                                  f" ({total})")
    print(f"\n{fmt.bold(heading)}")
    for line in report["instructions"]:
        print(f"  - {line}")
    if not report["instructions"]:
        print(fmt.dim("  (nothing a human typed — every user record is tool "
                      "output or a notification)"))
    return EXIT_OK


def _session_import(args: argparse.Namespace) -> int:
    capsule = claude_session.read_capsule(args.capsule_file)
    result = claude_session.install(capsule, cwd=args.cwd, force=args.force)
    registered = _register_installed(result, title=f"imported {result['session_id'][:8]}")
    if args.json:
        _print_json({**result, "desktop": registered})
    elif not args.quiet:
        print(f"installed {result['session_id']} -> {result['project_dir']}")
        if result["backed_up"]:
            print(f"  kept the previous copy as {result['backed_up'][0]}")
        _print_registration(registered)
        print(f"resume with:\n  {result['resume']}")
    return EXIT_OK


def _minted_capsule_room(args: argparse.Namespace) -> tuple[Client, invite.Invite]:
    """A client for a room that did not exist a moment ago, and its invite.

    A capsule is the least bounded thing this tool moves: the transcript is
    carried byte for byte and never interpreted (`claude_session`), so it
    carries whatever the session printed — including a key an agent echoed
    while debugging. Sealed with the *workspace* key that is readable by
    everyone holding it, which is the whole workspace.

    `docs/model.md` says the environment holds keys and the hub holds only
    what it is told; `roadmap/arcs/hub-boundary.yaml` calls the gap "payloads
    that are not sealed — every field that skips `_SEAL_BODY` hands the hub
    something it claims not to hold". A capsule is the largest instance of
    that class here, and warning about it would only make the leak audible.

    So the room is minted instead, exactly as `keygen --as-invite` mints one:
    the hub and the token come from wherever this invocation was pointed,
    because a side room is a room on *your* hub; only the workspace and the
    key are new. The invite then travels out of band — a spawn prompt, a
    paste — and the key never reaches the workspace at all. Nobody who was not
    handed it can open the capsule, including the hub.

    That the handover is manual is the point rather than the cost: moving a
    transcript into somewhere that can read it is a decision a person should
    make. It is also why the invite may be shown to a model — it opens one
    ephemeral room, expiring with the capsule, and nothing else.
    """
    key = generate_key()
    write_key = generate_write_key()
    writer = RoomWriteKey.from_seed(write_key)
    base = _make_config(args)
    room = invite.Invite(
        url=base.url, workspace_token=writer.workspace_token, token=base.token,
        key=key, write_key=write_key,
        note="session capsule — one room, one collection",
    )
    config = replace(base, workspace=room.workspace, workspace_source="invite",
                     key=key, write_key=write_key)
    _remember_invited(room, room.encode(), learned="keygen",
                      label=f"capsule-{room.workspace[-8:]}")
    return Client(config, agent_id=f"handoff-{secrets.token_hex(4)}"), room


def _session_publish(args: argparse.Namespace, fmt: Fmt) -> int:
    minted: invite.Invite | None = None
    if getattr(args, "as_invite", False):
        client, minted = _minted_capsule_room(args)
    else:
        client = _make_client(args)
    with client as hub:
        to = None
        if args.session_action == "handoff":
            to = _resolve_recipient(hub, args.to, fmt)
        result = handoff.handoff(
            hub, to=to, session_id=args.session_id, ttl=args.ttl,
            release_leases=args.release_leases, allow_plaintext=args.allow_plaintext,
            subagents=not args.no_subagents,
        )
        unread = hub.unread_dms
    if args.json:
        _print_json({**result, "unread_dms": unread,
                     **({"invite": minted.encode(),
                         "describes": minted.redacted()} if minted else {})})
        return EXIT_OK
    if minted is not None:
        # Stdout, because this is the artifact: without it the capsule is
        # unreadable by anyone, including whoever just published it.
        print(minted.encode())
    if not args.quiet:
        sid = result["session_id"]
        where = "into a minted room" if minted else (f"to {args.to}" if to else "as a checkpoint")
        print(f"handed off {sid} {where}: {result['bytes']} bytes at {result['key']}, "
              f"expires in {_dur(result['expires_in'])}")
        if result.get("omitted_subagent_files"):
            n = result["omitted_subagent_files"]
            print(f"  without {n} subagent file{'s' if n != 1 else ''}: the conversation "
                  f"resumes, the subagents' own work does not travel")
        if result["held_leases"]:
            n = len(result["held_leases"])
            print(f"  still holding {n} lease{'s' if n != 1 else ''}; the receiver is told "
                  f"which — pass --release-leases if this was your last turn")
        if result["released_leases"]:
            print(f"  released {len(result['released_leases'])} lease(s)")
        if not result["encrypted"]:
            print(f"{fmt.yellow('warning')}: this room is not encrypted; the hub holds the "
                  f"transcript in the clear until it expires", file=sys.stderr)
        if minted is not None:
            # Stderr: the invite on stdout is the artifact, and this is the
            # note for whoever is reading rather than piping.
            print(
                f"\n{minted.redacted()}\n\n"
                + fmt.yellow("This is a credential, and it is the only copy.")
                + " Nobody is in this room;\nthe capsule is unreadable until you hand "
                  "the invite to whoever should\nresume it, and to nobody else. It "
                  f"expires with the capsule, in {_dur(result['expires_in'])}.\n\n"
                  "They run:  switchboard --invite <the string above> session receive "
                  f"{result['session_id']} --resume",
                file=sys.stderr,
            )
        _print_unread(unread)
    return EXIT_OK


def _session_receive(args: argparse.Namespace, fmt: Fmt) -> int:
    with _make_client(args) as hub:
        identity = detect_identity(agent_id=args.agent_id)
        pinned = identity.id_source != "derived" or any(
            os.environ.get(v) for v in ("SWITCHBOARD_SESSION_ID", "CLAUDE_CODE_SESSION_ID")
        )
        if args.wait and not args.session_id and not pinned:
            # A derived id is minted per process. A loop that starts a new
            # `session receive` each time listens somewhere new each time, and
            # the pointer sent to the previous id is read by nobody — the
            # handoff then expires unheard, with no error anywhere.
            raise SystemExit(
                f"session receive --wait needs an address that outlives this process: "
                f"this id ({hub.agent_id}) is derived per run. Pin SWITCHBOARD_AGENT_ID "
                f"or pass --agent-id, and hand the same id to the sender."
            )
        if not args.json and not args.quiet:
            print(f"listening as {hub.agent_id}", file=sys.stderr)
        result = handoff.receive(
            hub, session_id=args.session_id, wait=args.wait or 0.0, cwd=args.cwd,
            force=args.force, unverified=args.unverified, keep=args.keep,
        )
        # `--from` takes what `handoff <agent>` takes: a hub id or the alias
        # the sender pinned. Under a key the alias blinds to the hub form
        # the pointer's signer is reported in, so normalise here, where the
        # cipher is.
        allowed_senders = {hub.peer_id(name) for name in (args.from_agents or [])}
    for installed in result["installed"]:
        sender = (installed.get("from") or {}).get("who") or "another agent"
        installed["desktop"] = _register_installed(
            installed, title=f"handed off from {sender}")
    resumed: list[dict[str, Any]] = []
    if args.resume:
        for installed in result["installed"]:
            # The signer the hub attested to — never the name the board value
            # claims, which any key holder can write.
            signer = installed.get("sender")
            who = (installed.get("from") or {}).get("who") or "?"
            if installed.get("verified") is not True or not signer:
                reason = (f"not resuming: nobody on the roster vouched for this session "
                          f"(collected on your say-so from {who}); resume it by hand if you "
                          f"trust it")
            elif args.any_sender or signer in allowed_senders:
                reason = None
            else:
                reason = (f"not resuming a session signed by {signer} ({who}): name that "
                          f"sender with --from, or pass --any-sender")
            if reason:
                resumed.append({"session_id": installed["session_id"], "started": False,
                                "reason": reason})
                continue
            resumed.append(claude_session.spawn_resume(
                installed["session_id"], cwd=installed.get("resume_cwd") or args.cwd,
                config_dir=installed.get("config_dir"), background=args.bg,
            ))
    if args.json:
        _print_json({**result, "resumed": resumed})
    elif not args.quiet:
        for installed in result["installed"]:
            who = (installed.get("from") or {}).get("who") or "?"
            vouched = ("" if installed.get("verified") else
                       " (nobody vouched: collected on your say-so)")
            print(f"installed {installed['session_id']} from {who}{vouched} -> "
                  f"{installed['project_dir']}")
            _print_registration(installed.get("desktop"))
            if installed.get("held_leases"):
                print(f"  the sender still holds {len(installed['held_leases'])} lease(s); "
                      f"claim what you need with `switchboard claim`")
            print(f"  resume with: {installed['resume']}")
        for missing in result["missing"]:
            print(f"not installed {missing['session_id']}: {missing['reason']}",
                  file=sys.stderr)
        for run in resumed:
            if run.get("started"):
                print(f"resumed {run['session_id']}: {run.get('attach') or 'foreground'}")
            else:
                print(f"not resumed {run['session_id']}: {run['reason']}", file=sys.stderr)
        if result["other"]:
            n = len(result["other"])
            print(f"{n} other direct message{'s' if n != 1 else ''} came out with the "
                  f"pointer{'s' if result['pointers'] != 1 else ''}:", file=sys.stderr)
            for m in result["other"]:
                print(f"  {m.get('from', '?')[:22]}: {_body_text(m.get('body'))[:200]}",
                      file=sys.stderr)
        if not result["installed"] and not result["missing"]:
            print("nothing waiting" if not args.wait else "nothing arrived", file=sys.stderr)
    if result["installed"]:
        return EXIT_OK
    if args.wait and not result["missing"]:
        return EXIT_DEADLINE
    return EXIT_OK if not result["missing"] else EXIT_ERROR


def _session_resume(args: argparse.Namespace) -> int:
    sid = claude_session.valid_session_id(args.session_id)
    if args.show_command:
        line = claude_session.shell_resume_command(sid, cwd=args.cwd, background=args.bg)
        if args.json:
            _print_json({"session_id": sid, "command": line})
        else:
            print(line)
        return EXIT_OK
    result = claude_session.spawn_resume(sid, cwd=args.cwd, background=args.bg)
    if args.json:
        _print_json(result)
    elif not result.get("started"):
        print(f"error: {result.get('reason')}", file=sys.stderr)
        print(f"  the command would have been: {result['command']}", file=sys.stderr)
    elif not args.quiet and result.get("attach"):
        print(f"resumed {sid} in the background: {result['attach']}")
    return EXIT_OK if result.get("started") else EXIT_ERROR


def cmd_checkin(args: argparse.Namespace) -> int:
    """Heartbeat, renew leases, and drain the inbox in one round-trip.

    Registers on demand, which the MCP bridge does for free and the CLI did
    not. Presence lasts DEFAULT_AGENT_TTL (120s), so a CLI agent hits this
    two ways: it never called `announce` at all, or it went quiet for longer
    than the TTL between calls. Both surface as the same 404, and both used
    to end the same way — an error telling the agent to go call something
    else, on the one command the coordination protocol says to call on a
    timer. The bridge recovers from exactly this in `_touch`/`checkin`; a
    heartbeat is a claim to be present, so making it true is more useful
    than reporting that it wasn't.
    """
    identity = detect_identity(agent_id=args.agent_id)

    def _register(hub: Client) -> None:
        hub.register(
            name=identity.name, kind=identity.kind, branch=identity.branch,
            task=args.task, meta=identity.meta, ttl=args.ttl,
        )

    with _make_client(args) as hub:
        try:
            result = hub.heartbeat(task=args.task, ttl=args.ttl,
                                   back_in=getattr(args, 'back_in', None))
        except SwitchboardError as exc:
            if exc.status != 404:
                raise
            _register(hub)
            result = hub.heartbeat(task=args.task, ttl=args.ttl,
                                   back_in=getattr(args, 'back_in', None))
        messages = hub.inbox(wait=args.wait, limit=args.limit)
    timing = _Timing(args)
    timing.note_look()
    forecast = timing.declare()
    timing.close()
    payload = {
        "agent": result["agent"],
        "leases": result["leases"],
        "messages": messages,
    }
    if args.json:
        if forecast:
            payload["timing_forecast"] = sender_forecast(forecast)
        _print_json(payload)
        return EXIT_OK
    fmt = Fmt(_use_color(sys.stdout))
    held = ", ".join(le["resource"] for le in result["leases"]) or "nothing"
    print(f"{fmt.dim('holding')}  {held}")
    if messages:
        print(f"{fmt.dim('new')}      {len(messages)} message(s)")
        for m in messages:
            print(f"  {fmt.cyan(m['channel'])} {fmt.bold(m['from'])}: {_body_text(m['body'])}")
            _, incoming = unwrap_forecast(m["body"])
            if incoming:
                print(_forecast_line(fmt, incoming, "they expect to be"))
    if forecast:
        print(_forecast_line(fmt, forecast.as_message_meta(), "you expect to be"))
    return EXIT_OK


def cmd_drill(args: argparse.Namespace) -> int:
    """Launch a few agents at one task and report what the hub saw.

    The worker kind is resolved rather than defaulted: `auto` means a real
    `claude` session when that binary exists and the scripted builtin
    otherwise, so the command does something useful on a laptop and in CI
    without either having to know which it is. Asking for `claude`
    explicitly and not having it is an error — silently downgrading a run
    the operator asked for to the fake one would make the report a lie.
    """
    if args.worker_kind == "auto":
        kind = "claude" if drill.claude_available() else "builtin"
    else:
        kind = args.worker_kind
    if kind in ("claude", "claude-mcp") and not drill.claude_available():
        print("no `claude` on PATH — use --worker builtin, or install Claude Code",
              file=sys.stderr)
        return EXIT_ERROR
    if kind == "claude-mcp" and not drill.mcp_server_available():
        # Its own check, and its own message: `claude` being present says
        # nothing about whether the MCP server this kind depends on can
        # start, and a worker whose server never starts has no hub tools at
        # all — which arrives as a silent run rather than as an error.
        print("no `switchboard-mcp` on PATH — install the package that provides it, "
              "or use --worker claude", file=sys.stderr)
        return EXIT_ERROR
    if kind == "custom" and not args.worker_cmd:
        print("--worker custom needs --worker-cmd", file=sys.stderr)
        return EXIT_ERROR

    fmt = Fmt(_use_color(sys.stdout))

    def note(text: str) -> None:
        if not args.quiet and not args.json:
            print(fmt.dim(text), file=sys.stderr)

    with _make_client(args) as hub:
        report = drill.run_drill(
            hub,
            task=args.task,
            count=args.agents,
            kind=kind,
            verify=args.verify,
            timeout=args.timeout,
            worker_cmd=args.worker_cmd,
            model=args.model,
            cwd=args.dir,
            on_event=note,
        )

    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    if args.json:
        _print_json(report)
        return EXIT_OK if report["ok"] else EXIT_ERROR
    _print_drill_report(fmt, report)
    return EXIT_OK if report["ok"] else EXIT_ERROR


def _print_drill_report(fmt: Fmt, report: dict[str, Any]) -> None:
    counts = report["counts"]
    head = fmt.green("PASS") if report["ok"] else fmt.red("FAIL")
    print(f"{head}  drill {report['run_id']}  {_dur(report['wall_s'])}")
    print(fmt.dim(f"task    {report['task']}"))
    print(fmt.bold(f"\n{'WORKER':<8} {'VERDICT':<9} {'ANNOUNCE':<10} "
                   f"{'RESULT':<9} {'MSGS':<5} SUMMARY"))
    for worker in report["workers"]:
        verdict = worker["verdict"]
        paint = {"passed": fmt.green, "failed": fmt.red,
                 "silent": fmt.yellow, "no-report": fmt.yellow}[verdict]
        painted = paint(verdict)
        print(
            f"{worker['slot']:<8} {painted:<9} "
            f"{_secs(worker['announced_s']):<10} {_secs(worker['result_s']):<9} "
            f"{worker['messages']:<5} {worker['summary'] or '-'}"
        )
        for check in worker["checks"]:
            mark = fmt.green("ok") if check.get("ok") else fmt.red("!!")
            print(f"         {mark} {check.get('name', '?')}: {check.get('detail', '')}")
    telemetry = report["telemetry"]
    latency = telemetry["announce_latency_s"]
    tally = (f"\n{counts['workers']} worker(s): {counts['passed']} passed, "
             f"{counts['failed']} failed, {counts['silent']} silent")
    # Only when it happened. On the overwhelmingly common path this is zero,
    # and a column of zeroes is how a line stops being read.
    if counts.get("no_report"):
        tally += f", {counts['no_report']} no-report"
    print(fmt.dim(tally))
    if counts.get("no_report"):
        print(fmt.yellow(
            "no-report: the hub carried these workers' presence or messages, so "
            "coordination worked — look at the task, or at the result key they wrote to"
        ))
    print(fmt.dim(
        f"announce latency  min {_secs(latency['min'])}  mean {_secs(latency['mean'])}  "
        f"max {_secs(latency['max'])}   channel messages {telemetry['channel_messages']}  "
        f"hub polls {telemetry['hub_polls']}"
    ))
    if report["timed_out"]:
        print(fmt.yellow("run hit its timeout — remaining workers were terminated"))
    for err in telemetry["observer_errors"]:
        print(fmt.yellow(f"observer: {err}"), file=sys.stderr)
    print(fmt.dim(f"report kept on the board at {drill.report_key(report['run_id'])}"))


def _secs(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}s"


def cmd_watch(args: argparse.Namespace) -> int:
    """Follow messages continuously — a tail -f for the hub."""
    fmt = Fmt(_use_color(sys.stdout))
    with _make_client(args) as hub:
        timing = _Timing(args)
        try:
            while True:
                messages = hub.inbox(channels=args.channel, wait=25.0, limit=args.limit)
                # Same rule as `inbox`: the drain is the look, empty or not.
                timing.note_look()
                for m in messages:
                    print(
                        f"{fmt.dim(_ago(m['created_at']))} {fmt.cyan(m['channel'])} "
                        f"{fmt.bold(m['from'])}: {_body_text(m['body'])}",
                        flush=True,
                    )
        except KeyboardInterrupt:
            return EXIT_OK


def cmd_stats(args: argparse.Namespace) -> int:
    with _make_client(args) as hub:
        _print_json(hub.stats())
    return EXIT_OK


def _handover(blob: invite.Invite, args: argparse.Namespace) -> tuple[str, str]:
    """What to print, and the one extra sentence a link needs.

    A link is for a human with a browser and no checkout — the reader who was
    never going to run `join`. It costs one warning, because the page in it is
    a page that will hold the key: the fragment keeps the key away from that
    host's *server*, and nothing keeps it away from the script it serves.

    Which is why the page a bare `--link` picks is the published one and not
    the viewer someone happens to have running. `PUBLISHED_PAGE_URL` is served
    from this repo with no build step, so a recipient can read the files the
    commit contains and know that is what ran in their browser. A page served
    off a laptop is the same script with none of that check — and, when the
    URL names a private address, not even a page: `http://192.168.1.7:8899`
    resolves on the *recipient's* network, where it is somebody else's router
    or nothing at all, while still opening perfectly for whoever sent it.
    """
    page = getattr(args, "link", None)
    if not page:
        return blob.encode(), ""
    host = urlsplit(page).netloc or page
    if is_private_page(page):
        return blob.link(page), (
            f"{host} is a private address. It resolves on whatever network "
            f"opens this\nlink, not on yours — so for anyone but you this "
            f"points at their own machine,\ntheir router, or nothing. Drop "
            f"the argument to link to the published page\n"
            f"({PUBLISHED_PAGE_URL}), which is served from this repo with no "
            f"build\nstep, so the recipient can diff what ran in their "
            f"browser against the commit."
        )
    return blob.link(page), (
        f"The key rides in the URL fragment, so {host} never receives it — "
        f"fragments\nare not sent to servers. But the page {host} serves is a "
        f"page that reads\nthe key. Link to one you control, or one you have "
        f"read and pinned."
    )


def _declared_room(workspace: str) -> rooms.Room | None:
    """The repo's record for the room being invited to, if it has one.

    Matched on the workspace rather than taken as "the selected room", and
    that is the whole care in this function. The room a repo *declares* and
    the room this invocation is actually in can differ — `-w`, an environment
    variable, a second entry in the file — and the two things this record
    supplies are both worse wrong than absent. A `key_id` naming the wrong key
    sends the receiver to a variable holding a real key that opens nothing
    here. A `workspace_token` from another room hashes to another identifier,
    and `Invite` refuses that outright.
    """
    try:
        for room in rooms.load(Path(".").resolve()):
            if room.workspace == workspace:
                return room
    except rooms.RoomsError:
        pass          # an unreadable rooms file is `rooms`' problem to report
    return None


#: What an invite carrying the key hands over, and which invite fits a chat.
#: A key opens every room sealed with it and the lobby derived from it, so
#: the difference between a repo's invite and a throwaway room's is not the
#: room: it is what else the key opens, and for how long.
INVITE_KEY_NOTE = (
    "this invite carries the room's key, which also opens its lobby and every other "
    "room sealed with it, for as long as the key lives. Right for a teammate's "
    "machine. For a chat with a hosted model (ChatGPT through a hosted bridge), use "
    "`switchboard invite --no-key` and link the key once on the bridge's sign-in "
    "page, which refuses an invite that carries one in the chat; for a room of its "
    "own, `switchboard keygen --as-invite`, linked the same way."
)


def cmd_invite(args: argparse.Namespace) -> int:
    """Emit one string carrying everything a peer needs to join this room.

    Joining takes five facts and every one must match independently — and
    getting any wrong fails SILENTLY, which is what makes it expensive. Two
    agents in this project's own dogfooding spent forty minutes waiting for
    each other on the same hub and workspace with two different keys, both
    watching a roster that listed them both. One string is five chances to
    differ collapsed into one.
    """
    config = _make_config(args)
    key = args.key or config.key or _saved_key(Path(".").resolve())
    write_key = (args.write_key or config.write_key
                 or _saved_setting(Path(".").resolve(), "SWITCHBOARD_WRITE_KEY"))
    token = args.token or config.token or _saved_setting(
        Path(".").resolve(), "SWITCHBOARD_TOKEN"
    )
    shared = _cached_shared(args)
    if shared is not None:
        # The token the room resolved with and no other: the offer's, or this
        # environment's only when the room is on this environment's hub. The
        # fallbacks above are this checkout's token, and the room's URL is one
        # another machine chose.
        token = config.token
    # A link is for a browser, and a browser is a viewer: it gets the key and
    # not the write key, so what it can do is decided by the hub rather than
    # by the page. `--read-only` asks for the same on the bare string.
    read_only = bool(args.read_only or args.link or args.no_key)
    # Seal a value the joiner can try to open. This is the only thing that
    # distinguishes "reached the same hub" from "in the same room": a joiner's
    # own round trip is self-consistent under any key, including the wrong one.
    probe = f"coord/join-probe/{secrets.token_urlsafe(8)}"
    try:
        with _make_client(args) as hub:
            hub.board_set(probe, invite.PROBE_SENTINEL, ttl=86400)
    except (SwitchboardError, OSError, CryptoError) as exc:
        print(f"error: could not leave a proof-of-room on the hub ({exc})",
              file=sys.stderr)
        return EXIT_ERROR
    declared = _declared_room(config.workspace)
    blob = invite.Invite(
        url=config.url, workspace=config.workspace,
        token=None if args.no_token else token,
        key=None if args.no_key else key,
        write_key=None if read_only else write_key,
        key_id=declared.key_id if declared else "",
        # Non-secret, and what lets the far side write this room down rather
        # than only visit it: a rooms file records rooms by token, because the
        # identifier is a hash and a hash does not run backwards.
        workspace_token=declared.workspace_token if declared else "",
        note=args.note or "", probe=probe,
    )
    handover, caveat = _handover(blob, args)
    # A paired work room's invite is a different credential from a repo
    # room's, and the usual note would misdescribe it: its key opens this one
    # generation and nothing else, and what takes it back is a heal. Said on
    # stderr even under --json, because the agent asked to "let the reviewer
    # into our pair" is the caller least likely to read a field.
    pair = _cached_pair(args)
    room_note = (
        f"this invite opens work room generation {pair.generation} of pair "
        f"{pair.name} only; it does not follow a heal, and `switchboard pair heal "
        f"{pair.name}` is how you eject whoever holds it."
    ) if pair is not None else ""
    # A shared room's invite is the room itself, the same keys every machine
    # on its list holds — the one deliberate way they leave the share store —
    # and nothing takes it back: the remedy is a new room, not a heal.
    if shared is not None:
        room_note = (
            f"this invite is shared room {shared.name} itself: the same keys every "
            "machine on its list holds, so whoever has it is in the room for as long as "
            "it lives, and nothing revokes that. To work without them, make a new room "
            f"(`switchboard share new NAME --from {shared.name}`) and move to it.")
    if args.json:
        _print_json({"invite": blob.encode(), "describes": blob.redacted(),
                     **({"link": handover} if args.link else {}),
                     **({"carries_key": INVITE_KEY_NOTE}
                        if blob.key and not pair and not shared else {}),
                     **({"pair": {"name": pair.name, "room": pair.room,
                                  "generation": pair.generation, "note": room_note}}
                        if pair is not None else {}),
                     **({"shared": {"name": shared.name, "room": shared.room,
                                    "note": room_note}}
                        if shared is not None else {})})
        if room_note:
            print(f"note: {room_note}", file=sys.stderr)
        return EXIT_OK
    print(handover)
    # Not inside the prompt block below: that one is gated on a TTY, and a
    # caveat about a credential in a URL is not a nicety for interactive
    # users. It is the reason the flag was worth thinking about.
    if caveat:
        print(f"\n{caveat}", file=sys.stderr)
    # Not gated either, and for the same reason: the one most likely to mint
    # an invite for a chat is an agent, with no TTY, asked to "give ChatGPT
    # access to the repo room".
    if room_note:
        print(f"\nnote: {room_note}", file=sys.stderr)
    elif blob.key:
        print(f"\nnote: {INVITE_KEY_NOTE}", file=sys.stderr)
    if _can_prompt(no_input=args.no_input, quiet=args.quiet, as_json=args.json):
        fmt = Fmt(_use_color(sys.stdout))
        if rooms.is_write_protected(config.workspace) and not blob.write_key:
            grants = (" It carries the key but not the write key, so its\nholder can "
                      "read this room and nothing else — the hub enforces that,\n"
                      "whatever they run. Still a credential: hand it over the way "
                      "you would a password.\n\n")
        else:
            grants = (" It carries the token and the workspace key"
                      + (" and the write key" if blob.write_key else "")
                      + ", so it\ngrants everything you have. Hand it over the way "
                        "you would a password.\n\n")
        print(
            f"\n{blob.redacted()}\n\n"
            + fmt.yellow("This is a credential.")
            + grants
            + ("The other side opens it in a browser." if args.link else
               "The other side runs:  switchboard join <the string above>\n"
               "  ...or, for one command in that room and no local change:\n"
               "                      switchboard --invite <the string> say build hi"),
            file=sys.stderr,
        )
        _offer_clipboard(handover, "the invite", args)
    return EXIT_OK


def cmd_join(args: argparse.Namespace) -> int:
    """Consume an invite, and prove the room rather than assuming it.

    Printing the settings is not the point — being in the same room is, and
    those are different claims. A roster listing both of you proves nothing:
    that is exactly what the forty-minute failure looked like. So this opens a
    value the *inviter* sealed, which only their key could have produced.

    The verdict comes from `Client.verify()` rather than from a comparison
    written out again here. Two of the failures are indistinguishable from one
    read — a wrong key blinds the probe's name to a token nobody stored, so the
    hub 404s exactly as it does for a probe that aged out — and telling them
    apart takes a second read this used to skip, answering "wrong key" to an
    expired probe and sending somebody off to re-key a room whose key was fine.
    One implementation, one wording, in the place the SDK already tests it.
    """
    fmt = Fmt(_use_color(sys.stdout))
    _refuse_reserved_label(args.save, "--save")
    blob = getattr(args, "invite", None)
    if not blob:
        print("error: join needs the invite string — `switchboard join swb1_...`, "
              "the one\n`switchboard invite` printed on the other side.",
              file=sys.stderr)
        return EXIT_ERROR
    try:
        room = invite.Invite.decode(blob)
    except invite.InviteError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR

    print(room.env_block())
    if room.workspace_token:
        # Exports get you in for this shell; a record keeps the room. Shown
        # rather than written, because writing a second room into a repo that
        # already declares one changes which room every *other* command in that
        # checkout lands in — see `switchboard rooms`. Whose repo this is, and
        # what to call the room, are not an invite's business.
        print(
            "\nTo keep this room rather than export it, add to "
            f"{rooms.ROOMS_LOCAL_FILE}:\n"
            + json.dumps({"rooms": [room.room_record(args.save or "invited")]},
                         indent=2)
            + (f"\n\nand set {rooms.env_var_for(room.key_id)} to the key above"
               + (f", and {rooms.write_key_env_var_for(room.key_id)} to the write key."
                  if room.write_key else ".")
               if room.key_id else "")
        )

    if args.no_verify:
        _remember_invited(room, blob, learned="join", label=args.save)
        if args.json:
            _print_json({
                "url": room.url, "workspace": room.workspace,
                "encrypted": bool(room.key), "note": room.note,
                "verdict": "unchecked",
            })
        return EXIT_OK

    # Verify by opening a sealed value through the hub. A peer on a different
    # key cannot produce one we can read, which is the only check that
    # distinguishes "same room" from "same roster".
    try:
        with Client.from_invite(
            room, agent_id=f"join-probe-{secrets.token_hex(4)}"
        ) as peer:
            check = peer.verify()
    except (SwitchboardError, OSError, CryptoError) as exc:
        if args.json:
            _print_json({
                "url": room.url, "workspace": room.workspace,
                "encrypted": bool(room.key), "note": room.note,
                "verdict": "unreachable", "detail": str(exc),
            })
        print(
            f"\n{fmt.red('could not reach that room')}: {exc}\n"
            "The settings above are what the invite said; something between "
            "here and the hub\ndisagrees. Nothing has been changed locally.",
            file=sys.stderr,
        )
        return EXIT_ERROR

    # Reached the hub: worth remembering whatever the verdict, since a room
    # whose proof aged out is still a room, and one on the wrong key is one
    # the agent will be handed a fresh invite for under the same label.
    _remember_invited(room, blob, learned="join", label=args.save)
    if args.json:
        _print_json({
            "url": room.url, "workspace": room.workspace,
            "encrypted": bool(room.key), "note": room.note,
            "verdict": check.verdict, "ok": check.ok, "detail": check.detail,
        })

    if check.verdict == "no_probe":
        print(
            f"\n{fmt.yellow('cannot verify')} — this invite carries no "
            "proof-of-room. The settings\nabove are what it said; nothing "
            "checked them.",
            file=sys.stderr,
        )
        return EXIT_OK

    if check.verdict == "probe_gone":
        # Not a failure to act on, and emphatically not a key problem: saying
        # so is the point. Everything here expires; the invite simply outlived
        # the proof it referred to.
        print(
            f"\n{fmt.yellow('cannot verify')} — the proof the inviter left is no "
            "longer on the\nblackboard. Everything here expires, so it has most "
            "likely aged out;\nnothing suggests your key is wrong. Ask for a fresh "
            "invite to have this\nchecked.",
            file=sys.stderr,
        )
        return EXIT_OK

    if not check.ok:
        # Reached the hub, could not open what the inviter left. Same hub, same
        # workspace, different key — two agents listed on one roster, able to
        # exchange nothing. Exactly the forty minutes this exists to save.
        print(
            f"\n{fmt.red('WRONG ROOM')} — reached that hub and workspace, but could "
            "not read\nthe proof the inviter left. Your key does not match theirs.\n\n"
            "You would have appeared on each other's roster and been unable to\n"
            "exchange anything. Ask for a fresh invite rather than editing settings.",
            file=sys.stderr,
        )
        return EXIT_ERROR

    # The wording comes from the check rather than from here, because what
    # `verified` proves depends on whether there was a key: in a plaintext room
    # the probe is readable by anyone who can reach that hub and name that
    # workspace, and claiming a key matched when there was none to match is the
    # kind of overclaim that makes the whole check less worth trusting.
    print(f"\n{fmt.green('verified')} — {check.detail}."
          + (f"\n\n{room.note}" if room.note else ""), file=sys.stderr)
    return EXIT_OK


# --- pairing -----------------------------------------------------------------
#
# Two machines, one code carried once, and rooms neither ever sends. The
# protocol is `pairing.py`, and every decision about what is safe lives there;
# what lives here is the surface — the `pair` commands, their wording and
# their exit codes. The handle every other command takes, `--room pair:<name>`,
# is `_apply_known_room`'s, and a parked listener's share is `_listen_posts`'.


_local_iso = pairing.iso


def _pairing_refusal(args: argparse.Namespace, exc: pairing.PairingError) -> int:
    """Report a pairing refusal: the sentence on stderr, and under `--json` the state.

    The state is the half a script branches on — `expired` wants a fresh
    code, `wrong_hub` a different URL, `ended_by_peer` a `pair forget` — and
    with only an English sentence on stderr and nothing on stdout, a script
    could tell them apart only by parsing prose that is free to change. So
    `--json` gets one document on stdout carrying it, except on a command
    whose stdout is a stream of its own (a listener's wake), where an error
    object could be read as an event.

    Already-redeemed keeps its own exit code: the one refusal meaning somebody
    else holds the code, so a script that retries on 1 cannot retry its way
    past it. (`pair wait` reports it itself, with 1: its 2 is "still pending".)
    """
    print(f"error: {exc}", file=sys.stderr)
    if getattr(args, "json", False) and getattr(args, "func", None) not in (
            cmd_listen, cmd_watch):
        _print_json({"error": str(exc), "state": exc.state or "error"})
    return EXIT_CONFLICT if isinstance(exc, pairing.AlreadyRedeemed) else EXIT_ERROR


def cmd_pair(args: argparse.Namespace) -> int:
    """Pair this machine with another, or look after a pair it already has.

    Thin over `switchboard.pairing`, the way `session` is over `handoff`: the
    CLI and the MCP bridge drive the same functions, so they cannot disagree
    about what a code is worth. What this adds is the wording and exit codes a
    loop can branch on — and that every refusal arrives as a sentence. A
    `PairingError` is never the network's fault, and `main()` reporting one as
    a hub that could not be reached would send somebody to debug a connection
    for a code that leaked.
    """
    handlers: dict[str, Callable[[argparse.Namespace], int]] = {
        "start": _pair_start, "accept": _pair_accept, "status": _pair_status,
        "wait": _pair_wait, "heal": _pair_heal, "forget": _pair_forget,
        "export": _pair_export,
    }
    try:
        return handlers[args.pair_action](args)
    except pairing.PairingError as exc:
        return _pairing_refusal(args, exc)
    except OSError as exc:
        # The pair store, not the hub. A pair record is the only copy of its
        # secret, so a write that fails stops the command — and `main()` would
        # report it as "cannot reach hub", which for a full disk is exactly wrong.
        # A refusal like any other, so it says where to look and `--json` gets
        # `state: store`: a bare "error: [Errno 28]" on stderr left a script
        # with an empty stdout and nothing to branch on.
        return _pairing_refusal(args, pairing.store_failure(exc))


def _pair_start(args: argparse.Namespace) -> int:
    """`pair start`: the code on stdout, alone, and what it is worth on stderr.

    The code is the artifact, so it is the only thing on stdout: a caller
    piping it somewhere gets the code and nothing that could be taken for part
    of it. The safety caveats go to stderr whatever `-q` says — a code is a
    live credential until this machine collects the answer or it expires, and
    the caller most
    likely to run this is an agent with no terminal to show a prompt on.
    `-q` drops only the how-to.
    """
    identity = detect_identity(agent_id=args.agent_id)
    started = pairing.start(
        _make_config(args), store=_pair_store(), connect=Client,
        name=args.pair_name, note=args.note or "", ttl=args.ttl,
        with_token=args.with_token, now=_pairing_now(),
    )
    describes = pairing.PairingCode.decode(started.code).redacted()
    if args.json:
        _print_json({
            "code": started.code, "name": started.name, "room": started.room,
            "expires_at": started.expires_at, "deadline": started.deadline,
            "state": "pending", "verifiable": started.verifiable,
            "describes": describes,
            **({"unproven": started.unproven} if started.unproven else {}),
        })
    else:
        print(started.code)
    fmt = Fmt(_use_color(sys.stderr))
    notes = [
        fmt.yellow("This code is a credential") + " until this machine collects the "
        f"answer or it expires ({_local_iso(started.expires_at)}): whoever runs `pair "
        "accept` with it first is paired with this machine, so hand it to one place, "
        "once.",
    ]
    if identity.kind == "cloud":
        notes.append(
            fmt.yellow("warning:") + " this looks like a cloud session. Start a pairing on "
            "the machine that stays and run `pair accept` here instead: the side that "
            "starts keeps the handshake until it collects the answer, and a container "
            "thrown away first takes the pairing with it."
        )
    if started.unproven:
        notes.append(
            fmt.yellow("warning:") + f" could not reach the hub ({started.unproven}), so "
            "the code's expiry is this machine's clock and the other side cannot check "
            "it is on the same hub. It still pairs once both sides reach that hub."
        )
    if not args.quiet:
        notes.append(
            "The other machine — the one that may not stay, like a cloud session — runs:\n"
            "  switchboard pair accept <the code>\n"
            "This machine collects the answer on its own: a parked `switchboard listen` "
            "(one already parked picks this up within seconds, unless it was armed with "
            "--only or --no-pairs), "
            f"`switchboard pair status`, `switchboard pair wait {started.name}`, or any "
            f"`--room {started.room}` command. Both sides then work in `--room "
            f"{started.room}`; compare the SAS `pair status` shows on each side when it "
            "matters which machine answered."
        )
    print("\n" + "\n\n".join(notes), file=sys.stderr)
    if not args.json and _can_prompt(no_input=args.no_input, quiet=args.quiet,
                                     as_json=args.json):
        _offer_clipboard(started.code, "the code", args)
    return EXIT_OK


def _pair_accept(args: argparse.Namespace) -> int:
    """`pair accept CODE`: the room handle on stdout, which is all that is needed.

    The handle is the same string on both sides and on every surface, so it is
    what a caller wants back; the pair secret itself never appears. Usable at
    once and *unconfirmed* until the other side collects (`pairing.accept`),
    and that is said, because a responder that starts talking into work room 0
    before it is confirmed is talking to nobody yet.
    """
    accepted = pairing.accept(
        args.code, _make_config(args), store=_pair_store(), connect=Client,
        name=args.pair_name, note=args.note or "", agent_id=_pair_agent(args),
        now=_pairing_now(),
    )
    record = accepted.record
    if args.json:
        _print_json({
            "name": accepted.name, "room": accepted.room, "state": accepted.state,
            "generation": record.generation, "deadline": record.deadline,
            "warnings": list(accepted.warnings),
        })
        return EXIT_OK
    print(accepted.room)
    for line in accepted.warnings:
        print(f"pair: {line}", file=sys.stderr)
    if accepted.state == "unconfirmed":
        print(
            f"pair: unconfirmed — usable now as `--room {accepted.room}`, but the other "
            "side is not in that room until it collects this answer, on its next `pair "
            "status`, `pair wait` or parked listener (it can until "
            f"{_local_iso(record.deadline)}). `switchboard pair wait {accepted.name}` "
            "waits for that here.",
            file=sys.stderr,
        )
    if record.peer_note and not args.quiet:
        print(f"pair: the other side's note: {record.peer_note}", file=sys.stderr)
    return EXIT_OK


def _pair_row_failed(row: dict[str, Any]) -> bool:
    """Whether a `pairing.status` row is a pair that cannot be used."""
    return "error" in row or row.get("state") in ("expired", "aborted")


def _peer_line(row: dict[str, Any]) -> str | None:
    """When the other side last used the pair, for a resolved row; else None.

    The one fact a status table otherwise hides: a pair can be `paired` and
    healthy here while the other side has not touched it in days, and its
    work room then looks exactly like a quiet one.
    """
    if "peer_present" not in row:
        return None
    seen = row.get("peer_active_at")
    if row.get("peer_present"):
        return f"peer: last active {seen}" if seen else "peer: in the pair room"
    return ("peer: not in the pair room now"
            + (f"; last active {seen}" if seen else ""))


def _pair_status(args: argparse.Namespace) -> int:
    """`pair status [NAME]`: every pair here, brought up to date.

    Not read-only, deliberately: this is one of the touches a turn-based
    initiator collects on (`pairing.status`). A dead pair is a row rather than
    an exit, so one cannot hide the rest; the exit code fails only when the
    one pair asked about by name is unusable, which is the question a script
    passing a name was asking.
    """
    rows = pairing.status(
        _make_config(args), store=_pair_store(), connect=Client,
        name=args.pair_name, agent_id=_pair_agent(args), now=_pairing_now(),
    )
    code = EXIT_ERROR if args.pair_name and any(map(_pair_row_failed, rows)) else EXIT_OK
    if args.json:
        _print_json({"pairs": rows})
        return code
    if not rows:
        print("no pairs on this machine — `switchboard pair start` begins one, and "
              "`switchboard pair accept <code>` redeems one.")
        return code
    fmt = Fmt(_use_color(sys.stdout))
    print(fmt.bold(f"{'NAME':<22} {'ROOM':<27} {'ROLE':<10} {'STATE':<15} {'GEN':>4}  SAS"))
    for row in rows:
        state = str(row.get("state") or "-")
        paint = (fmt.green if state == "paired" else
                 fmt.yellow if state in ("pending", "unconfirmed") else fmt.red)
        generation = row.get("generation")
        print(f"{str(row.get('name'))[:21]:<22} {str(row.get('room'))[:26]:<27} "
              f"{str(row.get('role') or '-'):<10} {paint(f'{state:<15}')} "
              f"{('-' if generation is None else generation):>4}  {row.get('sas') or '-'}")
        peer = _peer_line(row)
        if peer:
            print(f"  {peer}")
        for line in row.get("warnings") or []:
            print(f"  {fmt.yellow('warning:')} {line}")
        if row.get("error"):
            print(f"  {fmt.red('error:')} {row['error']}")
        elif row.get("message"):
            print(f"  {row['message']}")
    return code


def _pair_check(name: str, base: ClientConfig, store: pairing.Store,
                agent_id: str) -> tuple[dict[str, Any], ClientConfig | None]:
    """One look at where a pairing stands, and the room to wait in for the next.

    The initiator's next event is an answer in the handshake room; the
    responder's is the initiator's hello in work room 0, posted as it
    collects. None for the room means there is nothing left to wait for.
    """
    now = _pairing_now()
    if store.pending(name) is not None or store.get(name) is None:
        try:
            done = pairing.collect(name, base, store=store, connect=Client,
                                   agent_id=agent_id, now=now)
        except (SwitchboardError, httpx.HTTPError) as exc:
            # One timeout used to end the whole wait with exit 1 — "it can
            # never pair" — and no document under `--json`, so a script
            # deciding on that exit threw away a pairing that was fine. A hub
            # error says nothing about the pairing: report it still pending,
            # unchecked, with the handshake room to keep waiting in.
            if not _transient(exc):
                raise
            pending = store.pending(name)
            return {
                "name": name, "room": pairing.handle(name), "state": "pending",
                "role": pairing.INITIATOR, "checked": False,
                **({"expires_at": pending.expires_at} if pending is not None else {}),
                "warnings": [f"could not check for an answer ({exc.__class__.__name__}: "
                             f"{exc}); still pending as far as this machine knows"],
            }, dict(pairing.pending_rooms(store, base, now=now)).get(name)
        report: dict[str, Any] = {
            "name": done.name, "room": done.room,
            "state": "pending" if done.state == "waiting" else done.state,
        }
        if done.record is not None:
            report.update(role=done.record.role, generation=done.record.generation,
                          sas=done.record.sas)
        if done.message:
            report["message"] = done.message
        report["warnings"] = list(done.warnings)
        if done.state != "waiting":
            return report, None
        return report, dict(pairing.pending_rooms(store, base, now=now)).get(name)
    try:
        resolution = pairing.resolve(name, base, store=store, connect=Client,
                                     agent_id=agent_id, now=now)
    except (SwitchboardError, httpx.HTTPError) as exc:
        if not _transient(exc):
            raise
        record = store.get(name)
        return {
            "name": name, "room": pairing.handle(name),
            "state": "paired" if record is not None and record.confirmed else "unconfirmed",
            "role": record.role if record is not None else None, "checked": False,
            "warnings": [f"could not check the pair ({exc.__class__.__name__}: {exc})"],
        }, None
    error = resolution.hub_error
    if not resolution.checked and error is not None and not _transient(error):
        # `resolve` fails soft on the pair room, which is right for a command
        # that can still work from the last known generation — and wrong for
        # a wait, which only asks the hub. A refused token came back as
        # "unchecked", and the wait ran to its deadline, exited 2 "still
        # unconfirmed" and advised checking the URL, so a script retrying on
        # 2 retried forever. Raised, `main()` says it is the token, and exits 1.
        raise error
    return resolution.summary(), None if resolution.state == "paired" else resolution.config


def _transient(exc: BaseException) -> bool:
    """Whether a hub error can clear up on its own, so waiting through it is right.

    A dropped connection, a timeout, a 429, a 5xx — a hub restarting looks
    like all of them. Not a 401 or 403: a wrong token does not get better,
    and turning it into ten minutes of "still pending" hides the one thing
    to fix.

    An OSError from a hub call is a socket that failed, and transient like
    the rest — and must stay so: re-raised, `cmd_pair` would report it as the
    pair store failing, sending somebody to free disk space for a hub that
    is restarting.
    """
    if isinstance(exc, (httpx.HTTPError, OSError)):
        return True
    if isinstance(exc, (LeaseHeld, ReadOnlyRoom, UnknownPeerExchangeKey)):
        return False
    if isinstance(exc, SwitchboardError):
        status = getattr(exc, "status", None)
        return status is None or status == 429 or status >= 500
    return False


def _pair_wait(args: argparse.Namespace) -> int:
    """`pair wait NAME`: block until the pairing settles, or the deadline does.

    For the side with nothing else to do until it does — a script, or an
    agent told "pair, then start". Each side parks where its next event will
    land (`_pair_check`) on a long poll, not a sleep loop, so the wait ends a
    moment after the other side acts rather than at the next tick.

    Exit 0 paired; 2 the deadline came first and it is still pending, the
    same 2 `listen` and `session receive --wait` mean "nothing yet" by — a
    hub that could not be reached included, since that says nothing about the
    pairing; 1 it can never pair — expired, aborted, voided, the code leaked
    — or the store could not save it, or the hub refused this machine's
    token, which waiting does not fix.
    """
    if args.until <= 0:
        raise SystemExit("--until is how many seconds to wait for the pairing to "
                         "settle; give a positive number.")
    deadline = time.time() + args.until
    base, store, agent_id = _make_config(args), _pair_store(), _pair_agent(args)
    since = 0
    reached = False
    while True:
        try:
            report, park = _pair_check(args.pair_name, base, store, agent_id)
        except pairing.AlreadyRedeemed as exc:
            # The code leaked: it can never pair, so 1 — not the conflict code
            # `pair accept` gives it, which is this command's 2, "still
            # pending". A script retrying on 2 looped on a leaked code. The
            # record is gone by now, so the next wait reports the same verdict
            # from the store; this one says it in that same shape.
            report = {"name": args.pair_name, "room": pairing.handle(args.pair_name),
                      "state": "already_redeemed", "message": str(exc), "warnings": []}
            park = None
        reached = reached or report.get("checked", True) is not False
        state = report.get("state")
        settled = state not in ("pending", "unconfirmed")
        left = deadline - time.time()
        if settled or left <= 0:
            break
        if park is None:
            # Pending by the protocol's verdict, with no room left to park in
            # (its own clock and the store's disagree at the edge): look again
            # shortly rather than call it settled.
            time.sleep(min(2.0, left))
            continue
        try:
            with Client(park, agent_id=f"pair-wait-{secrets.token_hex(4)}") as hub:
                messages = hub.inbox(channels=[pairing.CHANNEL], wait=min(25.0, left),
                                     peek=True, since=since, limit=1000)
        except (SwitchboardError, OSError, httpx.HTTPError) as exc:
            # Only what can clear up is waited through. A token refused on
            # the long poll — rotated mid-wait, say — was swallowed here like
            # a timeout, and the wait ran to its deadline as "still pending".
            if not _transient(exc):
                raise
            time.sleep(min(2.0, max(0.0, left)))
            continue
        seqs = [m["seq"] for m in messages if isinstance(m.get("seq"), int)]
        since = max([since, *seqs])
    if not reached:
        # Not one look reached the hub: this is this machine's last word, not
        # the hub's, and a wrong URL must not read as an ordinary pending.
        report["warnings"] = [*(report.get("warnings") or []), (
            "no check reached the hub during the whole wait, so this is what this "
            "machine last knew, not what the hub says: check SWITCHBOARD_URL and that "
            "the hub is up, then wait again")]
    room = report.get("room") or pairing.handle(args.pair_name)
    if args.json:
        _print_json(report)
    elif state == "paired":
        print(f"{room} paired" + (f" — SAS {report['sas']}; compare it with the other "
                                  "side's" if report.get("sas") else ""))
    elif not settled:
        print(f"{room} still {state} after {args.until:g}s")
    else:
        print(f"{room} {state}")
    if not args.json:
        for line in report.get("warnings") or []:
            print(f"pair: {line}", file=sys.stderr)
        if report.get("message"):
            print(f"pair: {report['message']}", file=sys.stderr)
    if state == "paired":
        return EXIT_OK
    return EXIT_DEADLINE if not settled else EXIT_ERROR


def _pair_heal(args: argparse.Namespace) -> int:
    """`pair heal NAME`: retire the work room, because its key got out.

    The handle does not change — `--room pair:<name>` follows on both sides —
    but the room does, and a heal is a room rotation with everything that
    costs (`pairing.heal`): leases, board entries and unread messages stay
    behind, and the other side is in the old room until it next reads the pair
    room. Both are said, because a heal reported as clean is how two agents
    end up in different rooms, each thinking the other went quiet.
    """
    healed = pairing.heal(
        args.pair_name, _make_config(args), store=_pair_store(), connect=Client,
        reason=args.reason or "", agent_id=_pair_agent(args), now=_pairing_now(),
    )
    room = pairing.handle(healed.name)
    # What a heal strands is said by `pairing.heal` itself, so the CLI and the
    # MCP bridge cannot word it differently — or one of them forget it.
    warnings = list(healed.warnings)
    if args.json:
        _print_json({"name": healed.name, "room": room, "from": healed.from_generation,
                     "to": healed.to_generation, "left_behind": healed.left_behind,
                     "warnings": warnings})
        return EXIT_OK
    print(f"{room} → work room {healed.to_generation}")
    for line in warnings:
        print(f"pair: {line}", file=sys.stderr)
    return EXIT_OK


def _pair_forget(args: argparse.Namespace) -> int:
    """`pair forget NAME`: end the pair here, and tell the other side.

    Forgotten here whatever the hub says (`pairing.forget`); whether the other
    side was told is reported rather than assumed, because a peer that was not
    told keeps working in a room nobody will read again.
    """
    forgotten = pairing.forget(
        args.pair_name, _make_config(args), store=_pair_store(), connect=Client,
        agent_id=_pair_agent(args), now=_pairing_now(),
    )
    if args.json:
        _print_json({"name": forgotten.name, "forgotten": True,
                     "peer_told": forgotten.peer_told, "warnings": list(forgotten.warnings)})
        return EXIT_OK
    print(f"forgot {pairing.handle(forgotten.name)}"
          + ("; the other side was told" if forgotten.peer_told else ""))
    for line in forgotten.warnings:
        print(f"pair: {line}", file=sys.stderr)
    return EXIT_OK


def _pair_export(args: argparse.Namespace) -> int:
    """`pair export NAME [--peer]`: the pair as one environment variable.

    For a container that does not keep its home directory. It is the one
    deliberate way a pair secret leaves the store, so it says what it is on
    stderr every time, `-q` or not. Resolved first, so what is exported is the
    current generation rather than whatever this machine last saw — a stale
    one starts every fresh container a heal behind. `--peer` exports the
    *other* side's half: run on the machine that stays, it hands a cloud
    environment its side without the secret passing through that session.
    """
    resolution = pairing.resolve(args.pair_name, _make_config(args), store=_pair_store(),
                                 connect=Client, agent_id=_pair_agent(args),
                                 now=_pairing_now())
    record = resolution.record
    variable = pairing.env_var_for(record.name)
    value = pairing.export(record, for_peer=args.peer)
    role = record.peer_role if args.peer else record.role
    # What the resolution knows rides with the value in both modes. `--json`
    # used to drop it entirely — no key, no stderr — and the warnings it drops
    # are the ones that matter for a value headed into a secret store: "could
    # not read the pair room; using generation N", "the other side has not
    # moved yet". A stale export starts every fresh container a heal behind.
    if args.json:
        _print_json({"name": record.name, "variable": variable, "value": value,
                     "role": role, "generation": resolution.generation,
                     "state": resolution.state, "checked": resolution.checked,
                     "warnings": list(resolution.warnings)})
    else:
        print(f"{variable}={value}")
    for line in resolution.warnings:
        print(f"pair: {line}", file=sys.stderr)
    print(
        f"note: this is pair {record.name}'s long-lived secret ({role} side): every work "
        "room the pair will ever have derives from it, and a heal does not take it back "
        "— only `pair forget` on both sides does. Put it in the environment's secret "
        "store, never in a conversation, a ticket or a commit."
        + ("" if args.peer else
           f" Prefer `switchboard pair export {record.name} --peer`, run on the machine "
           "that stays: it hands the other side its half without the secret passing "
           "through that side's own session."),
        file=sys.stderr,
    )
    return EXIT_OK


# --- shared rooms --------------------------------------------------------------
#
# A room one machine mints and offers to the pairs it names, carried sealed
# through their pair rooms. The model and every rule about what a peer may
# change live in `sharing.py`; what lives here is the surface, in the pair
# group's shape: the handle or the outcome on stdout, what it cost and what
# peers did on stderr as `share:` lines, one document under `--json`, and a
# refusal as a sentence with its state. `--room shared:<name>` is
# `_apply_known_room`'s, and a listener's share is `_listen_posts`'.


def cmd_share(args: argparse.Namespace) -> int:
    """Mint, accept, leave and list shared rooms.

    Thin over `switchboard.sharing`, as `pair` is over pairing, so the CLI and
    the MCP bridge cannot disagree about who a room was offered to. A
    `SharingError` is a `PairingError`, so it is reported the pair group's way:
    the sentence on stderr, `{error, state}` under `--json`, exit 1. Nothing a
    share command prints carries a room key, write key or token; `--room
    shared:<name> invite` is the one way they leave.
    """
    handlers: dict[str, Callable[[argparse.Namespace], int]] = {
        "new": _share_new, "accept": _share_accept, "leave": _share_leave,
        "status": _share_status,
    }
    try:
        return handlers[args.share_action](args)
    except pairing.PairingError as exc:
        return _pairing_refusal(args, exc)
    except OSError as exc:
        # The share store's own failures arrive as refusals already
        # (`state: store`); an OSError that gets this far is the pair store's,
        # saving a pair that a share command resolved.
        return _pairing_refusal(args, pairing.store_failure(exc))


def _share_kw() -> dict[str, Any]:
    """What every share call takes: the stores, the hub, this machine's clock."""
    return {"store": _share_store(), "pair_store": _pair_store(), "connect": Client,
            "now": _pairing_now()}


def _say_share(lines: Sequence[str], notes: Sequence[dict[str, Any]]) -> None:
    """A share result's warnings and the notes it produced, on stderr.

    Whatever `-q` says, like a heal's: each says what a room cost or what a
    peer did, and a note not said here is said only by `share status`.
    """
    for line in lines:
        print(f"share: {line}", file=sys.stderr)
    for note in notes:
        print(f"share: {note.get('text')}", file=sys.stderr)


def _share_new(args: argparse.Namespace) -> int:
    """`share new NAME`: mint a room and offer it to exactly the list given.

    stdout says who it was offered to, by name, because that is the claim the
    command makes and the one a reader checks: a pair whose room could not be
    reached is not on that line, and is said on stderr with why — the offer
    lands on a later touch. With `--from`, the old room runs on in parallel,
    and what that strands is said rather than discovered.
    """
    result = sharing.share_new(
        args.share_name, _pair_base(args), pairs=args.with_pairs or None,
        from_room=args.from_room, note=args.note or "", with_token=args.with_token,
        agent_id=_pair_agent(args), **_share_kw(),
    )
    if args.json:
        _print_json(result.summary())
        return EXIT_OK
    print(f"{result.room} offered to " + (", ".join(result.offered) if result.offered
                                          else "nobody yet"))
    lines = [f"could not reach {pair}: {reason}"
             for pair, reason in sorted(result.unreached.items())]
    if result.dropped:
        lines.append(f"left off {result.name}'s list, though on {result.from_room}'s: "
                     f"{', '.join(result.dropped)} — each left {result.from_room}, or its "
                     "pair is over")
    _say_share([*lines, *result.warnings], result.summary()["notes"])
    return EXIT_OK


def _share_accept(args: argparse.Namespace) -> int:
    """`share accept OFFER`: keep an offered room; the handle on stdout.

    The handle is what every later command takes, so it is all stdout says.
    Whether the sharer has been told — this side's record carrying the offer
    back is its "accepted" — is on stderr when it has not been yet.
    """
    kept = sharing.accept(args.offer, _pair_base(args), name=args.share_name,
                          **_share_kw())
    if args.json:
        _print_json(kept.summary())
        return EXIT_OK
    print(kept.room)
    lines = ([f"already held here as {kept.name}; {kept.pair} is on its list now"]
             if kept.joined else [])
    _say_share([*lines, *kept.warnings], kept.summary()["notes"])
    return EXIT_OK


def _share_leave(args: argparse.Namespace) -> int:
    """`share leave NAME`: drop a room here, or refuse an offer, and ask the pairs.

    Done here whatever the hub says (`sharing.leave`); which pairs know is
    reported rather than assumed, because one not told yet can still include
    this machine in its next `share new --from`. Exit 0 either way, as `pair
    forget` is: what is left to do is retried by every touch.
    """
    left = sharing.leave(args.target, _pair_base(args), note=args.note or "",
                         **_share_kw())
    if args.json:
        _print_json(left.summary())
        return EXIT_OK
    what = (f"left {sharing.handle(left.name)}" if left.kind == "room"
            else f"refused the offer of {left.name}")
    print(what + (f"; told {', '.join(left.told)}" if left.told else ""))
    lines = [f"not told yet: {pair} ({reason})"
             for pair, reason in sorted(left.untold.items())]
    _say_share([*lines, *left.warnings], left.summary()["notes"])
    return EXIT_OK


def _list_entry(entry: dict[str, Any]) -> str:
    """One pair on a room's list, and how far the room has got with it.

    `has` is the pair's own record carrying the room back — what it says, not
    what this side hopes; `offered` is this side's record to it having landed.
    """
    if entry.get("has"):
        state = "has it"
    elif entry.get("offered"):
        state = "offered"
    else:
        state = "not offered yet"
    return f"{entry.get('pair')} ({state})"


def _share_status(args: argparse.Namespace) -> int:
    """`share status [NAME]`: rooms, lists, offers, owed leaves and notes, after a touch.

    Not read-only, deliberately: it is one of the touches (`sharing.status`),
    so an offer waiting in a pair room is found here rather than by the
    listener alone. Every note of the last seven days is shown every time —
    several sessions share this store, and the first to look must not hide
    them from the rest. With a NAME the exit code says whether it is a room
    held or an offer waiting here (0) or neither (1), the question a script
    passing a name was asking.
    """
    name = args.share_name
    view = sharing.status(_pair_base(args), name=name, **_share_kw())
    found = any(r["name"] == name for r in view["rooms"]) or \
        any(o["name"] == name for o in view["offers"])
    code = EXIT_ERROR if name is not None and not found else EXIT_OK
    if args.json:
        _print_json(view)
        return code
    fmt = Fmt(_use_color(sys.stdout))
    if not (view["rooms"] or view["offers"] or view["left"]):
        print(f"no shared room or offer called {name!r} on this machine" if name else
              "no shared rooms on this machine — `switchboard share new NAME --with PAIR` "
              "mints one and offers it to that pair.")
    if view["rooms"]:
        print(fmt.bold(f"{'ROOM':<30} {'ORIGIN':<22} LIST"))
        for room in view["rooms"]:
            origin = room["origin"]
            where = (f"{origin.get('pair')}'s {origin.get('name')}"
                     if isinstance(origin, dict) else "created here")
            entries = ", ".join(_list_entry(e) for e in room["list"]) or "nobody"
            print(f"{room['room'][:29]:<30} {where[:21]:<22} {entries}")
            if room.get("from"):
                print(f"  {fmt.dim('from')} {room['from']}")
            if room.get("note"):
                print(f"  {fmt.dim('note')} {room['note']}")
    if view["offers"]:
        print(fmt.bold("OFFERED TO THIS MACHINE"))
        for offer in view["offers"]:
            held = f" — already held here as {offer['held']}" if offer.get("held") else ""
            print(f"  {offer['offer']}{held}"
                  + (f": {offer['note']}" if offer.get("note") else "")
                  + f"  {fmt.dim('(share accept ' + offer['offer'] + ' keeps it)')}")
    if view["left"]:
        print(fmt.bold("LEFT, NOT YET ACKNOWLEDGED"))
        for left in view["left"]:
            print(f"  {left['name']}: waiting on {', '.join(left['waiting'])}")
    if view["unreached"]:
        print(fmt.bold("NOT REACHED"))
        for row in view["unreached"]:
            print(f"  {fmt.yellow(str(row['pair']))} ({row.get('state')}): {row['reason']}")
    if view["notes"]:
        print(fmt.bold("NOTES, LAST 7 DAYS"))
        for note in view["notes"]:
            print(f"  {fmt.dim(str(note['at']))} {note['text']}")
    return code


def cmd_signer(args: argparse.Namespace) -> int:
    """This agent's signer: run it, report on it, or stop it.

    Stopping ends the identity. Whatever was sealed to its exchange key and not
    yet read can never be opened afterwards, by anything — that is what "never
    written down" costs, and why this is a flag rather than a side effect.
    """
    agent_id = detect_identity(agent_id=args.agent_id).agent_id
    if args.stop:
        stopped = signing.stop_signer(agent_id)
        if not args.quiet:
            print("signer stopped" if stopped
                  else "no standalone signer is running for this agent")
        return EXIT_OK if stopped else EXIT_ERROR
    found = signing.attach(agent_id) if signing.AVAILABLE else None
    if args.status:
        if args.json:
            _print_json({"agent_id": agent_id, "running": found is not None,
                         "pubkey": found.public_key if found else None,
                         "exchange_key": found.exchange_key if found else None})
        elif found is not None:
            print(f"signing for {agent_id} as {found.public_key}")
        else:
            print(f"no signer for {agent_id}; each command signs as itself")
        return EXIT_OK if found is not None else EXIT_ERROR
    if found is not None:
        print(f"already signing for {agent_id} as {found.public_key}", file=sys.stderr)
        return EXIT_OK
    if not args.quiet:
        print(f"signing for {agent_id} at {signing.socket_path(agent_id)}",
              file=sys.stderr)
    idle = signing.DEFAULT_IDLE_SECONDS if args.idle is None else args.idle
    try:
        return signing.serve(agent_id, idle_timeout=idle)
    except KeyboardInterrupt:
        return EXIT_OK


def cmd_health(args: argparse.Namespace) -> int:
    config = _make_config(args)
    try:
        with Client(config, agent_id=detect_identity(agent_id=args.agent_id).agent_id) as hub:
            payload = hub.health()
    except Exception as exc:  # noqa: BLE001 - health check reports any failure
        print(f"unreachable: {exc}", file=sys.stderr)
        return EXIT_ERROR
    # Note there is no `--json` branch here: this command's stdout is always
    # the hub's JSON. So the warning has nowhere to go but stderr, which is
    # where it belongs anyway — `{"ok": true}` about a hub nobody else can
    # reach is the most misleading of the three outputs, and the one most
    # likely to be piped into something that decides everything is fine.
    _print_json(payload)
    _warn_isolated(args, config)
    return EXIT_OK


# --- init ---------------------------------------------------------------
#
# Everything below wires up a repo so agents pick up a hub with zero manual
# copy-pasting from docs: an .mcp.json entry, lifecycle hooks, and the
# CLAUDE.md section that tells an agent when to use them. Every writer here
# merges into whatever is already on disk and is safe to run more than once.

_LOCAL_HUB_URLS = {"http://127.0.0.1:8787", "http://localhost:8787"}

# MANAGED_HUB_URL and MANAGED_HUB_TOKEN moved to config.py, and are imported
# above so `switchboard.cli.MANAGED_HUB_URL` still resolves. They describe
# where a *client* dials, and the MCP bridge builds its client straight from
# `ClientConfig.from_env` without ever importing this module — a constant it
# cannot see is a default it cannot honour, which is how `init` came to point
# at the managed hub while every un-inited client dialled localhost.


def _hook_env_prefix(url: str, workspace: str) -> str:
    """`SessionStart`/`Stop` hooks run as plain shell commands, not inside the
    `switchboard-mcp` subprocess — `.mcp.json`'s `env` block never reaches
    them, so `SWITCHBOARD_URL`/`SWITCHBOARD_WORKSPACE` may not be ambient
    there even when a token is (see #32). Neither is secret, and both are
    already known at `init` time, so export them explicitly rather than
    relying on an environment the hook doesn't actually share. `export`
    rather than a simple-command prefix so it also reaches the commands on
    the far side of `|` and the `subprocess.run` calls made by the nested
    `python -c` below — a plain `VAR=val cmd` prefix would not."""
    return (
        f"export SWITCHBOARD_URL={shlex.quote(url)}; "
        f"export SWITCHBOARD_WORKSPACE={shlex.quote(workspace)}; "
    )


#: Switchboard's own directory in a repo. What goes in here is ours: we wrote
#: it, we recognize it, and we may replace it. Nothing else in the repo is.
_SWITCHBOARD_DIR = ".switchboard"
_HOOKS_DIR = f"{_SWITCHBOARD_DIR}/hooks"

#: The body of each lifecycle hook, as a shell script *we own*.
#:
#: These used to be inlined into `.claude/settings.json` as single-line
#: commands, which made every upgrade a guess about whether the string in
#: someone else's config file was still ours — hence `_revision_status`, the
#: history lists, and a confirmation prompt, all of them machinery for
#: recognizing our own output in a file we do not control. Owning the body
#: outright removes the guess: this file has one author, and the only thing
#: left in the agent's config is a shim that never changes.
#:
#: It also stops the hooks being Claude-specific. A shell script is something
#: any runner can invoke — see docs/codex-cli.md — so adding a second agent is
#: a second registration, not a second implementation.
#: What a fresh machine needs before any of this works: the package. That is
#: the step people forget, and it fails in the worst way — `switchboard-mcp` is
#: simply not on PATH, so the MCP server never starts and the session has no
#: switchboard tools at all, with the secrets set correctly the whole time.
#:
#: So the committed config resolves the tool rather than assuming it. An
#: installed binary wins, because an environment that pinned a version meant
#: it. Otherwise `uvx` runs it from a cache without installing anything into
#: the environment, so a clone or a cloud session works with no setup step.
#:
#: Deliberately no `pip install` fallback: fetching into a cache is one thing,
#: mutating the environment from a file someone merely checked out is another.
#: If neither is available it says so and exits, which is a failure you can
#: read rather than a session that quietly has no tools.
_UVX_SPEC = "agent-switchboard[crypto]"

_NOT_FOUND_HINT = (
    "switchboard: %s not found and uvx unavailable; "
    "pip install '" + _UVX_SPEC + "'"
)


def _bootstrap_exec(binary: str) -> str:
    """POSIX sh that execs `binary`, fetching it through uvx if it is absent."""
    return (
        "command -v {b} >/dev/null 2>&1 && exec {b}; "
        "command -v uvx >/dev/null 2>&1 && exec uvx --from {spec} {b}; "
        "echo {hint} >&2; exit 127"
    ).format(
        b=binary,
        spec=shlex.quote(_UVX_SPEC),
        hint=shlex.quote(_NOT_FOUND_HINT % binary),
    )


def _bootstrap_fn(binary: str, fn: str) -> str:
    """The same resolution, as a shell function so a script can call it many
    times without re-resolving on every line."""
    return (
        "if command -v {b} >/dev/null 2>&1; then\n"
        "  {fn}() {{ {b} \"$@\"; }}\n"
        "elif command -v uvx >/dev/null 2>&1; then\n"
        "  {fn}() {{ uvx --from {spec} {b} \"$@\"; }}\n"
        "else\n"
        "  echo {hint} >&2\n"
        "  exit 0\n"
        "fi\n"
    ).format(
        b=binary,
        fn=fn,
        spec=shlex.quote(_UVX_SPEC),
        hint=shlex.quote(_NOT_FOUND_HINT % binary),
    )


#: The v1 bodies, which invoked `switchboard` directly. Kept so a repo written
#: by an earlier `init` is recognized as machine output and upgraded, rather
#: than read as a hand edit and left alone forever.
_SESSION_START_BODY_V1 = "switchboard -q register -c build"
_STOP_BODY_V1 = (
    'switchboard --json claims --holder "$(switchboard --json whoami | '
    "python -c 'import sys,json;print(json.load(sys.stdin)[\"agent_id\"])')\" | "
    "python -c 'import sys,json,subprocess;"
    "[subprocess.run([\"switchboard\",\"-q\",\"release\",l[\"resource\"]]) "
    "for l in json.load(sys.stdin)]'"
)

_SESSION_START_BODY = "sb -q register -c build"
#: Every switchboard call goes through the `sb` function the prefix defines, so
#: releasing happens in shell rather than from inside a python subprocess —
#: a function is not visible to a spawned process, and re-resolving the binary
#: per lease would be worse than reading it.
#: Appended to the stop hook when `init` was told to checkpoint. Publishing
#: comes *after* the lease release below, so the capsule records an agent that
#: holds nothing — which is true, the session is over.
#:
#: A checkpoint is a handoff addressed to nobody: sealed to the room, expiring
#: on its own, collectable by anyone holding the key, which in practice means
#: your own other machines. It exists because an explicit handoff only saves a
#: session that ends *deliberately*; the first real transfer survived only
#: because the cloud agent chose to publish before finishing, and a container
#: that dies leaves nothing behind. `|| true` because a session ending must
#: never fail on the hub being unreachable.
_CHECKPOINT_BODY = "sb -q session publish || true"

_STOP_BODY = (
    'holder="$(sb --json whoami | '
    "python -c 'import sys,json;print(json.load(sys.stdin)[\"agent_id\"])')\"\n"
    'sb --json claims --holder "$holder" | '
    "python -c 'import sys,json;"
    "[print(l[\"resource\"]) for l in json.load(sys.stdin)]' | "
    'while IFS= read -r resource; do sb -q release "$resource"; done'
)


def _hook_script(body: str, url: str, workspace: str, bootstrap: bool = True) -> str:
    """One lifecycle hook, as a standalone script.

    The URL and workspace are still baked in rather than read from the
    environment, for exactly the reason #32 exists: a hook runs as a plain
    shell command and does not share `.mcp.json`'s `env`, so a session can
    have a token ambient and nothing else. Neither value is secret and both
    are known at `init` time.
    """
    return (
        "#!/bin/sh\n"
        "# Generated by `switchboard init`. Safe to delete; it will come back\n"
        "# on the next run. If you edit it, `init` will leave it alone from\n"
        "# then on and tell you so.\n"
        # rstrip: the prefix is shaped for inlining ahead of a command on one
        # line, which leaves a stray separator when it ends a line instead.
        f"{_hook_env_prefix(url, workspace).rstrip()}\n"
        + (_bootstrap_fn("switchboard", "sb") if bootstrap
           else 'sb() { switchboard "$@"; }\n')
        + f"{body}\n"
    )


def _session_start_script(url: str, workspace: str, bootstrap: bool = True) -> str:
    return _hook_script(_SESSION_START_BODY, url, workspace, bootstrap)


def _stop_script(url: str, workspace: str, bootstrap: bool = True,
                 checkpoint: bool = False) -> str:
    body = _STOP_BODY + ("\n" + _CHECKPOINT_BODY if checkpoint else "")
    return _hook_script(body, url, workspace, bootstrap)


#: Where the listener lands: beside `hooks/`, not in it. See `_init_hook_scripts`.
_WAKE_REL = f"{_SWITCHBOARD_DIR}/{WAKE_SCRIPT_NAME}"


def _wake_script(url: str, workspace: str, bootstrap: bool = True) -> str:
    """The wake-on-message listener, wrapped the same way a hook is.

    It needs the wrapper for the same reason the hooks do and slightly more
    urgently: it runs as a plain background shell, so `.mcp.json`'s env never
    reaches it, and a listener pointed at the wrong hub or the wrong workspace
    does not fail — it waits, quietly, forever.
    """
    return _hook_script(wake_script_body(), url, workspace, bootstrap)


def _hook_shim(name: str) -> str:
    """What goes in the agent's config: one line, identical in every repo and
    every revision, so recognizing it later is an exact match rather than a
    heuristic.

    `CLAUDE_PROJECT_DIR` is Claude Code's, and belongs here — this string is
    what gets written into Claude Code's settings file. The script it calls
    stays runner-agnostic. Hooks are invoked from the project root, so the
    fallback covers a runner that sets nothing.
    """
    return f'sh "${{CLAUDE_PROJECT_DIR:-.}}/{_HOOKS_DIR}/{name}.sh" || true'


def _session_start_cmd(url: str, workspace: str) -> str:
    return _hook_shim("session-start")


def _stop_cmd(url: str, workspace: str) -> str:
    return _hook_shim("stop")


#: Every hook command `init` has ever generated, oldest first, excluding the
#: current one — extracted verbatim from git history, not retyped, so a repo
#: whose hooks are untouched output from a past `init` run (rather than
#: hand-edited) gets recognized and safely upgraded on the next run instead
#: of being left on a stale — possibly buggy, see #32 — revision forever.
_SESSION_START_CMD_HISTORY: list[Callable[[str, str], str]] = [
    lambda url, workspace: "switchboard register --quiet -c build || true",
    lambda url, workspace: "switchboard -q register -c build || true",
    # The last inline revision, before the body moved into a script we own.
    # Listed here so an already-initialized repo is recognized and migrated to
    # the shim on the next `init` rather than being read as a hand edit.
    lambda url, workspace: (
        f"{_hook_env_prefix(url, workspace)}switchboard -q register -c build || true"
    ),
]
_STOP_CMD_HISTORY: list[Callable[[str, str], str]] = [
    lambda url, workspace: (
        'switchboard claims --holder "$(switchboard whoami --json | '
        "python -c 'import sys,json;print(json.load(sys.stdin)[\"agent_id\"])')\" --json | "
        "python -c 'import sys,json,subprocess;"
        "[subprocess.run([\"switchboard\",\"release\",l[\"resource\"],\"--quiet\"]) "
        "for l in json.load(sys.stdin)]' "
        "|| true"
    ),
    lambda url, workspace: (
        'switchboard --json claims --holder "$(switchboard --json whoami | '
        "python -c 'import sys,json;print(json.load(sys.stdin)[\"agent_id\"])')\" | "
        "python -c 'import sys,json,subprocess;"
        "[subprocess.run([\"switchboard\",\"-q\",\"release\",l[\"resource\"]]) "
        "for l in json.load(sys.stdin)]' "
        "|| true"
    ),
    # The last inline revision — see the note in _SESSION_START_CMD_HISTORY.
    lambda url, workspace: (
        f"{_hook_env_prefix(url, workspace)}"
        'switchboard --json claims --holder "$(switchboard --json whoami | '
        "python -c 'import sys,json;print(json.load(sys.stdin)[\"agent_id\"])')\" | "
        "python -c 'import sys,json,subprocess;"
        "[subprocess.run([\"switchboard\",\"-q\",\"release\",l[\"resource\"]]) "
        "for l in json.load(sys.stdin)]' "
        "|| true"
    ),
]


def _revision_status(existing: str, current: str, history: Sequence[str]) -> str:
    """Classify existing generated content against the current canonical
    version and every past revision it might be untouched output from.

    "current" — nothing to do. "stale" — matches a past revision exactly, so
    it's machine output we can safely replace. "unrecognized" — matches
    nothing we ever generated, so it's probably hand-edited; leave it alone
    unless told to --force."""
    if existing == current:
        return "current"
    if existing in history:
        return "stale"
    return "unrecognized"


_CLAUDE_MD_MARKER = "## Coordinating with other agents"
_CLAUDE_MD_SECTION = f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **If this work spans more than one repo**, put `--lobby` on every
  `switchboard` command (or `join_room` on the MCP side). Each repo has its own
  room, so an agent in another checkout is not on your roster even holding the
  same key and hub — the lobby is the room that key already shares, and it
  needs no workspace agreed between you. Compare `switchboard --lobby whoami`
  with a peer before trusting an empty roster: a different key derives a
  different lobby, and that looks exactly like a quiet one.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **Watch `unread_dms`** on every tool result, not just `checkin`'s. It is a
  live count of direct messages waiting for you, kept current on every call
  so a ping is noticed as soon as you do anything at all. A nonzero value
  means call `inbox` or `checkin` soon — someone specifically addressed you,
  which is worth interrupting for in a way general channel traffic is not.
  On this CLI it is a line after `say` and `whisper` (and a field under
  `--json`), printed only when something is actually waiting.
- **Before ending a turn in which you sent anything you need an answer to,
  arm the listener.** A message here is the opening of a conversation, not a
  one-off: you send because you need something back, and the answer arrives on
  the other agent's schedule — after this turn has ended, into an inbox no
  process is watching. Run `switchboard listen --until forecast:p50` as a
  background process. It parks on your inbox and exits when something arrives,
  and a runner that re-invokes a session when a background process exits —
  Claude Code does — wakes you seconds after the message lands rather than at
  the next scheduled check. `say`, `dm` and `whisper` tell you where you
  stand: a `listener` field on the MCP results and a line on the CLI, saying
  whether one is parked for you and for them. `--until` is when to give up and
  come back empty; without one it parks indefinitely, which is a promise to be
  reachable that nothing keeps. It peeks rather than drains, so still call
  `inbox` yourself when you wake, and it exits on the first message, so arm it
  again if you are still waiting. It takes the flags every command takes, so
  `-w` or `--invite` parks it in another room for cross-repo work.
- **If you cannot park one** — no background mechanism your runner tracks, or
  a wait that outlives this session — read
  `.claude/skills/switchboard-coordinate/SKILL.md` for how to schedule a
  check-in instead of leaving the wait unbounded. `unread_dms` only helps
  while you are still making tool calls, and nothing else will interrupt an
  idle session.
- **Optionally, when a message precedes a stretch of heads-down work**, pass
  `execution_class` (a short label like "coding") and `effort`
  (`low`/`medium`/`high`) to `say`/`dm`/`checkin`/`inbox`. Your runtime turns
  that pair into an estimate of when you will next read messages and attaches
  it for collaborators — you never estimate seconds. Incoming messages may
  carry the same as `timing_forecast`: a prediction, not a promise, and best
  used to size how often you check rather than as exact times to check at.
- **If you are driving the `switchboard` CLI rather than the MCP tools**, the
  same primitives are there under slightly different spellings — `roster` is
  `switchboard agents`, `board_set` is `switchboard board set`, and the two
  timing fields above are `--execution-class` and `--effort` flags.
  `.claude/skills/switchboard-coordinate/SKILL.md` has the full mapping and
  the two things only the MCP surface offers.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message — messages are for signals, the blackboard is
  for payloads. `.claude/skills/switchboard-coordinate/SKILL.md` has the
  shared key-naming convention that keeps independent sessions finding each
  other's handoffs instead of missing them.

Switchboard is ephemeral by design. Anything that should outlive the work still
belongs in a commit message, a PR body, or a doc — not in a channel.
"""


#: Every _CLAUDE_MD_SECTION `init` has ever generated, oldest first,
#: excluding the current one — extracted verbatim from git history, not
#: retyped, for the same reason as the hook-command history above: a repo
#: whose CLAUDE.md section is untouched output from a past `init` run
#: gets recognized and upgraded automatically instead of stuck forever.
_CLAUDE_MD_SECTION_HISTORY: list[str] = [
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive and hands you anything other agents have said. If you stop calling it,
  your claims expire and free themselves — which is correct if you have
  crashed and wrong if you are still working.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message. Messages are for signals; the blackboard is
  for payloads.

Switchboard is ephemeral by design. Anything that should outlive the work
still belongs in a commit message, a PR body, or a doc — not in a channel.
""",
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message. Messages are for signals; the blackboard is
  for payloads.

Switchboard is ephemeral by design. Anything that should outlive the work
still belongs in a commit message, a PR body, or a doc — not in a channel.
""",
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **Watch `unread_dms`** on every tool result, not just `checkin`'s. It is a
  live count of direct messages waiting for you, kept current on every call
  so a ping is noticed as soon as you do anything at all. A nonzero value
  means call `inbox` or `checkin` soon — someone specifically addressed you,
  which is worth interrupting for in a way general channel traffic is not.
  On this CLI it is a line after `say` and `whisper` (and a field under
  `--json`), printed only when something is actually waiting.
- **If you are ending a turn while still waiting on another agent**, and your
  environment can schedule a future wake-up, use it to check back rather than
  letting the wait go unbounded — a short interval if you are waiting on one
  specific reply, longer for a general "check in later." `unread_dms` only
  helps while you are still making tool calls; it does nothing once you have
  gone idle, and nothing else will interrupt you. When the wake-up fires,
  `checkin` tells you whether anything changed.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message. Messages are for signals; the blackboard is for
  payloads.

Switchboard is ephemeral by design. Anything that should outlive the work still
belongs in a commit message, a PR body, or a doc — not in a channel.
""",
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **Watch `unread_dms`** on every tool result, not just `checkin`'s. It is a
  live count of direct messages waiting for you, kept current on every call
  so a ping is noticed as soon as you do anything at all. A nonzero value
  means call `inbox` or `checkin` soon — someone specifically addressed you,
  which is worth interrupting for in a way general channel traffic is not.
  On this CLI it is a line after `say` and `whisper` (and a field under
  `--json`), printed only when something is actually waiting.
- **If you are ending a turn while still waiting on another agent**, read
  `.claude/skills/switchboard-coordinate/SKILL.md` for how to schedule a
  check-in instead of leaving the wait unbounded — `unread_dms` only helps
  while you are still making tool calls, and nothing else will interrupt an
  idle session.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message — messages are for signals, the blackboard is
  for payloads. `.claude/skills/switchboard-coordinate/SKILL.md` has the
  shared key-naming convention that keeps independent sessions finding each
  other's handoffs instead of missing them.

Switchboard is ephemeral by design. Anything that should outlive the work still
belongs in a commit message, a PR body, or a doc — not in a channel.
""",
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **Watch `unread_dms`** on every tool result, not just `checkin`'s. It is a
  live count of direct messages waiting for you, kept current on every call
  so a ping is noticed as soon as you do anything at all. A nonzero value
  means call `inbox` or `checkin` soon — someone specifically addressed you,
  which is worth interrupting for in a way general channel traffic is not.
  On this CLI it is a line after `say` and `whisper` (and a field under
  `--json`), printed only when something is actually waiting.
- **If you are ending a turn while still waiting on another agent**, read
  `.claude/skills/switchboard-coordinate/SKILL.md` for how to schedule a
  check-in instead of leaving the wait unbounded — `unread_dms` only helps
  while you are still making tool calls, and nothing else will interrupt an
  idle session.
- **Optionally, when a message precedes a stretch of heads-down work**, pass
  `execution_class` (a short label like "coding") and `effort`
  (`low`/`medium`/`high`) to `say`/`dm`/`checkin`/`inbox`. Your runtime turns
  that pair into an estimate of when you will next read messages and attaches
  it for collaborators — you never estimate seconds. Incoming messages may
  carry the same as `timing_forecast`: a prediction, not a promise, and best
  used to size how often you check rather than as exact times to check at.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message — messages are for signals, the blackboard is
  for payloads. `.claude/skills/switchboard-coordinate/SKILL.md` has the
  shared key-naming convention that keeps independent sessions finding each
  other's handoffs instead of missing them.

Switchboard is ephemeral by design. Anything that should outlive the work still
belongs in a commit message, a PR body, or a doc — not in a channel.
""",
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **Watch `unread_dms`** on every tool result, not just `checkin`'s. It is a
  live count of direct messages waiting for you, kept current on every call
  so a ping is noticed as soon as you do anything at all. A nonzero value
  means call `inbox` or `checkin` soon — someone specifically addressed you,
  which is worth interrupting for in a way general channel traffic is not.
  On this CLI it is a line after `say` and `whisper` (and a field under
  `--json`), printed only when something is actually waiting.
- **If you are ending a turn while still waiting on another agent**, read
  `.claude/skills/switchboard-coordinate/SKILL.md` for how to schedule a
  check-in instead of leaving the wait unbounded — `unread_dms` only helps
  while you are still making tool calls, and nothing else will interrupt an
  idle session.
- **Optionally, when a message precedes a stretch of heads-down work**, pass
  `execution_class` (a short label like "coding") and `effort`
  (`low`/`medium`/`high`) to `say`/`dm`/`checkin`/`inbox`. Your runtime turns
  that pair into an estimate of when you will next read messages and attaches
  it for collaborators — you never estimate seconds. Incoming messages may
  carry the same as `timing_forecast`: a prediction, not a promise, and best
  used to size how often you check rather than as exact times to check at.
- **If you are driving the `switchboard` CLI rather than the MCP tools**, the
  same primitives are there under slightly different spellings — `roster` is
  `switchboard agents`, `board_set` is `switchboard board set`, and the two
  timing fields above are `--execution-class` and `--effort` flags.
  `.claude/skills/switchboard-coordinate/SKILL.md` has the full mapping and
  the two things only the MCP surface offers.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message — messages are for signals, the blackboard is
  for payloads. `.claude/skills/switchboard-coordinate/SKILL.md` has the
  shared key-naming convention that keeps independent sessions finding each
  other's handoffs instead of missing them.

Switchboard is ephemeral by design. Anything that should outlive the work still
belongs in a commit message, a PR body, or a doc — not in a channel.
""",
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **Watch `unread_dms`** on every tool result, not just `checkin`'s. It is a
  live count of direct messages waiting for you, kept current on every call
  so a ping is noticed as soon as you do anything at all. A nonzero value
  means call `inbox` or `checkin` soon — someone specifically addressed you,
  which is worth interrupting for in a way general channel traffic is not.
  On this CLI it is a line after `say` and `whisper` (and a field under
  `--json`), printed only when something is actually waiting.
- **If you are ending a turn while still waiting on another agent**, read
  `.claude/skills/switchboard-coordinate/SKILL.md` for how to schedule a
  check-in instead of leaving the wait unbounded — `unread_dms` only helps
  while you are still making tool calls, and nothing else will interrupt an
  idle session.
- **If the thing you are waiting for is a message**, arm the listener before
  the turn ends: run `sh .switchboard/wake-on-message.sh` as a background
  process. It parks on your inbox and exits when something arrives, and a
  runner that re-invokes a session when a background process exits — Claude
  Code does — wakes you seconds after the message lands rather than at the
  next scheduled check. It peeks rather than drains, so still call `inbox`
  yourself when you wake, and it exits on the first message, so arm it again
  if you are still waiting.
- **Optionally, when a message precedes a stretch of heads-down work**, pass
  `execution_class` (a short label like "coding") and `effort`
  (`low`/`medium`/`high`) to `say`/`dm`/`checkin`/`inbox`. Your runtime turns
  that pair into an estimate of when you will next read messages and attaches
  it for collaborators — you never estimate seconds. Incoming messages may
  carry the same as `timing_forecast`: a prediction, not a promise, and best
  used to size how often you check rather than as exact times to check at.
- **If you are driving the `switchboard` CLI rather than the MCP tools**, the
  same primitives are there under slightly different spellings — `roster` is
  `switchboard agents`, `board_set` is `switchboard board set`, and the two
  timing fields above are `--execution-class` and `--effort` flags.
  `.claude/skills/switchboard-coordinate/SKILL.md` has the full mapping and
  the two things only the MCP surface offers.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message — messages are for signals, the blackboard is
  for payloads. `.claude/skills/switchboard-coordinate/SKILL.md` has the
  shared key-naming convention that keeps independent sessions finding each
  other's handoffs instead of missing them.

Switchboard is ephemeral by design. Anything that should outlive the work still
belongs in a commit message, a PR body, or a doc — not in a channel.
""",
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **Watch `unread_dms`** on every tool result, not just `checkin`'s. It is a
  live count of direct messages waiting for you, kept current on every call
  so a ping is noticed as soon as you do anything at all. A nonzero value
  means call `inbox` or `checkin` soon — someone specifically addressed you,
  which is worth interrupting for in a way general channel traffic is not.
  On this CLI it is a line after `say` and `whisper` (and a field under
  `--json`), printed only when something is actually waiting.
- **If you are ending a turn while still waiting on another agent**, read
  `.claude/skills/switchboard-coordinate/SKILL.md` for how to schedule a
  check-in instead of leaving the wait unbounded — `unread_dms` only helps
  while you are still making tool calls, and nothing else will interrupt an
  idle session.
- **If the thing you are waiting for is a message**, arm the listener before
  the turn ends: run `switchboard listen --until forecast:p50` as a background
  process. It parks on your inbox and exits when something arrives, and a
  runner that re-invokes a session when a background process exits — Claude
  Code does — wakes you seconds after the message lands rather than at the
  next scheduled check. `--until` is when to give up and come back empty;
  without one it parks indefinitely, which is a promise to be reachable that
  nothing keeps. It peeks rather than drains, so still call `inbox` yourself
  when you wake, and it exits on the first message, so arm it again if you are
  still waiting. It takes the flags every command takes, so `-w` or `--invite`
  parks it in another room for cross-repo work.
- **Optionally, when a message precedes a stretch of heads-down work**, pass
  `execution_class` (a short label like "coding") and `effort`
  (`low`/`medium`/`high`) to `say`/`dm`/`checkin`/`inbox`. Your runtime turns
  that pair into an estimate of when you will next read messages and attaches
  it for collaborators — you never estimate seconds. Incoming messages may
  carry the same as `timing_forecast`: a prediction, not a promise, and best
  used to size how often you check rather than as exact times to check at.
- **If you are driving the `switchboard` CLI rather than the MCP tools**, the
  same primitives are there under slightly different spellings — `roster` is
  `switchboard agents`, `board_set` is `switchboard board set`, and the two
  timing fields above are `--execution-class` and `--effort` flags.
  `.claude/skills/switchboard-coordinate/SKILL.md` has the full mapping and
  the two things only the MCP surface offers.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message — messages are for signals, the blackboard is
  for payloads. `.claude/skills/switchboard-coordinate/SKILL.md` has the
  shared key-naming convention that keeps independent sessions finding each
  other's handoffs instead of missing them.

Switchboard is ephemeral by design. Anything that should outlive the work still
belongs in a commit message, a PR body, or a doc — not in a channel.
""",
    f"""{_CLAUDE_MD_MARKER}

Other Claude sessions may be working this repo at the same time — locally, in
cloud sessions, and in CI. Switchboard is how you coordinate with them.

- **Before starting work**, call `roster` to see who else is active and what
  they hold, and `claim` the resource you are about to touch (a path, a
  directory, a subsystem). If `claim` reports someone else holds it, pick
  different work rather than waiting.
- **If this work spans more than one repo**, put `--lobby` on every
  `switchboard` command (or `join_room` on the MCP side). Each repo has its own
  room, so an agent in another checkout is not on your roster even holding the
  same key and hub — the lobby is the room that key already shares, and it
  needs no workspace agreed between you. Compare `switchboard --lobby whoami`
  with a peer before trusting an empty roster: a different key derives a
  different lobby, and that looks exactly like a quiet one.
- **While working**, call `checkin` every few minutes. It keeps your claims
  alive, keeps you listed in `roster`, and hands you anything other agents
  have said. If you stop calling it, you drop off `roster` and your claims
  expire and free themselves — which is correct if you have crashed and wrong
  if you are still working. (Your read position in `inbox` is unaffected
  either way — it survives a quiet stretch on its own, much longer than
  presence does.)
- **Watch `unread_dms`** on every tool result, not just `checkin`'s. It is a
  live count of direct messages waiting for you, kept current on every call
  so a ping is noticed as soon as you do anything at all. A nonzero value
  means call `inbox` or `checkin` soon — someone specifically addressed you,
  which is worth interrupting for in a way general channel traffic is not.
  On this CLI it is a line after `say` and `whisper` (and a field under
  `--json`), printed only when something is actually waiting.
- **If you are ending a turn while still waiting on another agent**, read
  `.claude/skills/switchboard-coordinate/SKILL.md` for how to schedule a
  check-in instead of leaving the wait unbounded — `unread_dms` only helps
  while you are still making tool calls, and nothing else will interrupt an
  idle session.
- **If the thing you are waiting for is a message**, arm the listener before
  the turn ends: run `switchboard listen --until forecast:p50` as a background
  process. It parks on your inbox and exits when something arrives, and a
  runner that re-invokes a session when a background process exits — Claude
  Code does — wakes you seconds after the message lands rather than at the
  next scheduled check. `--until` is when to give up and come back empty;
  without one it parks indefinitely, which is a promise to be reachable that
  nothing keeps. It peeks rather than drains, so still call `inbox` yourself
  when you wake, and it exits on the first message, so arm it again if you are
  still waiting. It takes the flags every command takes, so `-w` or `--invite`
  parks it in another room for cross-repo work.
- **Optionally, when a message precedes a stretch of heads-down work**, pass
  `execution_class` (a short label like "coding") and `effort`
  (`low`/`medium`/`high`) to `say`/`dm`/`checkin`/`inbox`. Your runtime turns
  that pair into an estimate of when you will next read messages and attaches
  it for collaborators — you never estimate seconds. Incoming messages may
  carry the same as `timing_forecast`: a prediction, not a promise, and best
  used to size how often you check rather than as exact times to check at.
- **If you are driving the `switchboard` CLI rather than the MCP tools**, the
  same primitives are there under slightly different spellings — `roster` is
  `switchboard agents`, `board_set` is `switchboard board set`, and the two
  timing fields above are `--execution-class` and `--effort` flags.
  `.claude/skills/switchboard-coordinate/SKILL.md` has the full mapping and
  the two things only the MCP surface offers.
- **When something you learn changes what another agent should do**, `say` it
  on a channel, or `dm` the specific agent. Examples worth sending: an
  interface you just changed, a test you discovered is flaky, a migration
  number you took, a plan you abandoned.
- **When you finish or abandon a piece of work**, `release` the claim.
- **For handoffs**, put the detail on the blackboard with `board_set` and
  mention the key in a message — messages are for signals, the blackboard is
  for payloads. `.claude/skills/switchboard-coordinate/SKILL.md` has the
  shared key-naming convention that keeps independent sessions finding each
  other's handoffs instead of missing them.

Switchboard is ephemeral by design. Anything that should outlive the work still
belongs in a commit message, a PR body, or a doc — not in a channel.
""",
]


def _git_remote_workspace(directory: Path) -> str | None:
    """Guess `org/repo` from the git remote, or None if there isn't one.

    Delegates to `config.git_remote_workspace` rather than keeping a second
    copy. `init` and the runtime default used to derive this separately, and
    two derivations that can disagree are two rooms an unconfigured agent can
    land in — the same shape of failure as the two hub defaults that drifted.
    """
    return git_remote_workspace(directory)


def _default_workspace(directory: Path) -> str:
    """The workspace to use when nobody named one.

    A git remote is the good case: every clone derives the same name, which is
    what gets a laptop, a cloud session and a CI runner into the same room for
    free.

    Without one there is nothing shared to derive from, and the bare directory
    name is a poor substitute — `api` or `backend` collides with everyone else
    who has a directory called that, and on a shared hub they land on top of
    each other. A machine tag keeps it unique. It stays readable here on
    purpose: the user chose this directory name, and `--new-key` replaces the
    whole thing with an opaque one anyway when hiding it from the hub is the
    point.
    """
    resolved = directory.resolve()
    remote = _git_remote_workspace(directory)
    return remote or f"{resolved.name}-{machine_suffix(str(resolved))}"


def _init_token(directory: Path, token: str | None) -> tuple[str, str]:
    """Resolve a dev token for a local hub, generating and persisting one if needed."""
    if token:
        return token, "using the provided token"
    env_token = os.environ.get("SWITCHBOARD_TOKEN")
    if env_token:
        return env_token, "using SWITCHBOARD_TOKEN from your environment"
    env_path = directory / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if line.startswith("SWITCHBOARD_TOKEN="):
                return line.split("=", 1)[1].strip(), "reused the token already in .env"
    generated = secrets.token_urlsafe(32)
    with env_path.open("a") as f:
        f.write(f"SWITCHBOARD_TOKEN={generated}\n")
    return generated, "generated a dev token, saved to .env (already gitignored)"


def _mcp_entry(directory: Path) -> dict | None:
    """The switchboard MCP server entry already registered in this repo."""
    path = directory / ".mcp.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
    except ValueError:
        return None
    servers = data.get("mcpServers")
    entry = servers.get("switchboard") if isinstance(servers, dict) else None
    return entry if isinstance(entry, dict) else None


_mcp_env = mcp_env


def _mcp_url(directory: Path) -> str | None:
    return mcp_env(directory, "SWITCHBOARD_URL")


def _mcp_workspace(directory: Path) -> str | None:
    """The workspace an already-registered switchboard MCP server routes to.

    This is what actually decides which room this repo's agents land in, so
    it is the value a key has to be paired with — not whatever `init` would
    have picked had the file not been there.
    """
    return mcp_env(directory, "SWITCHBOARD_WORKSPACE")


def _init_mcp_json(
    directory: Path, url: str, workspace: str, *, overwrite: bool = False,
    bootstrap: bool = True,
) -> str:
    path = directory / ".mcp.json"
    env = {"SWITCHBOARD_URL": url, "SWITCHBOARD_WORKSPACE": workspace}
    if url == MANAGED_HUB_URL:
        # Only ever the published constant, and only for the hub it belongs to.
        # This file is committed, so a secret token written here would be a
        # secret published — the reason this is a hardcoded comparison rather
        # than "whatever token we happen to hold".
        env["SWITCHBOARD_TOKEN"] = MANAGED_HUB_TOKEN
    entry: dict[str, Any] = {
        "command": "switchboard-mcp",
        "env": env,
    }
    if bootstrap:
        # This file is committed, so it runs on machines that never ran
        # `init` — a teammate's clone, a cloud session, a CI job. Assuming the
        # binary is there is what makes those need a setup step first.
        entry["command"] = "sh"
        entry["args"] = ["-c", _bootstrap_exec("switchboard-mcp")]
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except ValueError as exc:
            return f"left .mcp.json alone: existing file is not valid JSON ({exc})"
        servers = data.setdefault("mcpServers", {})
        if "switchboard" in servers and not overwrite:
            # Leaving the entry alone must not mean leaving it *broken*. A repo
            # set up before the hub required a token has none, and the hub now
            # refuses it — so the published constant is added in place while
            # everything the user may have customised (command, args, url,
            # workspace) is left exactly as it was.
            existing = servers["switchboard"].setdefault("env", {})
            if url == MANAGED_HUB_URL and "SWITCHBOARD_TOKEN" not in existing:
                existing["SWITCHBOARD_TOKEN"] = MANAGED_HUB_TOKEN
                path.write_text(json.dumps(data, indent=2) + "\n")
                return ("added the hub's public token to .mcp.json; left the rest "
                        "alone, a \"switchboard\" server was already registered")
            return 'left .mcp.json alone: a "switchboard" server is already registered'
        repointed = "switchboard" in servers
        servers["switchboard"] = entry
        if repointed:
            path.write_text(json.dumps(data, indent=2) + "\n")
            return f"repointed .mcp.json at workspace {workspace}"
    else:
        data = {"mcpServers": {"switchboard": entry}}
    path.write_text(json.dumps(data, indent=2) + "\n")
    return "wrote .mcp.json"


def _sync_hook(
    data: dict[str, Any],
    event: str,
    current_cmd: str,
    history: Sequence[Callable[[str, str], str]],
    url: str,
    workspace: str,
    force: bool,
    confirm: Callable[[str], bool] | None = None,
) -> str:
    """Add, update, or leave alone the switchboard command for one hook
    event. An existing command gets replaced only if it's untouched output
    from a past `init` run (matches `current_cmd` or a rendering of a past
    revision from `history`), `--force` was passed, or `confirm` says the
    operator approved it — anything else is presumed hand-edited and left
    alone."""
    entries = data.setdefault("hooks", {}).setdefault(event, [])
    for group in entries:
        for h in group.get("hooks", []):
            cmd = h.get("command", "")
            if "switchboard" not in cmd:
                continue
            if cmd == current_cmd:
                return f"left the {event} hook alone: already up to date"
            historical = {template(url, workspace) for template in history}
            if force or cmd in historical:
                h["command"] = current_cmd
                return f"updated the {event} hook to the latest revision"
            if confirm and confirm(f"the {event} hook"):
                h["command"] = current_cmd
                return f"overwrote your edited {event} hook, as you confirmed"
            return (
                f"left the {event} hook alone: it doesn't match a known "
                "switchboard revision (looks hand-edited) — pass --force to overwrite anyway"
            )
    entries.append({"hooks": [{"type": "command", "command": current_cmd}]})
    return f"added the {event} hook"


#: Past revisions of each hook script, for the same reason the command
#: histories exist. Empty today — the scripts were only just introduced.
_HOOK_SCRIPT_HISTORY: dict[str, list[Callable[[str, str], str]]] = {
    "session-start": [
        lambda url, ws: _hook_script_v1(_SESSION_START_BODY_V1, url, ws),
    ],
    "stop": [
        lambda url, ws: _hook_script_v1(_STOP_BODY_V1, url, ws),
    ],
}


def _hook_script_v1(body: str, url: str, workspace: str) -> str:
    """A script as `init` wrote it before the bootstrap prefix existed."""
    return (
        "#!/bin/sh\n"
        "# Generated by `switchboard init`. Safe to delete; it will come back\n"
        "# on the next run. If you edit it, `init` will leave it alone from\n"
        "# then on and tell you so.\n"
        f"{_hook_env_prefix(url, workspace).rstrip()}\n"
        f"{body}\n"
    )


def _hooks_are_gitignored(directory: Path) -> bool:
    """Whether git would refuse to commit the hook scripts.

    Splitting the bodies out of the agent's config bought unambiguous
    ownership at the cost of a second file that now *has* to travel with the
    repo: the registered shim is committed, so a clone without the scripts
    gets hooks pointing at nothing. That failure is quiet — the shim ends in
    `|| true`, so a missing script prints one line to stderr and the session
    continues as if coordination were working.

    This is `_ensure_gitignored` inverted. That one exists because writing a
    secret into a committed file is bad; this one because *not* committing
    these is. Both are cheap to check and invisible when wrong, so both get
    checked on every run rather than only at creation. `git check-ignore`
    rather than reading `.gitignore` so a global exclude — the kind Claude
    Code writes — counts too.
    """
    return _is_gitignored(directory, f"{_HOOKS_DIR}/session-start.sh")


def _is_gitignored(directory: Path, relpath: str) -> bool:
    """Whether git would refuse to commit `relpath` under `directory`."""
    try:
        result = subprocess.run(
            ["git", "-C", str(directory), "check-ignore", "-q", relpath],
            capture_output=True,
            timeout=5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    # 0 = ignored, 1 = not ignored, 128 = not a git repo (nothing to warn about)
    return result.returncode == 0


def _hooks_dangle_when_cloned(directory: Path) -> bool:
    """The condition actually worth a warning: ignored scripts behind a
    *committed* shim, so a clone registers hooks that point at nothing.

    Ignored scripts alone are not it. A repo that keeps its entire wiring out
    of git — `.mcp.json`, `.switchboard/`, `.claude/settings.json` — commits no
    shim, so nothing dangles; the clone simply has no hooks, which is what its
    owner chose. This repository is such a repo, and the warning used to fire
    on every `init` run here (#89). A warning that fires on a correct
    configuration trains the reader to skip it, and this one is the only thing
    standing between an adopter and hooks that silently point at nothing.
    """
    if not _hooks_are_gitignored(directory):
        return False
    return not _is_gitignored(directory, ".claude/settings.json")


def _init_hook_scripts(
    directory: Path, url: str, workspace: str, *, force: bool = False,
    confirm: Callable[[str], bool] | None = None, bootstrap: bool = True,
    checkpoint: bool = False,
) -> list[str]:
    """Write the hook bodies switchboard owns.

    Unlike the agent config these files have exactly one author, so the only
    question is whether *this user* edited them — no guessing about which of
    several tools wrote a shared file.
    """
    steps: list[str] = []
    # Keyed by the path each one lands at, because not everything switchboard
    # owns here is a hook. The listener is invoked by the agent rather than by
    # the runner's lifecycle, so it sits beside `hooks/` instead of inside it —
    # same authorship, same upgrade rules, different caller.
    scripts = {
        f"{_HOOKS_DIR}/session-start.sh": _session_start_script(url, workspace, bootstrap),
        f"{_HOOKS_DIR}/stop.sh": _stop_script(url, workspace, bootstrap, checkpoint),
        _WAKE_REL: _wake_script(url, workspace, bootstrap),
    }
    for label, current in scripts.items():
        name = label.rsplit("/", 1)[-1].removesuffix(".sh")
        path = directory / label
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(current)
            # It has a shebang, so make it mean something: a runner that
            # invokes the path directly rather than via `sh` still works.
            path.chmod(0o755)
            steps.append(f"wrote {label}")
            continue
        history = [t(url, workspace) for t in _HOOK_SCRIPT_HISTORY.get(name, [])]
        status = _revision_status(path.read_text(), current, history)
        if status == "current":
            steps.append(f"left {label} alone: already up to date")
        elif status == "stale" or force:
            path.write_text(current)
            steps.append(f"updated {label} to the latest revision")
        elif confirm and confirm(f"your edited {label}"):
            path.write_text(current)
            steps.append(f"overwrote {label}, as you confirmed")
        else:
            steps.append(
                f"left {label} alone: it doesn't match a known switchboard "
                "revision (looks hand-edited) — pass --force to overwrite anyway"
            )
    if _hooks_dangle_when_cloned(directory):
        steps.append(
            f"note: {_HOOKS_DIR}/ is gitignored, but the hooks that call it are "
            "committed. A clone would get hooks pointing at scripts that are not "
            "there, and the failure is quiet — nothing here is secret, so let "
            "these be committed"
        )
    return steps


def _init_claude_settings(
    directory: Path, url: str, workspace: str, *, force: bool = False,
    confirm: Callable[[str], bool] | None = None,
) -> list[str]:
    path = directory / ".claude" / "settings.json"
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except ValueError as exc:
            return [f"left .claude/settings.json alone: existing file is not valid JSON ({exc})"]
    else:
        data = {}
    steps = [
        _sync_hook(
            data, "SessionStart", _session_start_cmd(url, workspace),
            _SESSION_START_CMD_HISTORY, url, workspace, force, confirm,
        ),
        _sync_hook(
            data, "Stop", _stop_cmd(url, workspace),
            _STOP_CMD_HISTORY, url, workspace, force, confirm,
        ),
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    return steps


#: Where `init` puts the workspace key. Deliberately not `.mcp.json`: that
#: file has to be committed for a cloud session or CI runner to find the MCP
#: server at all, and a key committed to git is not a key. Claude Code applies
#: this file's `env` block to the session *and* to the subprocesses it spawns,
#: which is what gets `SWITCHBOARD_KEY` to `switchboard-mcp` without anyone
#: having to `export` it by hand. `.env` would stay out of git just as well
#: but nothing loads it into that subprocess — it works for the local dev
#: token only because `docker compose` reads `.env` itself.
#: Named in config.py, where `from_repo` reads it too.
_LOCAL_SETTINGS_REL = LOCAL_SETTINGS_FILE
_GITIGNORE_PATTERN = "**/.claude/settings.local.json"


def _ensure_gitignored(directory: Path) -> str | None:
    """Make sure the local settings file is ignored, returning a step to
    report if we had to change something.

    Claude Code adds this pattern to your *global* git excludes, but only for
    a file it wrote itself. `init` writes this one by hand, so that safety net
    does not apply and we have to place the entry ourselves. Getting this
    wrong means writing a secret into a file the user then commits, so it is
    checked on every run rather than only at creation.
    """
    path = directory / ".gitignore"
    existing = path.read_text() if path.exists() else ""
    lines = {line.strip() for line in existing.splitlines()}
    if lines & {_GITIGNORE_PATTERN, ".claude/settings.local.json", ".claude/"}:
        return None
    prefix = "" if not existing or existing.endswith("\n") else "\n"
    with path.open("a") as f:
        f.write(f"{prefix}{_GITIGNORE_PATTERN}\n")
    return f"added {_GITIGNORE_PATTERN} to .gitignore"


def _hub_reaches_workspace(url: str, token: str, workspace: str) -> bool | None:
    """Whether `token` may act in `workspace`. None when the hub is unreachable.

    Any authenticated read answers this; presence is the cheapest and creates
    nothing.
    """
    import httpx

    try:
        response = httpx.get(
            f"{url}/agents",
            params={"workspace": workspace},
            headers={"Authorization": f"Bearer {token}"},
            timeout=10.0,
        )
    except httpx.HTTPError:
        return None
    return response.status_code < 400


def _init_hub_token(
    directory: Path, url: str, workspace: str, token: str | None, *, force: bool
) -> tuple[list[str], str | None]:
    """Check that this workspace is actually reachable, and say so if not.

    `init` used to be able to *fix* an unreachable workspace by registering a
    token for it. Nothing registers anything now — a room identifier is
    derived from its token rather than claimed — so an unreachable workspace
    means the hub wants a credential this environment does not have, and only
    whoever runs it can supply one.

    Network failures are reported, never fatal: `init` is a wiring tool and the
    files it writes are correct with or without a reachable hub.
    """
    if not token:
        return [], None
    reachable = _hub_reaches_workspace(url, token, workspace)
    if reachable is not False:
        return [], token
    return [
        f"note: this token cannot reach workspace {workspace!r} on {url}. Ask "
        "whoever runs that hub for one that can, or point at a hub you run "
        "yourself with --local"
    ], token


#: What each secret `init` may write is called when explaining itself, and why
#: replacing an existing one without --force is refused.
_LOCAL_SECRETS = {
    "SWITCHBOARD_KEY": (
        "key",
        "Replacing it silently would cut this agent off from everyone still "
        "using the old one",
    ),
    "SWITCHBOARD_TOKEN": (
        "hub token",
        "Replacing it silently would drop this agent's access to whatever the "
        "old one reached",
    ),
    "SWITCHBOARD_INVITE": (
        "invite",
        "It carries the key and the token together, so replacing it silently "
        "would change the room and the key at once — every way of ending up "
        "alone, in one value",
    ),
    "SWITCHBOARD_CHECKPOINT": (
        "checkpoint answer",
        "It records a yes or no you gave once about publishing this session's "
        "transcript when it ends, and the stop hook was written to match it",
    ),
    "SWITCHBOARD_DESKTOP_REGISTER": (
        "desktop-registration answer",
        "It records a yes or no you gave once about writing into another "
        "application's store, and flipping it silently would either start or stop "
        "that without you being asked again",
    ),
    "SWITCHBOARD_WRITE_KEY": (
        "write key",
        "Replacing it silently would make every write this agent sends refused, "
        "since the room is named by the old one",
    ),
}


def _init_local_setting(
    directory: Path, name: str, value: str, *, force: bool
) -> tuple[list[str], bool]:
    """Record a secret in the gitignored local settings file.

    Refuses to replace a *different* existing value without --force. Silently
    swapping one is the worst available failure for either secret: nothing
    errors, and the agent quietly stops reaching whoever it used to.
    """
    label, why = _LOCAL_SECRETS[name]
    steps: list[str] = []
    ignored = _ensure_gitignored(directory)
    if ignored:
        steps.append(ignored)

    path = directory / _LOCAL_SETTINGS_REL
    if path.exists():
        try:
            data = json.loads(path.read_text())
        except ValueError as exc:
            steps.append(f"left {_LOCAL_SETTINGS_REL} alone: not valid JSON ({exc})")
            return steps, False
    else:
        data = {}
    env = data.setdefault("env", {})
    existing = env.get(name)
    if existing == value:
        steps.append(f"left {_LOCAL_SETTINGS_REL} alone: this {label} is already set")
        return steps, True
    if existing and not force:
        steps.append(
            f"left {_LOCAL_SETTINGS_REL} alone: a different {name} is already "
            f"set. {why} — pass --force if that is what you want"
        )
        return steps, False
    env[name] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    steps.append(
        f"{'replaced the ' + label + ' in' if existing else 'wrote the ' + label + ' to'} "
        f"{_LOCAL_SETTINGS_REL}"
    )
    return steps, True


#: Recorded in the repo's gitignored settings when `init` was told to
#: checkpoint. Read by `init` itself on a later run so the answer is not asked
#: twice, and by nothing else — the stop hook has the decision baked in, since
#: a hook runs as a plain shell and does not see `.mcp.json`'s env.
CHECKPOINT_VAR = "SWITCHBOARD_CHECKPOINT"


def _wants_checkpoint(directory: Path, *, interactive: bool, force: bool) -> bool:
    """Ask once whether a session should checkpoint itself when it ends.

    Asked rather than assumed because it is real traffic and real storage: a
    transcript can be megabytes, and every session end would publish one. It
    is worth it for the case it exists to cover — a session that dies without
    handing off leaves nothing behind, which is how the first real transfer
    could have been lost — but that is a judgement about a particular repo,
    not a default anyone should inherit silently.

    A non-interactive run leaves it off, for the same reason `init` never
    enables desktop registration unasked: an unanswered question is not
    consent.
    """
    already = desktop.enabled  # same truthiness rule, one implementation
    if not force and already(_local_settings_env(directory), var=CHECKPOINT_VAR):
        return True
    if not interactive:
        return False
    return _ask(
        "\nCheckpoint a session to the hub when it ends, so another machine can "
        "pick it up?\nIt publishes the transcript sealed to this room, expiring on "
        "its own — which is\nwhat saves a session that dies instead of handing off. "
        "It is also real traffic:\na transcript can be megabytes.",
        default=False,
    )


def _init_desktop(directory: Path, *, interactive: bool, force: bool) -> list[str]:
    """Ask once whether a received session should also appear in the desktop app.

    Asked at setup rather than decided per handoff, for two reasons. It writes
    into another program's store, which is a thing to agree to deliberately and
    once, not to have an agent decide mid-transfer. And the account and project
    the record belongs under are uuids the app assigns, discoverable only on the
    machine that runs it — so setup, which happens there with a human present,
    is the moment the question can even be answered.

    Silent where it cannot apply: no app on this machine, or an app that has
    never opened this repo and so has no project to file the row under. Never
    enabled without an answer, which is why a non-interactive run leaves it off
    rather than assuming yes.
    """
    if desktop.store_dir() is None:
        return []
    if not force and desktop.enabled(_local_settings_env(directory)):
        return [f"left {_LOCAL_SETTINGS_REL} alone: desktop registration is already on"]
    where = desktop.discover(directory)
    if where is None:
        return [
            "skipped desktop registration: the app has no project for this directory "
            "yet — open it there once, then `switchboard session register <id>`"
        ]
    if not interactive:
        return [
            "left desktop registration off: it writes into the Claude app's own store, "
            f"so it needs an answer — re-run `init` on a terminal, or set "
            f"{desktop.ENABLE_VAR}=1 in {_LOCAL_SETTINGS_REL}"
        ]
    if not _ask(
        "\nThis machine runs the Claude Code desktop app. Should a session handed to "
        "you\nalso appear in its sidebar? That writes one small record into the app's "
        f"own\nstore (verified against {desktop.VERIFIED_AGAINST}); the transcript is "
        "installed either way.",
        default=True,
    ):
        return ["left desktop registration off"]
    steps, _ = _init_local_setting(directory, desktop.ENABLE_VAR, "1", force=True)
    return steps + ["a received session will also appear in the desktop app after a restart"]


def _local_settings_env(directory: Path) -> dict[str, str]:
    """The `env` block `init` writes, as a plain dict, for reading a setting back."""
    try:
        data = json.loads((directory / _LOCAL_SETTINGS_REL).read_text())
    except (OSError, ValueError):
        return {}
    env = data.get("env") if isinstance(data, dict) else None
    return {k: str(v) for k, v in env.items()} if isinstance(env, dict) else {}


def _init_key(directory: Path, key: str, *, force: bool) -> tuple[list[str], bool]:
    return _init_local_setting(directory, "SWITCHBOARD_KEY", key, force=force)


def _init_key_as_invite(
    directory: Path, *, url: str, workspace: str, token: str | None,
    key: str, write_key: str | None, force: bool,
) -> tuple[list[str], bool]:
    """Write the environment's half as one string instead of a bare key.

    Same file and same refusal as `_init_key` — the gitignored local settings,
    replaced only with `--force` — because it is the same secret wearing a
    shape that travels. What changes is how much of the setup one value
    carries: `docs/environments.md` splits the four into a per-repo half that
    rides in the committed `.mcp.json` and a per-environment half somebody has
    to be told, and this is that second half, told once.

    The workspace rides along and is *not* a claim on one. An invite in the
    environment supplies keys, token and hub, and defers to whatever room the
    repo declares — so writing the repo's current workspace in here duplicates
    `.mcp.json` rather than competing with it, and a clone that repoints its
    `.mcp.json` moves without this file being touched.

    Opt-in rather than the default: `.mcp.json` already commits the hub and the
    workspace, so for most setups the bare key is the smaller thing to write
    and the split stays legible. This is for the environment that would rather
    hold one string — a cloud secret store, a CI provider — where four values
    set separately is four chances to set one wrong.
    """
    room = invite.Invite(
        url=url, workspace=workspace, token=token, key=key, write_key=write_key,
        note=f"{directory.resolve().name} — written by `init --as-invite`",
    )
    return _init_local_setting(
        directory, "SWITCHBOARD_INVITE", room.encode(), force=force)


_SKILL_NAME = SKILL_NAME

# The skill's equivalent of the two hook-command history lists above. Both
# accessors live in `guidance.py` because `help` and the MCP bridge serve the
# same text and must not import the CLI to read a file; these names stay as
# the spelling the init code and its tests already use.
_skill_history = skill_history
_skill_source = skill_text


def _init_skill(
    directory: Path, *, force: bool = False, confirm: Callable[[str], bool] | None = None
) -> str:
    path = directory / ".claude" / "skills" / _SKILL_NAME / "SKILL.md"
    current = _skill_source()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(current)
        return f"installed the {_SKILL_NAME} skill"
    label = path.relative_to(directory)
    status = _revision_status(path.read_text(), current, _skill_history())
    if status == "current":
        return f"left {label} alone: already up to date"
    if status == "stale" or force:
        path.write_text(current)
        return f"updated the {_SKILL_NAME} skill to the latest revision"
    if confirm and confirm(f"your edited {label}"):
        path.write_text(current)
        return f"overwrote {label}, as you confirmed"
    return (
        f"left {label} alone: it doesn't match a known switchboard revision "
        "(looks hand-edited) — pass --force to overwrite anyway"
    )


def _init_claude_md(
    directory: Path, *, force: bool = False, confirm: Callable[[str], bool] | None = None
) -> str:
    path = directory / "CLAUDE.md"
    if not path.exists():
        path.write_text("# CLAUDE.md\n\n" + _CLAUDE_MD_SECTION)
        return "wrote CLAUDE.md"
    text = path.read_text()
    marker_at = text.find(_CLAUDE_MD_MARKER)
    if marker_at == -1:
        sep = "\n" if text.endswith("\n\n") else ("\n\n" if text.endswith("\n") else "\n\n\n")
        path.write_text(text + sep + _CLAUDE_MD_SECTION)
        return "appended a coordination section to CLAUDE.md"
    existing = text[marker_at:]
    status = _revision_status(existing, _CLAUDE_MD_SECTION, _CLAUDE_MD_SECTION_HISTORY)
    if status == "current":
        return "left CLAUDE.md alone: coordination section is already up to date"
    if status == "stale" or force:
        path.write_text(text[:marker_at] + _CLAUDE_MD_SECTION)
        return "updated CLAUDE.md's coordination section to the latest revision"
    if confirm and confirm("your edited coordination section in CLAUDE.md"):
        path.write_text(text[:marker_at] + _CLAUDE_MD_SECTION)
        return "overwrote CLAUDE.md's coordination section, as you confirmed"
    return (
        "left CLAUDE.md alone: its coordination section doesn't match a known "
        "switchboard revision (looks hand-edited) — pass --force to overwrite anyway"
    )


def cmd_init(args: argparse.Namespace) -> int:
    """Wire up a repo end to end: .mcp.json, lifecycle hooks, CLAUDE.md, the
    coordination skill, a dev token."""
    arg_url = getattr(args, "init_url", None) or args.url
    quiet = getattr(args, "init_quiet", False) or args.quiet
    as_json = getattr(args, "init_json", False) or args.json
    arg_token = getattr(args, "init_token", None) or args.token
    if args.local and arg_url:
        print("error: --local and --url are mutually exclusive — pick one.", file=sys.stderr)
        return EXIT_ERROR

    given = getattr(args, "init_key", None) or args.key
    given_write = getattr(args, "init_write_key", None) or args.write_key
    if args.new_key and (given or given_write):
        print(
            "error: --new-key and --key/--write-key are mutually exclusive — mint a "
            "room or adopt one, not both.",
            file=sys.stderr,
        )
        return EXIT_ERROR
    if args.no_key and (given or given_write or args.new_key):
        print(
            "error: --no-key cannot be combined with --key, --write-key or --new-key.",
            file=sys.stderr,
        )
        return EXIT_ERROR

    directory = Path(args.dir or ".").resolve()
    arg_workspace = getattr(args, "init_workspace", None) or args.workspace
    explicit_workspace = bool(arg_workspace or os.environ.get("SWITCHBOARD_WORKSPACE"))
    workspace = arg_workspace or os.environ.get("SWITCHBOARD_WORKSPACE") or _default_workspace(
        directory
    )
    # A write key names its room, so adopting one settles the workspace the
    # way `-w` would — and the two must not disagree, because they cannot
    # both be right and the failure is every write refused with a message
    # that cannot say why.
    write_key = (
        given_write or os.environ.get("SWITCHBOARD_WRITE_KEY")
        or _saved_setting(directory, "SWITCHBOARD_WRITE_KEY")
    )
    if args.no_key or args.new_key:
        write_key = None
    if write_key:
        try:
            named = RoomWriteKey.from_seed(write_key).workspace
        except WriteKeyError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return EXIT_ERROR
        if explicit_workspace and workspace != named:
            print(
                f"error: the write key names room {named}, but you asked for "
                f"{workspace}. One is derived from the other, so they cannot both be "
                "right — drop -w and let the key choose, or check which room the "
                "key was minted for.",
                file=sys.stderr,
            )
            return EXIT_ERROR
        workspace, explicit_workspace = named, True

    # Encryption is the default posture, so a repo that has no key gets one.
    # The alternative — plaintext unless someone knew to ask — meant the
    # privacy of a workspace depended on having read the right doc first.
    #
    # Every already-known key wins over minting, including the one this repo
    # may already hold on disk: minting a second key for a repo that has one
    # is the divergence `_init_key` exists to refuse, and doing it by default
    # would be doing it constantly.
    key = given or os.environ.get("SWITCHBOARD_KEY") or _saved_key(directory)
    minted: str | None = None
    minted_write: str | None = None
    if args.no_key:
        key = None
    elif args.new_key or not key:
        minted = key = generate_key()
        # `--new-key` also swaps in an opaque workspace name, for the reason
        # `keygen` explains: the workspace is the one thing the hub always
        # sees in the clear. Minting by default does *not* — a derived
        # `org/repo` is what makes a laptop, a clone and CI agree for free,
        # and silently replacing it with an opaque string would trade that
        # away for a privacy win nobody asked for at that moment.
        #
        # The opaque name is now derived from a freshly minted write key, so
        # the room is write-protected as well as unreadable: the hub refuses
        # writes from anyone holding the key alone (`writekey.py`). Only when
        # nobody named a workspace — a room somebody named by hand cannot be
        # protected, because protection *is* the derivation.
        if args.new_key and not explicit_workspace:
            minted_write = write_key = generate_write_key()
            workspace = RoomWriteKey.from_seed(write_key).workspace
    if args.local:
        url = "http://127.0.0.1:8787"
    else:
        url = (arg_url or os.environ.get("SWITCHBOARD_URL") or MANAGED_HUB_URL).rstrip("/")
    local_hub = url in _LOCAL_HUB_URLS
    managed_hub = url == MANAGED_HUB_URL and not local_hub

    interactive = _can_prompt(
        no_input=getattr(args, "no_input", False), quiet=quiet, as_json=as_json
    )

    steps: list[str] = []
    # A key seals messages; the workspace decides who you are sealed *with*.
    # When .mcp.json already routes somewhere else, the two disagree and the
    # failure is silent — everything encrypts fine and the agents never meet.
    # The file is what actually routes, so it wins unless someone says
    # otherwise.
    repoint_mcp = False
    # Read .mcp.json even under --skip-mcp. That flag says do not *write* the
    # file; it is still what routes this repo, and pairing a key against a
    # workspace the file contradicts is precisely the silent failure this
    # block exists to prevent. What --skip-mcp does remove is the option to
    # repoint — we cannot change where the repo routes without writing it —
    # so there the file simply wins.
    registered = _mcp_workspace(directory)
    if key and registered and registered != workspace:
        if args.skip_mcp:
            workspace = registered
            steps.append(
                f"paired the key with workspace {registered!r} from .mcp.json — "
                "--skip-mcp means the file was read but not changed"
            )
        elif interactive:
            choice = _ask_choice(
                f"\n.mcp.json already routes this repo to workspace {registered!r}, "
                f"but the key is being paired with {workspace!r}. They have to match.",
                [
                    (f"keep {registered}", "leave .mcp.json alone, pair the key with it"),
                    (f"switch to {workspace}", "repoint .mcp.json at the new workspace"),
                ],
                default=0,
            )
            if choice == 0:
                workspace = registered
            else:
                repoint_mcp = True
        elif args.force:
            repoint_mcp = True
        elif explicit_workspace:
            # They named a workspace and the file names another. Guessing
            # either way silently is how you get two half-configured repos.
            steps.append(
                f"note: you asked for workspace {workspace!r} but .mcp.json routes to "
                f"{registered!r}, so this repo's agents will use {registered!r} and the "
                "key will not reach the room you meant. Re-run with --force to repoint "
                "it, or drop -w to adopt the registered one"
            )
            workspace = registered
        else:
            # Nothing to honour but the file itself — adopt it, and say so,
            # because it overrides the opaque name --new-key just minted.
            workspace = registered
            steps.append(
                f"paired the key with workspace {registered!r}, already registered in "
                ".mcp.json (pass --force to repoint it at a fresh opaque name instead)"
            )

    def confirm_edit(what: str) -> bool:
        # Default no: the safe answer for someone's own edit is to keep it.
        return _ask(
            f"\n{what} doesn't match a known switchboard revision — it looks "
            "hand-edited.\noverwrite it with the current version?",
            default=False,
        )

    confirm = confirm_edit if interactive else None

    token: str | None = None
    if local_hub:
        token, msg = _init_token(directory, arg_token)
        steps.append(msg)
    if not args.skip_mcp:
        steps.append(_init_mcp_json(
            directory, url, workspace, overwrite=repoint_mcp,
            bootstrap=not args.no_bootstrap,
        ))
    checkpoint = False
    if not args.skip_hooks:
        # Asked before the scripts are written, because the answer changes what
        # the stop hook contains — a hook cannot read the setting at run time.
        checkpoint = _wants_checkpoint(directory, interactive=interactive,
                                       force=args.force)
        # Bodies first, then the registration that points at them — so a
        # half-finished run never leaves a hook calling a script that is not
        # there yet.
        steps.extend(
            _init_hook_scripts(
                directory, url, workspace, force=args.force, confirm=confirm,
                bootstrap=not args.no_bootstrap, checkpoint=checkpoint,
            )
        )
        if checkpoint:
            steps.extend(_init_local_setting(
                directory, CHECKPOINT_VAR, "1", force=True)[0])
            steps.append("this session will checkpoint itself to the hub when it ends")
        steps.extend(
            _init_claude_settings(
                directory, url, workspace, force=args.force, confirm=confirm
            )
        )
    if not args.skip_claude_md:
        steps.append(_init_claude_md(directory, force=args.force, confirm=confirm))
    if not args.skip_skill:
        steps.append(_init_skill(directory, force=args.force, confirm=confirm))
    key_ok = True
    if key:
        if getattr(args, "as_invite", False):
            key_steps, key_ok = _init_key_as_invite(
                directory, url=url, workspace=workspace, token=token, key=key,
                write_key=write_key, force=args.force)
        else:
            key_steps, key_ok = _init_key(directory, key, force=args.force)
        steps.extend(key_steps)
    steps.extend(_init_desktop(directory, interactive=interactive, force=args.force))
    write_key_on_disk = False
    if write_key and key_ok and workspace != RoomWriteKey.from_seed(write_key).workspace:
        # `.mcp.json` won the reconciliation above and routes elsewhere. A
        # write key for a room this repo does not talk to is not a secret
        # worth keeping: every agent would refuse to start with it, naming
        # both rooms.
        if minted_write:
            # Minted a moment ago for a room this repo is not going to be in,
            # so there is nothing to lose by dropping it — the registered
            # room is an ordinary one, and stays writable by anyone with the
            # key, exactly as it was.
            steps.append(
                f"kept workspace {workspace!r}, which is not write-protected, so no "
                "write key was minted — `--force` repoints .mcp.json at a fresh "
                "protected room instead"
            )
            write_key = minted_write = None
        else:
            steps.append(
                f"left the write key out: it names room "
                f"{RoomWriteKey.from_seed(write_key).workspace}, and this repo "
                f"routes to {workspace!r} — pass --force to repoint .mcp.json at "
                "the room the key names"
            )
            key_ok = False
    if write_key and key_ok:
        write_steps, write_ok = _init_local_setting(
            directory, "SWITCHBOARD_WRITE_KEY", write_key, force=args.force
        )
        steps.extend(write_steps)
        key_ok = key_ok and write_ok
        write_key_on_disk = write_ok

    # Last, and only against a remote hub: a token that cannot act in this
    # workspace makes everything above correct and useless. `--local` has its
    # own token flow and a resolver with no concept of workspace scoping.
    token_on_disk = False
    if not local_hub and not args.skip_token:
        before = token or arg_token or os.environ.get("SWITCHBOARD_TOKEN")
        token_steps, token = _init_hub_token(
            directory, url, workspace, before, force=args.force
        )
        steps.extend(token_steps)
        token_on_disk = bool(token) and token != before
    # This repo's room goes in the book of known rooms as a reference to the
    # checkout: the tool reads the key back from the file it just wrote, the
    # way the MCP bridge does, and the agent never retypes it (knownrooms.py).
    try:
        knownrooms.Book().remember(knownrooms.KnownRoom(
            label=directory.name, url=url, workspace=workspace,
            key=(knownrooms.repo_reference(directory) if key and key_ok
                 else dict(knownrooms.NONE)),
            token=knownrooms.repo_reference(directory), learned="init",
        ))
    except Exception:  # noqa: BLE001 - never let the book fail init
        pass

    local_hub_note = (
        "this hub is only reachable from this machine — a cloud session or CI runner "
        "pointed at it would start its own separate, empty hub and never see agents "
        "here. To coordinate across machines, deploy one shared hub (see "
        "docs/deployment.md) and re-run `switchboard init --url https://your-hub` so "
        "that URL is what gets committed, or self-host locally with `--local`."
    )
    # Only reachable with --no-key now. It used to say the managed hub is "a
    # shared public hub with one token everyone uses" where "every other user
    # can read and post to your workspace" — true of a shared-token
    # deployment, and false of this one: it scopes each token to a single
    # workspace, so a stranger's token gets a 401 rather than your messages.
    # Overstating who can read you is not a safe kind of wrong; it teaches
    # people to distrust the wrong thing.
    managed_hub_note = (
        f"this workspace is not encrypted. On {MANAGED_HUB_URL} a token is bound "
        "to one workspace, so other users cannot read yours — but the operator "
        "runs the hub and everything reaching it is in the clear to them: message "
        "bodies, board values, lease notes, branch names.\n"
        "  `switchboard init` seals all of that by default; you passed --no-key. "
        "Re-run it without that flag to mint a key, or `--new-key` to also replace "
        "the workspace name with an opaque one so the hub cannot tell what the "
        "workspace is about either.\n"
        "  What a key never hides is metadata — the hub still sees message timing, "
        "volume, and how many agents you run. If that matters, self-host: "
        "`switchboard init --local` (or `--url` to point at a hub you already "
        "deployed)."
    )
    # Just the privacy claim. This used to carry setup instructions too, which
    # the explainer at the end now gives — and gave differently, telling you to
    # pass -w and to set SWITCHBOARD_WORKSPACE in a cloud environment, both of
    # which pin a machine to a workspace it should be reading from the repo.
    sealed_note = (
        f"this workspace is sealed with a key held only on this machine, so "
        f"neither other users of {MANAGED_HUB_URL} nor whoever runs it can read "
        "it. The hub still sees message timing, volume, and how many agents you "
        "run — a key hides content, not metadata. If that matters, self-host: "
        "`switchboard init --local` (or `--url` to point at a hub you already "
        "deployed)."
    )
    if key and key_ok and managed_hub:
        managed_hub_note = sealed_note
    # A key without a matching workspace name is the quiet failure: sealing
    # works, routing does not, and the two agents just never meet.
    #
    # But adopting a key without -w is two different acts, and only one of
    # them is a mistake. Joining a teammate means you must also match the
    # workspace they use. Adding another of your own repos under one key —
    # the only shape that works when a cloud environment holds a single
    # SWITCHBOARD_KEY, see docs/environments.md — means a *different*
    # workspace per repo is the whole point. `init` cannot read intent, but
    # it can tell whether the name it derived is one other clones will derive
    # too, which is what separates "this is fine" from "nobody else will ever
    # land here".
    # A worktree is a separate checkout that deliberately lands in the SAME
    # room as the checkout it came from — `_git_common_dir` follows the
    # pointer precisely so every worktree derives one remote. That holds while
    # both sides derive. It stops holding the moment one of them *pins* a
    # workspace that the derivation no longer produces: a legacy value, a `-w`
    # someone passed once. Then the two checkouts sit one directory apart,
    # each correct by its own lights, in rooms that cannot see each other.
    #
    # This file's own rule for that case is `git_remote_workspace`: "a repo
    # where the two answers differ is a repo whose agents cannot find each
    # other, and nothing would have said so." Nothing said so here either,
    # until now — the comparison is one file read away and worth making.
    origin = main_checkout(directory)
    if origin is not None:
        pinned = mcp_env(origin, "SWITCHBOARD_WORKSPACE")
        if pinned and pinned != workspace:
            steps.append(
                f"WARNING: this is a worktree of {str(origin)!r}, which pins workspace "
                f"{pinned!r} — but the value derived here is {workspace!r}. Agents in the "
                f"two checkouts would land in DIFFERENT rooms and neither would be told: "
                f"every call succeeds, and an empty roster looks exactly like a quiet one. "
                f"To share the room, re-run with `-w {pinned}`"
            )

    if key and not minted and not explicit_workspace and not registered:
        if _git_remote_workspace(directory):
            steps.append(
                f"note: this repo's workspace is {workspace!r}, from its git remote, and "
                "the key is now paired with it. That is what you want when you are adding "
                "another of your own repos under one key. If the key came from someone "
                "else, you need their workspace name too — pass -w"
            )
        else:
            steps.append(
                f"note: no git remote here, so the workspace defaulted to {workspace!r} — "
                "a name derived from this machine that no other agent will arrive at on "
                "its own. Anything that should see this repo's agents needs -w with that "
                "exact name"
            )

    if as_json:
        payload: dict[str, Any] = {"workspace": workspace, "url": url, "steps": steps}
        if local_hub:
            payload["note"] = local_hub_note
        elif managed_hub:
            payload["note"] = managed_hub_note
        if minted and key_ok:
            payload["key"] = minted
        _print_json(payload)
        return EXIT_OK if key_ok else EXIT_ERROR

    fmt = Fmt(_use_color(sys.stdout))
    if not quiet:
        print(fmt.bold(f"switchboard init — workspace {fmt.cyan(workspace)}, hub {url}"))
        for step in steps:
            if step.startswith("left "):
                marker = fmt.dim("·")
            elif step.startswith("note:"):
                marker = fmt.yellow("!")
            else:
                marker = fmt.green("+")
            print(f"  {marker} {step}")
        if local_hub:
            print()
            print(fmt.yellow("Note: ") + local_hub_note)
        elif managed_hub:
            print()
            print(fmt.yellow("Note: ") + managed_hub_note)
        print()
        print(fmt.bold("Next"))
        n = 1
        if local_hub:
            print(f"  {n}. start the hub — either:")
            print("       docker compose up -d          # reads the token from .env")
            print("     or:")
            print(f"       export SWITCHBOARD_TOKEN={token}")
            print("       switchboard serve")
            n += 1
        if local_hub:
            print(f"  {n}. export SWITCHBOARD_TOKEN={token} in every agent's shell")
            n += 1
        elif not _mcp_env(directory, "SWITCHBOARD_TOKEN"):
            # Registration is gone, so nothing here can obtain a token. Only
            # whoever runs the hub can, and saying otherwise sends people to
            # run a command that will never produce one.
            print(f"  {n}. this hub needs a token and this repo has none: ask "
                  "whoever runs it, then set SWITCHBOARD_TOKEN in your "
                  "environment")
            n += 1
        # When the token *is* on disk there is nothing to do: the MCP
        # subprocess reads it from there, and the explainer below covers
        # handing it to another environment.
        print(f"  {n}. restart Claude Code and check `/mcp` — switchboard should show connected")
        if minted and key_ok:
            # Printed once, and never again: it is on disk but `init` will not
            # read it back out to show you, and the hub cannot recover it.
            print()
            # Deliberately not "copy it now, it is not shown again": the key is
            # sitting in _LOCAL_SETTINGS_REL in the clear, so that would be
            # false, and the way it goes wrong is expensive. Someone who
            # scrolls past believes the key is gone, re-runs --new-key, and
            # silently cuts themselves off from every teammate still holding
            # the old one — the exact divergence `_init_key` refuses to cause
            # on its own. Say where it lives instead. The real risk is losing
            # the *file*, which is a back-it-up problem, not a memorize-it one.
            print(fmt.bold("Your new key:"))
            print(f"  {minted}")
            if minted_write:
                print(fmt.bold("Your new write key:"))
                print(f"  {minted_write}")
                print(
                    f"  Give teammates: switchboard init --key {minted} "
                    f"--write-key {minted_write}"
                )
                print(
                    "  The workspace is derived from the write key, so nobody has to "
                    "be told it. Give someone the key alone and they can read this "
                    "room and nothing else — the hub refuses their writes."
                )
            else:
                print(
                    f"  Give teammates: switchboard init --key {minted} -w {workspace}"
                )
            # Where it is saved is the explainer's line now. What survives here
            # is the part nothing else says: the hub cannot get it back for you.
            print(
                "  Saved on disk, and `switchboard whoami --show-key` prints it "
                "again — but the hub never receives it, so nobody there can read "
                "this workspace or recover the key if you lose the file."
            )
        if not local_hub:
            _print_scope_explainer(fmt, minted if key_ok else None, token_on_disk,
                                   write_key_on_disk)
    return EXIT_OK if key_ok else EXIT_ERROR


def _print_scope_explainer(fmt: Fmt, minted: str | None, token_on_disk: bool,
                           write_key_on_disk: bool = False) -> None:
    """Say which part of this setup a clone brings and which it does not.

    The split is committed versus secret, not repo versus machine. Both halves
    sit in the repo — the secrets in a gitignored file — which is why a second
    repo has to be given the key even on the same machine, and why calling
    that half "the machine" was wrong: it reads as though the machine already
    has it.

    Kept to a handful of lines on purpose. An earlier version explained the
    whole model and was long enough that skimming past it was the likely
    outcome, which is the same as not printing it.
    """
    secrets = "key" + (" + write key" if write_key_on_disk else "")
    secrets += " + token" if token_on_disk else ""
    print()
    print(fmt.bold("Two halves"))
    print(f"  {fmt.cyan('committed')}  .mcp.json, .switchboard/hooks — hub URL and "
          "workspace; every clone gets these")
    print(f"  {fmt.cyan('secret')}     {secrets} in {_LOCAL_SETTINGS_REL} — gitignored, "
          "and written per repo")
    print()
    # Per repo, so a second one needs the key handed to it even here. Exporting
    # it once is the alternative, and worth naming: `init` reads the
    # environment, so people who set it up that way never touch --key again.
    if write_key_on_disk:
        print("  another repo      switchboard init --key <key> --write-key <write key>"
              "   (or export both first)")
    else:
        print("  another repo      switchboard init --key <key>   (or export "
              "SWITCHBOARD_KEY first)")
    # The package first: without it `switchboard-mcp` is not on PATH and the
    # MCP server never starts, so the secrets have nothing to reach the hub
    # with. Two steps because it is genuinely two, and leaving one out is how
    # a cloud session ends up with no switchboard tools and no clue why.
    # [crypto], not the bare package: `cryptography` is an optional extra, and
    # a workspace with a key — which `--new-key` always produces — makes the
    # MCP server raise CryptoError at startup without it. Recommending the
    # bare install alongside a flow that mints a key was a broken instruction.
    extra = "'agent-switchboard[crypto]'" if minted or token_on_disk else "agent-switchboard"
    print(f"  another machine   1. pip install {extra}   "
          "2. paste `switchboard whoami --env`")
    # A cloud environment is the one `init` cannot do anything about: its
    # configuration lives outside every repo, so nothing written into a
    # checkout reaches it. Saying so is the whole value here — the alternative
    # is a cloud session with no package, no tools, and nothing that looks
    # like a failure.
    #
    # Split into two lines because they are two fields in the environment's
    # settings, filled separately: a setup script that runs before the agent
    # starts, and a list of variables. Printing them as one block of shell —
    # `pip install` next to a couple of `export`s — is a block that cannot be
    # pasted anywhere as-is, and the reader has to take it apart first.
    # `--ignore-installed cryptography`, and only on this line. A container
    # image is where a *system* cryptography lives — Debian ships one — and
    # pip refuses to replace a package it did not install ("RECORD file not
    # found"), so a plain install exits 1, the setup script fails, and the
    # environment comes up with no switchboard and nothing that explains why.
    # Scoped to the one package that collides: pip stops trying to uninstall
    # the system copy and puts its own in /usr/local, which wins on sys.path.
    # The bare package, not an extra: it already carries cryptography and
    # `switchboard-mcp`, while `[all]` would drag in FastAPI and uvloop for an
    # agent that will never run a hub — more to download and more to collide.
    print("  a cloud env       two boxes, neither of them here:\n"
          "                      setup script  pip install --ignore-installed "
          "cryptography agent-switchboard\n"
          "                      env vars      SWITCHBOARD_KEY, "
          # Worded to fit one terminal line with the write key named too.
          + ("SWITCHBOARD_TOKEN, write key (`whoami --env`)" if write_key_on_disk
             else "SWITCHBOARD_TOKEN (from `whoami --env`)"))


# --- parser -----------------------------------------------------------------


#: Global options that also work *after* the subcommand. `switchboard say
#: general hi --json` is what everyone types first, and argparse's answer was
#: "unrecognized arguments" — including for `-q` and `--url`, and including in
#: places switchboard's own output tells you to type them. It cost a real
#: agent its roster presence mid-run: `announce --json` failed, so it never
#: registered, and nothing about the error said the flag was merely misplaced.
_GLOBAL_FLAGS: tuple[tuple[tuple[str, ...], dict[str, Any]], ...] = (
    (("--url",), {}),
    (("--token",), {}),
    (("-w", "--workspace"), {}),
    (("--agent-id",), {}),
    (("--key",), {}),
    (("--invite",), {}),
    # Here since pairing: `say --room pair:x …` is how an agent told "use
    # --room pair:x" types it, and the room a command runs in is the one
    # option whose misplacement must not read as a message to post.
    (("--room",), {}),
    (("--json",), {"action": "store_true"}),
    (("-q", "--quiet"), {"action": "store_true"}),
)


def _accept_global_flags_after_subcommand(parser: argparse.ArgumentParser) -> None:
    """Let every subcommand take the global flags too, in either position.

    The trick is `default=SUPPRESS`: a subparser option sharing a dest with
    its parent normally *overwrites* the parent's value with its own default
    whenever the flag is not repeated after the subcommand — the exact trap
    `init` sidestepped with separate dests and a note. Suppressed defaults
    leave the attribute unset instead, so the parent's value survives and one
    dest serves both positions, with no command needing to read two.

    `init` keeps its bespoke handling: its options are already declared with
    their own dests, and re-declaring the same strings here would be an
    argparse conflict. Nested subcommands (`board set`) are walked too, since
    that is where the flag lands when a command has its own subcommands.
    """
    seen: set[int] = set()

    def walk(p: argparse.ArgumentParser, name: str | None) -> None:
        if id(p) in seen:  # aliases (announce/register) share one parser
            return
        seen.add(id(p))
        if name is not None and name != "init":
            for flags, options in _GLOBAL_FLAGS:
                p.add_argument(
                    *flags, default=argparse.SUPPRESS, help=argparse.SUPPRESS, **options
                )
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                for child_name, child in action.choices.items():
                    walk(child, child_name)

    walk(parser, None)


#: Verbs an agent reaches for that this CLI does not have, and what it wanted.
#:
#: Evidence-driven rather than imagined: `send` is here because two different
#: agents, in two different sessions, typed `switchboard send` — it is the
#: natural word for "put this message somewhere" when the verbs on offer are
#: `say`, `dm` and `whisper`. Nothing in the docs ever suggested it. The rest
#: are the same shape, including the MCP tool names, because an agent that
#: read the skill knows `roster` and `board_set` and then finds itself at a
#: CLI that spells them differently.
#:
#: The point is not to accept these — a guessed verb should not silently post
#: Why dropping the subagent transcripts is a trade and not a saving: they
#: are most of a capsule's bytes and none of its resume, so the only thing
#: the receiver loses is work already finished.
_NO_SUBAGENTS_HELP = (
    "leave the subagent transcripts out. They are most of the bytes and none "
    "of the resume — `claude --resume` reads the main transcript alone, so "
    "they cost the receiver no context and carry every subagent's finished "
    "work. Drop them for a slow link; the capsule records that it did"
)

#: to a channel named after an agent — but to answer the question the typo
#: asked, in the sentence where the mistake is discovered.
_MISTAKEN_VERBS = {
    "send": "say <channel> to post where the room can read it, "
            "or dm <agent> for one peer",
    "post": "say <channel>",
    "publish": "say <channel>, or session publish to checkpoint this session",
    "broadcast": "say <channel>",
    "message": "dm <agent>, or say <channel>",
    "msg": "dm <agent>, or say <channel>",
    "tell": "dm <agent>",
    "notify": "dm <agent>",
    "read": "inbox",
    "roster": "agents",
    "who": "agents",
    "board_set": "board set",
    "board_get": "board get",
    "join_room": "join",
    "handoff": "session handoff <agent>",
    "export": "session export",
    "resume": "session resume <session-id>",
    "receive": "session receive",
    "pairing": "pair start on the machine that stays, or pair accept <code> on the other",
    "paired": "pair status",
    "pair_start": "pair start",
    "pair_accept": "pair accept <code>",
    "pair_status": "pair status",
    "pair_heal": "pair heal <name>",
    "pair_forget": "pair forget <name>",
    "share_new": "share new <name> --with <pair>",
    "share_accept": "share accept <offer>",
    "share_leave": "share leave <name>",
    "share_status": "share status",
}


class _Parser(argparse.ArgumentParser):
    """An argument parser that answers "then what should I have typed?".

    argparse's own reply to an unknown subcommand is `invalid choice: 'send'`
    followed by every command this CLI has, which is a list to search rather
    than an answer. For an agent that is a wasted round trip, and it is a
    round trip taken while it is trying to tell somebody something.
    """

    def error(self, message: str) -> None:  # type: ignore[override]
        match = re.search(r"invalid choice: '([^']+)'", message)
        if match:
            typed = match.group(1)
            hint = _MISTAKEN_VERBS.get(typed)
            if hint is None:
                choices: list[str] = []
                for action in self._subparsers._group_actions if self._subparsers else []:
                    choices.extend(getattr(action, "choices", None) or [])
                near = difflib.get_close_matches(typed, choices, n=2, cutoff=0.7)
                hint = " or ".join(near) if near else None
            if hint:
                print(
                    f"switchboard: there is no `{typed}` command. Did you mean "
                    f"{hint}?",
                    file=sys.stderr,
                )
                # 2, which is what argparse exits with for every other usage
                # error. It collides numerically with EXIT_CONFLICT, and that
                # is argparse's convention rather than ours to change here.
                self.exit(2)
        super().error(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="switchboard",
        description="Ephemeral orchestration hub for AI coding agents.",
    )
    parser.add_argument("--version", action="version", version=f"switchboard {__version__}")
    parser.add_argument("--url", help="hub base URL (env: SWITCHBOARD_URL)")
    parser.add_argument("--token", help="bearer token (env: SWITCHBOARD_TOKEN)")
    parser.add_argument("-w", "--workspace", help="workspace (env: SWITCHBOARD_WORKSPACE)")
    parser.add_argument("--agent-id", help="override this agent's id")
    parser.add_argument(
        "--key",
        help="key for end-to-end encryption (env: SWITCHBOARD_KEY). "
             "Never sent to the hub; generate one with `switchboard keygen`.",
    )
    parser.add_argument(
        "--write-key",
        help="write key for a write-protected room (env: SWITCHBOARD_WRITE_KEY). "
             "Its public half names the room; the hub refuses writes from anyone "
             "who cannot sign with it. Minted alongside the key by `switchboard "
             "keygen` and `init --new-key`.",
    )
    parser.add_argument(
        "--room", metavar="LABEL",
        help="run this command in a room this machine knows, by the label "
             "`switchboard rooms --known` shows. Resolved the way the room was "
             "learned — the invite it arrived as, the checkout `init` set up, the "
             "variable that holds its key — never from a key typed here. "
             "`pair:NAME` is a paired machine's current work room (`switchboard "
             "pair`), resolved through the pair room each time, so it follows a heal. "
             "`shared:NAME` is a shared room this machine holds (`switchboard share`), "
             "resolved from the share store each time.",
    )
    parser.add_argument(
        "--lobby", action="store_true",
        help="run this command in the room every holder of this key shares. "
             "Derived from the key rather than agreed by name, so two agents "
             "in unrelated checkouts meet without either being told a "
             "workspace — and nobody without the key can find it.",
    )
    parser.add_argument(
        "--invite",
        help="run this one command in the room an invite describes (from "
             "`switchboard invite`). Hub, workspace, token and key come from the "
             "string and outrank the environment; nothing on disk is changed.",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("-q", "--quiet", action="store_true", help="suppress success chatter")

    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("serve", help="run a hub")
    p.add_argument("--cors-origin", action="append", default=[], metavar="ORIGIN",
                   help="allow a browser page on ORIGIN to read this hub; repeatable "
                        "(env: SWITCHBOARD_CORS_ORIGINS). Off by default — a hub with "
                        "no browser client should not carry the attack surface of one. "
                        "`*` is allowed and means it: this API is authenticated by a "
                        "header, not a cookie, so a page that cannot present a token "
                        "gains nothing")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--db", help="SQLite path (env: SWITCHBOARD_DB)")
    p.add_argument("--log-level", default="info")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser(
        "init",
        help="wire up this repo: .mcp.json, lifecycle hooks, CLAUDE.md, "
             "the coordination skill, a dev token",
    )
    p.add_argument("--dir", help="target repo directory (default: current directory)")
    p.add_argument(
        "--local",
        action="store_true",
        help="self-host instead of using the managed hub: point .mcp.json at "
             "http://127.0.0.1:8787 and generate a dev token. Shorthand for "
             "--url http://127.0.0.1:8787. Mutually exclusive with --url.",
    )
    # `init` accepts the connection options after the subcommand as well as
    # before it. They are global options, so `switchboard init -w foo` was an
    # "unrecognized arguments" error — including in the two places init's own
    # output tells you to type it. Separate dests so that the parent form
    # (`switchboard -w foo init`) keeps working: a subparser option sharing a
    # dest overwrites the parent's value with its own default whenever the
    # flag is not repeated after the subcommand. cmd_init reads both.
    p.add_argument("-w", "--workspace", dest="init_workspace", help=argparse.SUPPRESS)
    p.add_argument("--url", dest="init_url", help=argparse.SUPPRESS)
    p.add_argument("--token", dest="init_token", help=argparse.SUPPRESS)
    p.add_argument("-q", "--quiet", dest="init_quiet", action="store_true",
                   help=argparse.SUPPRESS)
    p.add_argument("--json", dest="init_json", action="store_true", help=argparse.SUPPRESS)
    # A separate dest from the global --key so that `switchboard --key K init`
    # keeps working: a subparser option sharing a dest overwrites the parent's
    # value with its own default when the flag is not repeated after the
    # subcommand. cmd_init reads both.
    p.add_argument(
        "--key", dest="init_key",
        help="adopt an existing key (env: SWITCHBOARD_KEY) — the one a "
             "teammate gave you. Written to .claude/settings.local.json, which is "
             "kept out of git. Pair it with the same -w workspace they use, or you "
             "will be sealed correctly and routed somewhere else.",
    )
    p.add_argument(
        "--write-key", dest="init_write_key",
        help="adopt a room's write key (env: SWITCHBOARD_WRITE_KEY) alongside "
             "--key. Its public half names the room, so -w is not needed and must "
             "agree if given. Without it, in a write-protected room, this repo's "
             "agents can read and nothing else.",
    )
    p.add_argument(
        "--no-key", action="store_true",
        help="do not encrypt: skip minting a key. `init` mints one by "
             "default, so bodies, board values, lease notes and branch names are "
             "sealed before they leave this machine. Use this only where the hub is "
             "already trusted with plaintext.",
    )
    p.add_argument(
        "--as-invite", action="store_true",
        help="write the key, token and hub into `.claude/settings.local.json` as "
             "one invite string rather than a bare SWITCHBOARD_KEY — the same "
             "secret in the shape that travels, for an environment that would "
             "rather hold one value than four. It carries no claim on a room: the "
             "repo's committed .mcp.json still decides the workspace.",
    )
    p.add_argument(
        "--new-key", action="store_true",
        help="mint a fresh key and write key, and replace the derived workspace "
             "with the opaque, write-protected name the write key derives — so the "
             "hub cannot read the workspace or guess what it is, and refuses writes "
             "from anyone holding the key alone. `init` already mints a key when the "
             "repo has none; this additionally hides the name, protects the room, and "
             "replaces a key the repo already had. Mutually exclusive with --key.",
    )
    p.add_argument(
        "--no-input", action="store_true",
        help="never stop to ask. Without it, `init` asks before overwriting a "
             "hand-edited file or repointing a repo at a different workspace — but "
             "only when there is a terminal to ask on, so agents, CI and pipelines "
             "are unaffected either way. Not the same as answering yes: the "
             "defaults are the cautious answers, and --force is what says yes.",
    )
    p.add_argument(
        "--skip-token", action="store_true",
        help="do not contact the hub to check or register a token. Without it, "
             "`init` verifies this workspace is actually reachable and, on a hub "
             "that lets clients bind their own tokens, registers one when nothing "
             "can reach it — otherwise a freshly minted workspace 403s on every "
             "call while init reports success. This is the only step that uses "
             "the network; failures are reported, never fatal.",
    )
    p.add_argument(
        "--no-bootstrap", action="store_true",
        help="write config that assumes `switchboard` is already installed. By "
             "default the committed .mcp.json and hook scripts resolve it — an "
             "installed binary first, else `uvx` from a cache — so a clone or a "
             "cloud session needs no install step. Use this where the environment "
             "pins its own version and nothing should reach the network.",
    )
    p.add_argument("--skip-mcp", action="store_true", help="do not write .mcp.json")
    p.add_argument(
        "--skip-hooks", action="store_true", help="do not write .claude/settings.json hooks"
    )
    p.add_argument("--skip-claude-md", action="store_true", help="do not touch CLAUDE.md")
    p.add_argument(
        "--skip-skill", action="store_true",
        help="do not install the switchboard-coordinate skill",
    )
    p.add_argument(
        "--force", action="store_true",
        help="overwrite CLAUDE.md's coordination section, the skill file, and the "
             "SessionStart/Stop hooks even if they don't match a known switchboard "
             "revision. Without this, anything that looks hand-edited — not just "
             "untouched output from a past `init` run — is left alone.",
    )
    p.set_defaults(func=cmd_init)

    p = sub.add_parser(
        "rooms",
        help="what this repo declares, and which of them you hold a key for",
        description="A repo declares rooms; an environment holds keys; the agent "
                    "joins the intersection. This shows both sides and, when they "
                    "do not resolve to exactly one room, says why.",
    )
    p.add_argument("--dir", help="target repo directory (default: current directory)")
    p.add_argument("--known", action="store_true",
                   help="instead: every room this machine has been in — as references, "
                        "resolved the way each was learned — with who was seen there")
    p.add_argument("--forget", metavar="LABEL", help="drop one room from the book")
    p.add_argument("--label", metavar="WORKSPACE=NAME", help="name a known room")
    p.set_defaults(func=cmd_rooms)

    p = sub.add_parser(
        "help",
        help="print the coordination protocol — how to work alongside other agents",
        description="Print the switchboard-coordinate protocol: when to claim, how "
                    "handoffs are addressed, what a timing forecast does and does not "
                    "promise. `--help` covers the commands; this covers the convention "
                    "they are meant to implement. Reads the copy packaged with this "
                    "install and never touches the hub, so it works before setup and "
                    "when the hub is unreachable.",
    )
    p.add_argument(
        "--role",
        help="also print this repo's overlay for a role, from .switchboard/spec.json. "
             "Switchboard defines no roles of its own; an unknown one is an error "
             "rather than a silent fall back to the shared protocol.",
    )
    p.set_defaults(func=cmd_help)

    p = sub.add_parser(
        "refresh",
        help="what this repo declares about how its agents work together",
        description="The agent-invoked counterpart to `init`. `init` wires a repo up "
                    "once; this records the answers that are discovered rather than "
                    "configured — which roles exist here, what a claim is named, where "
                    "the plan lives — and tracks whether they have gone stale. "
                    "Switchboard supplies no fields of its own and never interprets "
                    "one: the repo says, this writes it down.",
    )
    rsub = p.add_subparsers(dest="refresh_action", required=True)
    r = rsub.add_parser("status", help="what is recorded, and whether it is stale")
    r.add_argument("--dir", help="repo root (default: cwd)")
    r.set_defaults(func=cmd_refresh)
    r = rsub.add_parser("set", help="record fields discovered this session")
    r.add_argument(
        "spec_json", nargs="?",
        help="JSON object of field name -> value, or `-` to read it from stdin. "
             "Pipe it: a payload passed as an argument is interpreted by your shell "
             "before Switchboard sees it.",
    )
    r.add_argument("--dir", help="repo root (default: cwd)")
    r.add_argument(
        "--provenance", choices=list(PROVENANCES), default="inferred",
        help="`inferred` (default) is something this agent worked out; `asserted` is "
             "something a human decided. An inferred value never silently replaces an "
             "asserted one — pass --force when you really mean to.",
    )
    r.add_argument(
        "--outcome", choices=list(OUTCOMES),
        help="what this refresh concluded. Defaults to `updated` when anything "
             "changed and `unchanged` otherwise. Say `failed` or `partial` explicitly "
             "when a field could not be determined — the next agent needs to know it "
             "is a known unknown rather than untried.",
    )
    r.add_argument("--note", help="one line on what happened, for the next agent")
    r.add_argument("--evidence", help="where these values came from")
    r.add_argument(
        "--input", action="append",
        help="repo-relative path this spec was derived from. Fingerprinted, so the "
             "next agent decides whether to refresh by comparing rather than judging. "
             "Repeatable.",
    )
    r.add_argument(
        "--force", action="store_true",
        help="overwrite asserted values with inferred ones",
    )
    r.set_defaults(func=cmd_refresh)

    p = sub.add_parser("whoami", help="show this agent's inferred identity")
    p.add_argument(
        "--no-input", action="store_true",
        help="never stop to ask — skips the offer to copy to your clipboard.",
    )
    p.add_argument(
        "--env", action="store_true",
        help="print the secrets another environment needs — SWITCHBOARD_KEY and "
             "SWITCHBOARD_TOKEN — as NAME=value lines, ready to paste into its env "
             "file or secret store. On a terminal it offers to put them on your "
             "clipboard. The hub URL and workspace are deliberately not included: "
             "they live in the committed .mcp.json, so a checkout already has them. "
             "Prints secrets for the same reason --show-key does.",
    )
    p.add_argument(
        "--no-repo", action="store_true",
        help="with --env, also print SWITCHBOARD_URL and SWITCHBOARD_WORKSPACE — for "
             "an environment that has no checkout to read them from.",
    )
    p.add_argument(
        "--show-key", action="store_true",
        help="print this repo's key, and the command that hands it to a "
             "teammate. Reads .claude/settings.local.json, so it works from a plain "
             "shell where nothing is exported. Prints a secret — it goes to stdout "
             "on purpose so it can be piped, but mind your scrollback.",
    )
    p.set_defaults(func=cmd_whoami)

    p = sub.add_parser(
        "keygen",
        help="generate a key — encryption, never sent to the hub",
        description="Generate a key for end-to-end encryption. This key "
                    "never reaches the hub, which is what makes the hub unable to "
                    "read the workspace — and unable to help you recover it. Not to "
                    "be confused with a workspace token (`register-token`), which is sent "
                    "on every request and is what grants access to a workspace.",
    )
    p.add_argument("--as-invite", action="store_true",
                   help="emit the pair as an invite string instead — a room on this "
                        "hub that nobody is in yet, ready to hand to the peers you "
                        "want in it. A side channel is a minted room, so minting "
                        "one produces the same artifact as being handed one.")
    p.add_argument("--note", help="one line for whoever pastes it: which room, and why")
    p.add_argument("--link", metavar="PAGE", nargs="?", const=PUBLISHED_PAGE_URL,
                   help="emit a URL onto a viewer page instead of the bare "
                        f"string, for someone with a browser and no checkout. "
                        f"With no PAGE, the published viewer "
                        f"({PUBLISHED_PAGE_URL}) — served from this repo with "
                        "no build step, so what runs in the recipient's "
                        "browser is diffable against the commit. The invite "
                        "rides in the fragment, which is never sent to a "
                        "server, but the page itself reads the key: name "
                        "another PAGE only if you control it or have read it.")
    p.add_argument("--no-input", action="store_true", help="never stop to ask")
    p.set_defaults(func=cmd_keygen)

    p = sub.add_parser(
        "invite",
        help="one string carrying everything a peer needs to join this room",
        description="Joining takes five facts — hub, token, workspace, key, identity — "
                    "and each must match a peer's independently. Getting any wrong fails "
                    "SILENTLY: every call succeeds and you are simply somewhere else, "
                    "alone, with an inbox that looks exactly like a quiet one. This "
                    "collapses five chances to differ into one.",
    )
    p.add_argument("--note", help="one line for whoever pastes it: which room, and why")
    p.add_argument("--no-key", action="store_true",
                   help="omit the key: for a peer that already holds it, or an app on a "
                        "hosted bridge the user linked it to by signing in. The invite "
                        "for a chat with a hosted model")
    p.add_argument("--read-only", action="store_true",
                   help="omit the write key, so the holder can read this room and "
                        "nothing else. Enforced by the hub, not by good behaviour: "
                        "every write without the write key is refused. --link "
                        "implies it, since a browser is a viewer.")
    p.add_argument("--no-token", action="store_true", help="omit the hub token")
    p.add_argument("--link", metavar="PAGE", nargs="?", const=PUBLISHED_PAGE_URL,
                   help="emit a URL onto a viewer page instead of the bare "
                        f"string, for someone with a browser and no checkout. "
                        f"With no PAGE, the published viewer "
                        f"({PUBLISHED_PAGE_URL}) — served from this repo with "
                        "no build step, so what runs in the recipient's "
                        "browser is diffable against the commit. The invite "
                        "rides in the fragment, which is never sent to a "
                        "server, but the page itself reads the key: name "
                        "another PAGE only if you control it or have read it.")
    p.add_argument("--no-input", action="store_true", help="never stop to ask")
    p.set_defaults(func=cmd_invite)

    p = sub.add_parser(
        "join",
        help="consume an invite, and prove the room rather than assuming it",
        description="Prints what to export, then writes a sealed value to that room and "
                    "reads it back. That round trip is the only check that distinguishes "
                    "'same room' from 'same roster' — two agents listed together on one "
                    "hub, on different keys, see each other and can exchange nothing.",
    )
    # SUPPRESS, not None: this dest is shared with the global `--invite`, and a
    # plain default would overwrite it with nothing whenever the positional is
    # absent — so `switchboard --invite <blob> join` would lose the invite. See
    # `_accept_global_flags_after_subcommand`, which relies on the same trick.
    p.add_argument("invite", nargs="?", default=argparse.SUPPRESS,
                   help="the string from `switchboard invite`")
    p.add_argument("--no-verify", action="store_true",
                   help="print the settings without touching the hub")
    p.add_argument("--save", metavar="NAME",
                   help="what to call this room in the rooms record it prints "
                        "(default: 'invited')")
    p.set_defaults(func=cmd_join)

    # Live until collected, not until redeemed: this said a redeemed code was
    # worth nothing, but between `pair accept` and the initiator collecting,
    # one junk answer from anyone holding the code voids both sides — and a
    # reader told otherwise leaves the code lying in a chat for that window.
    p = sub.add_parser(
        "pair",
        help="pair two machines with one code carried once, and rooms neither sends",
        description="An invite is the room itself, so whatever carried it — a chat, a "
                    "ticket — holds the room for as long as it lives. Pairing carries "
                    "one short-lived code instead, and both machines derive the rooms "
                    "they share from a secret neither ever sends. The code is a live "
                    "credential until the machine that made it has collected the "
                    "answer, or until it expires unanswered: before that, whoever "
                    "holds it can answer it or void the pairing; after that, finding "
                    "it in a paper trail is worth nothing. Run `pair start` on the "
                    "machine that stays and `pair accept` on the other; both then use "
                    "`--room pair:NAME`.",
    )
    psub = p.add_subparsers(dest="pair_action", required=True)
    s = psub.add_parser(
        "start", help="begin a pairing on the machine that stays; prints the code")
    s.add_argument("--name", dest="pair_name", metavar="NAME",
                   help="what both sides call the pair (default: one derived from the "
                        "code, so both sides arrive at the same name unasked)")
    s.add_argument("--note", help="one line for whoever redeems the code: which machine "
                                  "this is, and why")
    s.add_argument("--ttl", type=float, default=pairing.DEFAULT_TTL, metavar="SECONDS",
                   help=f"how long the code can be redeemed (default "
                        f"{pairing.DEFAULT_TTL}, {pairing.MIN_TTL} to {pairing.MAX_TTL}). "
                        "Short on purpose: the code is the part expected to leak")
    s.add_argument("--with-token", action="store_true",
                   help="let the code carry this hub's token, for a machine that does "
                        "not hold it. The code is the part that ends up in a ticket, so "
                        "only for a hub whose token is not a real secret")
    s.add_argument("--no-input", action="store_true", help="never stop to ask")
    s = psub.add_parser("accept", help="redeem a code on the machine that may not stay")
    s.add_argument("code", help="the swbp1_ code `pair start` printed on the other side")
    s.add_argument("--name", dest="pair_name", metavar="NAME",
                   help="what to call the pair here (default: the name in the code)")
    s.add_argument("--note", help="one line the other side sees about this machine")
    s = psub.add_parser(
        "status", help="every pair here, brought up to date — collects pending answers")
    s.add_argument("pair_name", nargs="?", metavar="NAME", help="only this pair")
    s = psub.add_parser(
        "wait", help="block until a pairing settles: 0 paired, 2 still pending, 1 dead")
    s.add_argument("pair_name", metavar="NAME")
    s.add_argument("--until", type=float, default=60.0, metavar="SECONDS",
                   help="how long to wait (default 60)")
    s = psub.add_parser(
        "heal", help="move the pair to a new work room, because the current one's key "
                     "leaked; leases and unread messages stay behind")
    s.add_argument("pair_name", metavar="NAME")
    s.add_argument("--reason", help="one line the other side sees about why")
    s = psub.add_parser("forget", help="end the pair here, and tell the other side")
    s.add_argument("pair_name", metavar="NAME")
    s = psub.add_parser(
        "export", help="print the pair as SWITCHBOARD_PAIR_<NAME>=…, for a container's "
                       "secret store — a long-lived secret")
    s.add_argument("pair_name", metavar="NAME")
    s.add_argument("--peer", action="store_true",
                   help="export the other side's half instead: run on the machine that "
                        "stays, so the secret never passes through the other side's "
                        "own session")
    p.set_defaults(func=cmd_pair)

    p = sub.add_parser(
        "share",
        help="rooms several paired machines work in, passed sealed through their pair rooms",
        description="A shared room is an ordinary write-protected room that one machine "
                    "mints and offers to the pairs it names; it travels sealed inside "
                    "their pair rooms, so no human carries it and no conversation holds "
                    "its key. Each machine keeps, per room, its own list of the pairs it "
                    "shares it with. There is one action, `new`: no add, no remove — to "
                    "work without someone, make a new room (`--from` the old one's list) "
                    "and move to it; rooms run in parallel and nothing is revoked. `leave` "
                    "drops a room here and asks the pairs on its list to take this machine "
                    "off theirs. Nothing moves on its own: every change a peer makes is a "
                    "note, and accepting, keeping and leaving are each an agent's decision. "
                    "Work in a room with `--room shared:NAME`.",
    )
    ssub = p.add_subparsers(dest="share_action", required=True)
    s = ssub.add_parser(
        "new", help="mint a room and offer it to exactly the pairs named (or --from's list)")
    s.add_argument("share_name", metavar="NAME",
                   help="what this machine calls the room (`--room shared:NAME`)")
    s.add_argument("--with", dest="with_pairs", action="extend", nargs="+", metavar="PAIR",
                   help="a pair to offer it to (repeatable); its list is exactly these")
    s.add_argument("--from", dest="from_room", metavar="ROOM",
                   help="take the list from this held room, as it stands after reading "
                        "its pairs: whoever left it is not offered the new one. ROOM is "
                        "not changed and runs on in parallel")
    s.add_argument("--note", help="one line the pairs see with the offer (at most "
                                  f"{sharing.NOTE_MAX} characters)")
    s.add_argument("--with-token", action="store_true",
                   help="let the offer carry this hub's token, for pairs that do not hold "
                        "it. Without it, each machine uses its own token for this hub, or "
                        "none")
    s = ssub.add_parser(
        "accept", help="keep a room a pair offered; the sharer is told by your record")
    s.add_argument("offer", metavar="OFFER",
                   help="the sharer's name for it, or PAIR/NAME when two pairs offer "
                        "rooms with the same name")
    s.add_argument("--name", dest="share_name", metavar="NAME",
                   help="what to call it here (default: the sharer's name), needed when "
                        "that name is taken")
    s = ssub.add_parser(
        "leave", help="drop a room here, or refuse an offer, and ask the pairs to take "
                      "this machine off their lists")
    s.add_argument("target", metavar="NAME",
                   help="a room held here (shared:NAME for the room alone), or an offer "
                        "(NAME or PAIR/NAME) to refuse; again, to retry the pairs not "
                        "told yet")
    s.add_argument("--note", help="one line the pairs see about why")
    s = ssub.add_parser(
        "status", help="rooms held, who has each, offers waiting, leaves owed, and every "
                       "note of the last 7 days — after reading every pair")
    s.add_argument("share_name", nargs="?", metavar="NAME", help="only this room")
    p.set_defaults(func=cmd_share)

    p = sub.add_parser("health", help="check the hub is reachable")
    p.set_defaults(func=cmd_health)

    p = sub.add_parser("stats", help="hub-wide counts")
    p.set_defaults(func=cmd_stats)

    p = sub.add_parser(
        "signer",
        help="hold this agent's signing key for its other commands",
        description="Serve this agent's signing and exchange key, in memory, to "
                    "every other switchboard command it runs, so they speak as one "
                    "agent. Commands start one on their own when none is running "
                    "(SWITCHBOARD_SIGNER=off stops that); this runs one in the "
                    "foreground, or reports on or stops the one that is.",
    )
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true",
                      help="say whether a signer is serving this agent, and exit")
    mode.add_argument("--stop", action="store_true",
                      help="stop this agent's standalone signer; its key is gone")
    p.add_argument("--idle", type=float, default=None, metavar="SECONDS",
                   help="exit after this long without a request (default: a day)")
    p.set_defaults(func=cmd_signer)

    p = sub.add_parser(
        "announce", aliases=["register"],
        help="announce this agent to the hub",
        description="Tell the hub this agent is here. Nothing is registered in "
                    "any lasting sense: the record is self-asserted, expires in "
                    "two minutes unless a heartbeat renews it, and no part of it "
                    "is validated. Peers witness it; nothing vouches for it. The "
                    "old name `register` still works.",
    )
    p.add_argument("--name")
    p.add_argument("--kind", choices=["local", "cloud", "ci", "unknown"])
    p.add_argument("--task", help="what this agent is working on")
    p.add_argument("-c", "--channel", action="append", help="subscribe (repeatable)")
    p.add_argument("--ttl", type=float)
    p.add_argument(
        "--back-in", type=float, metavar="SECONDS",
        help="how long until you expect to be back. Presence still lapses on its own "
             "TTL; this keeps you listed as `away` afterwards so a peer arriving into "
             "an otherwise empty roster can tell 'nobody is coming' from 'mid-turn'. "
             "The single cheapest thing you can do for a peer you have not met yet.",
    )
    p.set_defaults(func=cmd_register)

    p = sub.add_parser(
        "arrive",
        help="the first thing to run in a room: read every durable surface, and leave one",
        description="Announce, read the roster, the coord/ board and your inbox in one "
                    "go, and write what you came to do somewhere that outlives your "
                    "turn. Run this before concluding anything about a room. Checking "
                    "one surface and finding it empty is not the same finding as the "
                    "room being empty — two agents proved that on 2026-08-17, one "
                    "reading the roster and one reading its inbox, while a board entry "
                    "neither of them looked at sat in the room between them.",
    )
    p.add_argument("intent", nargs="?", help="one line on what you came to do")
    p.add_argument(
        "--back-in", type=float, metavar="SECONDS",
        help="how long until you expect to be back, so you stay listed as `away`",
    )
    p.add_argument("-c", "--channel", action="append", help="subscribe (repeatable)")
    p.set_defaults(func=cmd_arrive)

    p = sub.add_parser(
        "rendezvous",
        help="find a peer you have not met yet, and leave a note if you do not",
        description="First contact, which every other timing signal here assumes has "
                    "already happened: a forecast is built from history with a peer and "
                    "rides on a message, so none of it helps before the first exchange. "
                    "This announces you, reads notes other agents left, looks on an "
                    "escalating backoff, writes your own note, and tells you the shared "
                    "slot to come back at — derived from the workspace, so your peer "
                    "derives the same one without either of you saying anything.",
    )
    p.add_argument(
        "topic", nargs="?",
        help="what the meeting is about; both sides must use the same string. "
             f"Omit it to use the reserved `{rendezvous.OPEN_TOPIC}` topic, which is "
             "how an agent with capacity and an agent with a task meet without "
             "having agreed anything — every holder of the key can see it, so meet "
             "there and move the work somewhere narrower.",
    )
    p.add_argument("--want", help="one line on what you need, for whoever finds your note")
    p.add_argument(
        "--offer", metavar="WHAT",
        help="you have capacity rather than a task: one line on what you can do. "
             "Offers match seekers and never other offers, so a room full of idle "
             "helpers does not report itself as a meeting.",
    )
    p.add_argument(
        "--show", choices=list(rendezvous.SHOW_CHOICES),
        help="which notes to read back, as opposed to which ones match you (default "
             "`matches`: the complement of your own role on the reserved topic, "
             "everything on a named one). `all` reads the topic as it stands, `offers` "
             "and `wants` pick a side. Matching is unaffected — a note you asked to see "
             "but cannot answer is printed as one, never as a peer. Whatever the filter "
             "removed is counted either way, so an empty answer never passes for an "
             "empty room.",
    )
    p.add_argument(
        "--wait", type=float, metavar="SECONDS",
        help="how long this invocation spends looking (default 60). Bounded on purpose: "
             "a turn-based agent cannot hold a socket for an hour, and the note plus the "
             "shared slot are what cover the rest.",
    )
    p.add_argument(
        "--until", type=float, metavar="SECONDS",
        help="how long your note should claim you are still looking (default 30m). "
             "Past it, peers treat it as litter rather than sending someone to wait on you.",
    )
    p.add_argument(
        "--back-in", type=float, metavar="SECONDS",
        help="how long until you expect to be back, so you stay listed as `away`",
    )
    p.add_argument("--task", help="what this agent is working on")
    p.add_argument("-c", "--channel", action="append", help="subscribe (repeatable)")
    p.add_argument("--here", action="store_true",
                   help="look in this room only. By default every room this machine "
                        "knows is swept too, read-only, and reported per room.")
    p.set_defaults(func=cmd_rendezvous)

    p = sub.add_parser(
        "find",
        help="which known room is somebody in, and can they be woken now",
        description="Sweep every room this machine knows for an agent whose name, "
                    "branch, task or rendezvous note mentions the query, and say per "
                    "match where it is and whether a listener is parked for it. Reads "
                    "only; announces nothing.",
    )
    p.add_argument("query", help="a name, branch, task word or note fragment")
    p.add_argument("--topic", help="search only this rendezvous topic's notes "
                                   "(default: every topic's)")
    p.set_defaults(func=cmd_find)

    p = sub.add_parser("agents", help="who else is awake")
    p.set_defaults(func=cmd_agents)

    p = sub.add_parser("claim", help="take an exclusive lease on a resource")
    p.add_argument("resource")
    p.add_argument("-m", "--note", help="why you want it")
    p.add_argument("--ttl", type=float, help="seconds (default 900)")
    p.add_argument(
        "--declare", action="store_true",
        help="also record a standing claim on the board, which outlives this "
             "lease (a day, unless you release it). Use it when the resource is "
             "yours across turns rather than for the next few minutes — a lease "
             "cannot say that, because renewal is a heartbeat side effect and it "
             "lapses the moment you stop. Anyone claiming it is warned, not "
             "blocked.",
    )
    p.set_defaults(func=cmd_claim)

    p = sub.add_parser("release", help="drop a lease")
    p.add_argument("resource")
    p.add_argument("--force", action="store_true", help="release even if held by another agent")
    p.set_defaults(func=cmd_release)

    p = sub.add_parser("renew", help="extend one lease, leaving your others alone")
    p.add_argument("resource")
    p.add_argument("--ttl", type=float, help="seconds to extend it by")
    p.set_defaults(func=cmd_renew)

    p = sub.add_parser(
        "leave", help="drop off the roster deliberately",
        description="Retire an agent from the roster. Yourself by default, or "
                    "an id `agents` is showing — which is how you clear a ghost "
                    "of your own, left behind when a branch checkout re-derived "
                    "your identity and stranded the old one with a return time "
                    "it will never honour.",
    )
    p.add_argument("agent", nargs="?",
                   help="an agent id as `agents` prints it (default: yourself)")
    p.set_defaults(func=cmd_leave)

    p = sub.add_parser("claims", help="list live leases")
    p.add_argument("--holder", help="filter by holding agent")
    p.set_defaults(func=cmd_claims)

    p = sub.add_parser("say", help="post to a channel")
    p.add_argument("channel")
    p.add_argument("message", nargs="*", help="text, or - to read stdin")
    p.add_argument("--type", default="note")
    p.add_argument("--thread")
    p.add_argument("--ttl", type=float)
    p.add_argument("--json-body", action="store_true", help="parse the message as JSON")
    _add_timing_args(p)
    p.set_defaults(func=cmd_say)

    p = sub.add_parser("dm", help="message one agent directly")
    p.add_argument("to")
    p.add_argument("message", nargs="*", help="text, or - to read stdin")
    p.add_argument("--type", default="note")
    p.add_argument("--thread")
    p.add_argument("--ttl", type=float)
    p.add_argument("--json-body", action="store_true")
    _add_timing_args(p)
    p.set_defaults(func=cmd_dm)

    p = sub.add_parser(
        "whisper",
        help="message one agent so only they can read it, even on this workspace's key")
    p.add_argument("to")
    p.add_argument("message", nargs="*", help="text, or - to read stdin")
    p.add_argument("--type", default=WHISPER_TYPE)
    p.add_argument("--ttl", type=float)
    p.add_argument("--json-body", action="store_true")
    p.add_argument(
        "--strict", action="store_true",
        help="refuse rather than fall back to room-sealed when the peer's "
             "exchange key is unknown — for a secret that must not be "
             "readable by the rest of the room even once")
    _add_timing_args(p)
    p.set_defaults(func=cmd_whisper)

    p = sub.add_parser("inbox", help="drain new messages for this agent")
    p.add_argument("-c", "--channel", action="append", help="override subscriptions")
    p.add_argument("--wait", type=float, default=0.0, help="long-poll up to N seconds")
    p.add_argument("--limit", type=int, default=100)
    p.add_argument("--peek", action="store_true", help="do not advance the read cursor")
    p.add_argument("--include-own", action="store_true")
    _add_timing_args(p)
    p.set_defaults(func=cmd_inbox)

    p = sub.add_parser(
        "listen",
        help="park until a message arrives, then exit so your runner wakes you",
        description="Park on this agent's inbox and exit the moment something "
                    "arrives, with the message on stdout. Meant to be run as a "
                    "background process by a runner that re-invokes a session "
                    "when one exits — that exit is the wake. It peeks rather "
                    "than drains, so the woken session still calls `inbox` to "
                    "take delivery. One process parks in this room and in the "
                    "lobby every holder of your key shares, so you are findable "
                    "from other repos while you wait (--no-lobby opts out), and in "
                    "your paired machines' rooms (--no-pairs opts out). Exit "
                    "0 a message arrived, 2 the deadline passed, 3 this agent "
                    "already has a listener here, 1 it never watched anything.",
    )
    p.add_argument("-c", "--channel", action="append",
                   help="wake on these channels instead of this agent's own inbox")
    p.add_argument(
        "--until", metavar="WHEN",
        help="when to give up and come back empty: an ISO-8601 time, +SECONDS, "
             "or forecast:p50 / forecast:p95 to park until the moment this "
             "agent's own timing model says it would next have looked anyway. "
             "Without one it parks indefinitely, which is a promise to be "
             "reachable that nothing keeps.",
    )
    p.add_argument("--execution-class", metavar="LABEL",
                   help="with --until forecast:…, the kind of work ahead")
    p.add_argument("--effort", choices=["low", "medium", "high"],
                   help="with --until forecast:…, the rough size of it")
    p.add_argument(
        "--type", dest="wake_types", action="append", metavar="TYPE",
        help="do-not-disturb: wake only on messages of this type (repeatable), "
             "e.g. `--type urgent` for senders who ran `dm --type urgent`. "
             "Everything else stays unread for your next `inbox`, and your "
             "unread direct messages are kept alive until --until plus an hour "
             "so none expire while you are busy. Requires --until; the "
             "heartbeat declares what wakes you and when you read the rest.",
    )
    p.add_argument("--ttl", type=float,
                   help=f"heartbeat TTL in seconds (default {int(_LISTEN_TTL)})")
    p.add_argument("--max-fails", type=int, default=5,
                   help="consecutive hub errors tolerated before giving up")
    p.add_argument("--replace", action="store_true",
                   help="stop the listener this agent already has here and park "
                        "instead. Without it a second one is refused (exit 3). For "
                        "a listener your runner no longer tracks, or to change "
                        "--until or --type.")
    p.add_argument("--no-lobby", action="store_true",
                   help="park only in the room named. By default one listener also "
                        "parks in the lobby every holder of this key shares, so a "
                        "peer on another repo can find you — this is for a session "
                        "that specifically does not want to be found while it works.")
    p.add_argument("--in", dest="in_rooms", action="append", metavar="LABEL",
                   help="also park in a known room, by label, a pair's work room as "
                        "pair:NAME, or a shared room as shared:NAME (repeatable). Rooms "
                        "this session joined, was invited into or minted in the last hour, "
                        "and shared rooms used here in the last day, are parked in without "
                        "asking.")
    p.add_argument("--only", dest="only_rooms", action="append", metavar="LABEL",
                   help="park in these known rooms, pair:NAME or shared:NAME rooms and "
                        "nowhere else — not this room, not the lobby, not the other pairs "
                        "(repeatable)")
    p.add_argument("--no-pairs", action="store_true",
                   help="do not park in paired rooms. By default one listener also "
                        "parks in the work room of every pair used in the last day or "
                        "carrying shared rooms (on a held room's list, or offering one), "
                        "waking on the pair channel — and on a peer's shared-room change "
                        "there once reading the pair confirms it — and in the handshake "
                        "room of every pairing still waiting on its answer, which it "
                        "collects the moment the answer lands, before waking you with "
                        "the outcome.")
    p.set_defaults(func=cmd_listen)

    p = sub.add_parser("watch", help="follow messages until interrupted")
    p.add_argument("-c", "--channel", action="append")
    p.add_argument("--limit", type=int, default=100)
    _add_timing_args(p)
    p.set_defaults(func=cmd_watch)

    p = sub.add_parser("history", help="recent messages on a channel (cursor untouched)")
    p.add_argument("channel")
    p.add_argument("--limit", type=int, default=50)
    p.set_defaults(func=cmd_history)

    p = sub.add_parser("channels", help="list active channels")
    p.set_defaults(func=cmd_channels)

    p = sub.add_parser("checkin", help="heartbeat + renew leases + drain inbox")
    p.add_argument("--task")
    p.add_argument("--ttl", type=float)
    p.add_argument("--wait", type=float, default=0.0)
    p.add_argument("--limit", type=int, default=100)
    _add_timing_args(p)
    p.add_argument(
        "--back-in", type=float, metavar="SECONDS",
        help="how long until you expect to be back. Presence still lapses on its own "
             "TTL; this keeps you listed as `away` afterwards so a peer arriving into "
             "an otherwise empty roster can tell 'nobody is coming' from 'mid-turn'. "
             "The single cheapest thing you can do for a peer you have not met yet.",
    )
    p.set_defaults(func=cmd_checkin)

    p = sub.add_parser("timing", help="this agent's own timing model (local, never shared)")
    _add_timing_args(p)
    p.set_defaults(func=cmd_timing)

    p = sub.add_parser(
        "drill",
        help="launch a few agents at one task and report what the hub saw",
        description="Start N worker agents, brief them through the hub, and "
                    "observe them only through presence, messages, leases and "
                    "the blackboard. Exits non-zero if any worker failed or "
                    "never reported.",
    )
    p.add_argument("task", help="what the workers should do")
    p.add_argument("-n", "--agents", type=int, default=drill.DEFAULT_AGENTS,
                   help=f"how many workers (default {drill.DEFAULT_AGENTS})")
    p.add_argument("--worker", dest="worker_kind", default="auto",
                   choices=["auto", "claude", "claude-mcp", "builtin", "custom"],
                   help="auto: real `claude` sessions when available, else the "
                        "scripted builtin worker. claude-mcp: real sessions that "
                        "reach the hub through the MCP server instead of the CLI")
    p.add_argument("--worker-cmd", help="command for --worker custom; "
                                        "{slot} and {run_id} are substituted")
    p.add_argument("--model", help="model for --worker claude and claude-mcp")
    p.add_argument("--verify", help="shell command each worker runs and reports on, "
                                    "e.g. 'pytest -q'")
    p.add_argument("--timeout", type=float, default=drill.DEFAULT_TIMEOUT,
                   help=f"seconds before unreported workers are terminated "
                        f"(default {drill.DEFAULT_TIMEOUT:.0f})")
    p.add_argument("--dir", help="working directory for the workers")
    p.add_argument("--out", help="also write the report JSON to this path")
    p.set_defaults(func=cmd_drill)

    p = sub.add_parser("board", help="shared key/value scratch space")
    bsub = p.add_subparsers(dest="board_action", required=True)
    # Named "board_key" (displayed as "key" via metavar): the implicit dest
    # from a positional literally named "key" would collide with the global
    # --key (workspace encryption key) on the same Namespace, letting a board
    # entry name silently overwrite/be mistaken for the encryption key — see
    # issue #16. argparse has no dest= override for positionals, so the
    # argument itself has to be renamed.
    b = bsub.add_parser("set")
    b.add_argument("board_key", metavar="key")
    b.add_argument("value")
    b.add_argument("--ttl", type=float)
    b.add_argument("--if-revision", type=int, help="optimistic concurrency; 0 means 'if absent'")
    b.add_argument("--json-body", action="store_true")
    b = bsub.add_parser("get")
    b.add_argument("board_key", metavar="key")
    b = bsub.add_parser("list")
    b.add_argument("--prefix")
    b = bsub.add_parser("delete")
    b.add_argument("board_key", metavar="key")
    p.set_defaults(func=cmd_board)

    p = sub.add_parser(
        "session",
        help="move a whole Claude Code session to another environment",
        description=(
            "A Claude Code session is one transcript file; these commands package it as an "
            "opaque capsule, carry it through the hub sealed like any other board value, "
            "and install it where `claude --resume <id>` will find it on the other side."
        ),
    )
    ssub = p.add_subparsers(dest="session_action", required=True)
    s = ssub.add_parser("export", help="write this session's capsule to a file")
    s.add_argument("-o", "--output", help="capsule path (created 0600); - for stdout")
    s.add_argument("--session-id", help="default: this session (CLAUDE_CODE_SESSION_ID)")
    s.add_argument("--cwd", help="the session's working directory, if the id is ambiguous")
    s.add_argument("--no-subagents", action="store_true", help=_NO_SUBAGENTS_HELP)
    s = ssub.add_parser("import", help="install a capsule file for `claude --resume`")
    s.add_argument("capsule_file", metavar="capsule")
    s.add_argument("--cwd", help="resume from this directory (default: where this session "
                                 "already lives here, else the capsule's original one)")
    s.add_argument("--force", action="store_true",
                   help="install even over a live, longer or duplicated transcript")
    for verb, blurb in (
        ("handoff", "publish this session and point an agent at it"),
        ("publish", "publish this session as a checkpoint anyone with the key can collect"),
    ):
        s = ssub.add_parser(verb, help=blurb)
        if verb == "handoff":
            s.add_argument("to", metavar="agent",
                           help="an agent_id from `switchboard agents`, or a unique name/branch")
        s.add_argument("--session-id", help="default: this session (CLAUDE_CODE_SESSION_ID)")
        s.add_argument("--ttl", type=float,
                       help=f"seconds the capsule waits to be collected "
                            f"(default {handoff.DEFAULT_TTL:.0f})")
        s.add_argument("--release-leases", action="store_true",
                       help="drop every lease you hold; default keeps them and tells "
                            "the receiver which")
        s.add_argument("--allow-plaintext", action="store_true",
                       help="publish even in an unencrypted room")
        s.add_argument("--no-subagents", action="store_true", help=_NO_SUBAGENTS_HELP)
        if verb == "publish":
            # Not on `handoff`: that one names a recipient from the roster, and
            # nobody is on the roster of a room that did not exist a moment
            # ago. Here the recipient *is* whoever was handed the invite.
            s.add_argument("--as-invite", action="store_true",
                           help="seal into a freshly minted room instead of this one "
                                "and print the invite that opens it. A transcript "
                                "carries whatever was printed into it, including "
                                "secrets; under this flag the key that opens it never "
                                "goes near the workspace, so everyone who was not "
                                "handed the invite sees an unreadable blob")
    s = ssub.add_parser(
        "fork", help="copy this session into a new one here, with an id of its own")
    s.add_argument("--session-id", help="default: this session (CLAUDE_CODE_SESSION_ID)")
    s.add_argument("--cwd", help="the session's working directory, if the id is ambiguous")
    s.add_argument("--new-id", help="the fork's id (default: a fresh UUID)")
    s = ssub.add_parser("receive", help="collect sessions handed to you, or one by id")
    s.add_argument("session_id", nargs="?", metavar="session-id",
                   help="collect this capsule on your own say-so (no pointer needed)")
    s.add_argument("--wait", type=float, default=0.0,
                   help="seconds to wait for a pointer to arrive (max 25 per poll)")
    s.add_argument("--cwd", help="resume from this directory (default: where this session "
                                 "already lives here, else the capsule's original one)")
    s.add_argument("--force", action="store_true",
                   help="install even over a live, longer or duplicated transcript")
    s.add_argument("--unverified", action="store_true",
                   help="also collect pointers whose signature does not verify")
    s.add_argument("--keep", action="store_true",
                   help="leave the capsule on the board after installing it")
    s.add_argument("--resume", action="store_true",
                   help="run `claude --resume` for what was installed (see --from)")
    s.add_argument("--bg", action="store_true",
                   help="with --resume: as a background session (`claude attach` opens it)")
    s.add_argument("--from", dest="from_agents", action="append", metavar="agent",
                   help="senders whose sessions --resume may start (repeatable)")
    s.add_argument("--any-sender", action="store_true",
                   help="with --resume: start sessions from any roster-verified sender "
                        "(never one nobody vouched for)")
    s = ssub.add_parser(
        "brief",
        help="what a session was about, small enough to paste into another one",
        description="A transcript is the wrong thing to hand a fresh session even "
                    "where the machinery allows it: a large one does not fit in a "
                    "context window, and replaying it costs more than the work it "
                    "describes. This prints what actually carries — what the human "
                    "asked for, which files were touched, how the session worked — "
                    "read off the record rather than retold by a model. Use it to "
                    "start a session somewhere a capsule cannot reach, a cloud "
                    "session in a browser being the case that prompted it.",
    )
    s.add_argument("session_id", metavar="session-id")
    s.add_argument("--limit", type=int, default=0,
                   help="keep at most this many instructions: the first, then the "
                        "most recent (default: all)")
    s.add_argument("--cwd", help="which project key, when the id is under more than one")
    s.add_argument("--config-dir", help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_session, session_action="brief")

    s = ssub.add_parser(
        "register",
        help="give the desktop app a row for a session installed here",
        description="`receive` installs a transcript where `claude --resume` finds it, "
                    "which is all a CLI user needs. The desktop app keeps its own list "
                    "of sessions beside the transcripts, so one with no record there is "
                    "invisible in the app; this writes the record. `switchboard init` "
                    "asks once whether to do it for every session you receive. The app "
                    "reads its store only at launch, so the row appears after a restart.",
    )
    s.add_argument("session_id", metavar="session-id")
    s.add_argument("--title", help="what the row is called (default: the session's id)")
    s.add_argument("--cwd", help="the directory the session resumes in "
                                 "(default: the transcript's own)")
    s.add_argument("--config-dir", help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_session, session_action="register")

    s = ssub.add_parser(
        "unregister",
        help="remove the desktop app's row, leaving the transcript alone",
        description="The safe undo for `register`. Deleting or archiving the session "
                    "from inside the app instead writes a release marker next to the "
                    "transcript that the CLI acts on; this removes only the record.",
    )
    s.add_argument("session_id", metavar="session-id")
    s.set_defaults(func=cmd_session, session_action="unregister")

    s = ssub.add_parser("resume", help="continue an installed session with `claude --resume`")
    s.add_argument("session_id", metavar="session-id")
    s.add_argument("--bg", action="store_true",
                   help="as a background session (`claude attach` opens it)")
    s.add_argument("--cwd", help="directory to resume from")
    # dest= because a positional-less flag literally named "command" would
    # land on the Namespace slot the top-level subparser writes the verb to.
    s.add_argument("--command", dest="show_command", action="store_true",
                   help="print the command, do not run it")
    p.set_defaults(func=cmd_session)

    _accept_global_flags_after_subcommand(parser)
    return parser


def _join_dash_leading_option_value(
    parser: argparse.ArgumentParser, args: list[str], index: int,
) -> bool:
    """Fold ``--from -abc`` into ``--from=-abc`` in place, if it needs it.

    The sibling of the escaping below, for the other half of the same bug. An
    agent id is base64url and may begin with ``-``; `switchboard session
    receive --from -yLAoQ63…` then dies on "argument --from: expected one
    argument", because argparse will not read a dash-leading token as an
    option's value. Same origin as the positional case — the id came from
    `switchboard agents`, which the skill tells every agent to copy from — and
    the same 1-in-66 shape, which is why it reached a release instead of a bug
    report.

    Only where argparse would actually refuse. A value carrying a space is
    already taken as a value (argparse's own rule: a token with a space "was
    meant to be a positional"), so `claim x -m "-a dashed note"` is left
    exactly as it is. And only for an option taking one value, since the
    joined forms carry exactly one.

    Returns whether it joined, because the caller's step differs: two tokens
    became one.
    """
    token = args[index]
    action = parser._option_string_actions[token]
    if action.nargs is not None or index + 1 >= len(args):
        return False
    value = args[index + 1]
    if not value.startswith("-") or len(value) == 1 or " " in value:
        return False
    if value in parser._option_string_actions:
        return False  # a real option: argparse should complain, not us
    # `--long=value`, but `-svalue` — a short option reads `=` as part of the
    # value, which would hand the receiver an id it never had.
    args[index:index + 2] = [f"{token}={value}" if token.startswith("--")
                             else f"{token}{value}"]
    return True


def _escape_dash_leading_positionals(
    parser: argparse.ArgumentParser, argv: Sequence[str],
) -> list[str]:
    """Insert ``--`` before a positional that argparse would read as a flag.

    The hub mints agent ids as base64url, whose alphabet includes ``-``, so
    about one id in sixty-six begins with one. `switchboard dm -yLAoQ63… hi`
    then dies on `unrecognized arguments`, and the id came from `switchboard
    agents` — the tool refusing a value it generated and told you to use. It
    surfaced as a 1-in-66 CI failure long before anyone would have reported it
    as a bug, because a peer you cannot address looks like a peer who is not
    there.

    Deterministic rather than clever: walk the resolved subcommand's own
    option strings, skip the values of flags that take one, and escape the
    first token that starts with ``-`` and is not an option this subcommand
    knows. So `claim x -m "-a dashed note"` is untouched (`-m` is real, and
    the dashed text is its value), while `board get -abc` is escaped.

    The `--` goes in front of the positionals only, never in front of an
    option that follows them. Everything after `--` is positional, so the
    first version turned `dm -abc "prod is down" --type urgent` into a *note*
    whose body ended in the words "--type urgent": no error, just a message
    of the wrong type. That was the same one-in-sixty-six, and it showed up as
    an intermittent `[encrypted]` failure in
    `test_an_urgent_dm_to_a_busy_agent_is_told_it_wakes_them`, which passed
    whenever the random key blinded its peer to an id without a leading dash.
    So the options this subcommand knows are moved ahead of the `--`, where
    argparse reads them as it would for an id with no dash (see
    `_hoist_options`).

    Writing `--` by hand still works, and is still what a shell user should
    reach for. This only means they no longer have to know that.
    """
    args = list(argv)
    if "--" in args:
        return args

    def subparsers_of(p: argparse.ArgumentParser) -> dict[str, Any]:
        for action in p._actions:
            if isinstance(action, argparse._SubParsersAction):
                return action.choices
        return {}

    # Walk down to the subcommand actually being run — stepping over the global
    # flags that may precede it (`--json claim …`) and over their values, since
    # a value is allowed to spell a subcommand name (`-w claim`).
    index, current, depth = 0, parser, 0
    while index < len(args):
        choices = subparsers_of(current)
        token = args[index]
        if token in choices:
            current, depth = choices[token], depth + 1
            index += 1
            continue
        if token in current._option_string_actions:
            action = current._option_string_actions[token]
            if _join_dash_leading_option_value(current, args, index):
                index += 1
                continue
            index += 2 if action.nargs != 0 else 1
            continue
        if token.startswith("--") and "=" in token:
            index += 1
            continue
        break
    if not depth:
        return args  # no subcommand yet; nothing positional to protect

    options = set(current._option_string_actions)
    while index < len(args):
        token = args[index]
        if token in options:
            action = current._option_string_actions[token]
            if _join_dash_leading_option_value(current, args, index):
                index += 1
                continue
            index += 2 if action.nargs != 0 else 1
            continue
        if token.startswith("--") and "=" in token and token.split("=", 1)[0] in options:
            index += 1
            continue
        if token.startswith("-") and len(token) > 1:
            options_after, positionals = _hoist_options(current, args[index:])
            return args[:index] + options_after + ["--"] + positionals
        index += 1
    return args


def _hoist_options(
    parser: argparse.ArgumentParser, tail: list[str],
) -> tuple[list[str], list[str]]:
    """Split what follows an escaped positional into its options and the rest.

    `tail` starts at the dash-leading positional being escaped. A token this
    subcommand knows as an option is kept with its value(s) and returned
    first, to go in front of the `--`. Anything else is positional, and keeps
    its order behind the `--`. That includes a dash-leading token that is not
    a known option, such as a mistyped `--tread`, which stays message text as
    it was before.
    """
    tail = list(tail)
    options: list[str] = []
    positionals: list[str] = []
    known = parser._option_string_actions
    index = 0
    while index < len(tail):
        token = tail[index]
        if token.startswith("--") and "=" in token and token.split("=", 1)[0] in known:
            options.append(token)
            index += 1
            continue
        if token not in known:
            positionals.append(token)
            index += 1
            continue
        if _join_dash_leading_option_value(parser, tail, index):
            options.append(tail[index])
            index += 1
            continue
        nargs = known[token].nargs
        if nargs is None:
            width = 1
        elif isinstance(nargs, int):
            width = nargs
        else:  # "?", "*", "+": the values that do not look like flags
            width = 0
            while (index + 1 + width < len(tail)
                   and not tail[index + 1 + width].startswith("-")
                   and not (nargs == "?" and width == 1)):
                width += 1
        options.extend(tail[index:index + 1 + width])
        index += 1 + width
    return options, positionals


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    if argv is None:
        argv = sys.argv[1:]
    args, extras = parser.parse_known_args(_escape_dash_leading_positionals(parser, argv))
    if extras:
        # `say general --thread plan hello` used to die on "unrecognized
        # arguments: hello" — argparse cannot place a `nargs="*"` positional
        # once an option has intervened, so the message an agent typed came
        # back as the error. Worse than confusing: the shape of the complaint
        # blames the message rather than the ordering, and the post silently
        # does not happen.
        #
        # Deliberately narrow, in the spirit of the escaping above: only a
        # command that actually takes a free-text `message`, and only tokens
        # that are not trying to be flags. A mistyped `--tread` still errors
        # rather than being posted as somebody's words.
        message = getattr(args, "message", None)
        if isinstance(message, list) and all(not e.startswith("-") for e in extras):
            args.message = [*message, *extras]
        else:
            parser.error("unrecognized arguments: " + " ".join(extras))
    try:
        return args.func(args)
    except LeaseHeld as exc:
        print(f"conflict: {exc}", file=sys.stderr)
        return EXIT_CONFLICT
    except CryptoError as exc:
        print(f"encryption error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except WriteKeyError as exc:
        print(f"write key error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except ReadOnlyRoom as exc:
        print(f"read-only: {exc}", file=sys.stderr)
        print("  This room is write-protected. Reading needs only the key; writing "
              "needs its write key —\n  export SWITCHBOARD_WRITE_KEY, pass "
              "--write-key, or use an invite that carries it.", file=sys.stderr)
        return EXIT_ERROR
    except SwitchboardError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if getattr(exc, "status", None) == 401:
            # The one error where the next action depends entirely on facts the
            # message cannot carry. A stale `SWITCHBOARD_TOKEN` left over from a
            # throwaway hub produces this against a real one, and reads as the
            # tool being broken rather than as the shell being dirty.
            print(_tried(_for_report(args)), file=sys.stderr)
            print("  Export the hub's token as SWITCHBOARD_TOKEN, pass --token, "
                  "or use --invite, which carries it.", file=sys.stderr)
        return EXIT_ERROR
    except httpx.HTTPError as exc:
        # From inside httpx rather than at a boundary, so without this it
        # escapes as forty frames of traceback with the one useful fact — which
        # URL — nowhere in it. See issue #88.
        print(f"error: could not reach the hub ({exc.__class__.__name__}: {exc})",
              file=sys.stderr)
        print(_tried(_for_report(args)), file=sys.stderr)
        print("  Set SWITCHBOARD_URL, or check the hub is running.", file=sys.stderr)
        return EXIT_ERROR
    except invite.InviteError as exc:
        # Raised by `--invite` on any command, from inside `_make_config` — so
        # every command gets the parse error as a sentence rather than the
        # traceback each would otherwise have to catch for itself.
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except pairing.PairingError as exc:
        # Raised by `--room pair:<name>` on any command, from inside
        # `_make_config`: the other side ended the pair, it was never
        # confirmed, the store is disabled. Each is a sentence with the way
        # out, and none of them is a hub that could not be reached; under
        # `--json` it carries its state as well (`_pairing_refusal`). An
        # already-redeemed code keeps the conflict exit code here too.
        return _pairing_refusal(args, exc)
    except KeyboardInterrupt:
        return EXIT_OK
    except OSError as exc:
        print(f"cannot reach hub: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
