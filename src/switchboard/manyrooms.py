"""Reading several rooms in one call: `POST /inbox/rooms`.

A peek, always. It reads what `/inbox?peek=true` would read for each room and
moves no cursor, so it asks for nothing `/inbox` does not: the hub's perimeter
and the room's identifier.

Two properties carry the design, both so a caller can read on from the last
message it was given:

- **No gaps.** What comes back for a room is the oldest run of its unread
  messages across all its channels together, however it was cut short.
- **No starving.** The answer has one byte budget. The room that has been given
  the fewest bytes is served next, and between equals the one whose next message
  is oldest, so every room gets a message before any gets a second, and a room
  left out is first in line once its message is the oldest.

Nothing here logs a request: the body names the caller's rooms.
"""

from __future__ import annotations

import heapq
import json
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, Field, ValidationError, field_validator

from .config import (
    MAX_CHANNELS_PER_CALL,
    MAX_CHANNELS_PER_ROOM,
    MAX_MESSAGES_PER_CALL,
    MAX_ROOMS_RESPONSE_BYTES,
)
from .store import Message, Store

#: SQLite's integer range; a `since` outside it cannot be bound.
_INT64 = 2**63


class Busy(Exception):
    """No turn to read came soon enough."""


class HungUp(Exception):
    """The caller left; there is nobody to read for."""


class RoomsIn(BaseModel):
    """The request. Each room is validated on its own, so one bad one is its own error."""

    rooms: list[Any] = Field(min_length=1)
    wait: float = Field(default=0.0, ge=0.0)
    #: Most messages per room, across its channels together.
    limit: int = Field(default=100, ge=1, le=1000)


class RoomIn(BaseModel):
    workspace: str = "default"
    agent_id: str | None = None
    channels: list[str] | None = Field(default=None, max_length=MAX_CHANNELS_PER_ROOM)
    since: int | None = Field(default=None, ge=-_INT64, lt=_INT64)

    @field_validator("workspace", "agent_id", "channels")
    @classmethod
    def _storable(cls, value: Any) -> Any:
        # A lone surrogate is legal JSON and cannot reach SQLite.
        for text in value if isinstance(value, list) else [value]:
            if isinstance(text, str):
                text.encode("utf-8")
        return value


@dataclass
class Room:
    """One room of a call, as far as it has got."""

    workspace: str = "default"
    agent_id: str | None = None
    channels: list[str] = field(default_factory=list)
    since: int | None = None
    error: dict[str, str] | None = None

    def refuse(self, detail: str, error: str = "bad_room") -> None:
        self.error = {"error": error, "detail": detail}


def parse_room(raw: Any) -> Room:
    try:
        asked = RoomIn.model_validate(raw)
    except ValidationError as exc:
        # Names the fields only: the values are not repeated back.
        names = sorted({str(e["loc"][0]) for e in exc.errors() if e["loc"]})
        room = Room()
        room.refuse(f"invalid {', '.join(names)}" if names else "a room is an object")
        return room
    return Room(
        workspace=asked.workspace, agent_id=asked.agent_id,
        channels=list(asked.channels or []), since=asked.since,
    )


def admit(asked: list[Room]) -> None:
    """Refuse, one by one, rooms named twice or past the call's channel budget."""
    seen: set[str] = set()
    channels = 0
    for room in asked:
        if room.error:
            continue
        if room.workspace in seen:
            room.refuse("this room is already in the call", "duplicate_room")
            continue
        seen.add(room.workspace)
        if channels + len(room.channels) > MAX_CHANNELS_PER_CALL:
            room.refuse(
                f"at most {MAX_CHANNELS_PER_CALL} channels in one call, across its rooms",
                "too_many_channels",
            )
            continue
        channels += len(room.channels)


def waiting(store: Store, rooms: list[Room], *, now: float) -> bool:
    """Whether any of `rooms` has a message, looking no further than the first."""
    return any(
        store.seqs_after(
            workspace=room.workspace, channels=room.channels,
            agent_id=room.agent_id, since=room.since, limit=1, now=now,
        )
        for room in rooms
    )


@dataclass
class Answer:
    body: bytes
    #: Whether there is something to tell the caller now rather than wait for.
    ready: bool


def _encode(value: Any) -> bytes:
    """As the hub's other responses are encoded, so the byte budget is exact."""
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8")


@dataclass
class _Reading:
    seqs: list[int]
    taken: int = 0
    used: int = 0
    messages: list[bytes] = field(default_factory=list)
    last_seq: int | None = None
    oversized: bool = False
    broken: bool = False


def collect(
    store: Store,
    asked: list[Room],
    *,
    limit: int,
    now: float,
    dump: Callable[[Message], dict[str, Any]],
    budget: int = MAX_ROOMS_RESPONSE_BYTES,
    count: int = MAX_MESSAGES_PER_CALL,
) -> Answer:
    """Read every room once and build the response."""
    limit = min(limit, count)
    readings: dict[int, _Reading] = {}
    for index, room in enumerate(asked):
        if room.error:
            continue
        readings[index] = _Reading(store.seqs_after(
            workspace=room.workspace, channels=room.channels,
            agent_id=room.agent_id, since=room.since,
            # One more than asked, to know whether more is waiting.
            limit=limit + 1, now=now,
        ))

    queue = [(0, r.seqs[0], i) for i, r in readings.items() if r.seqs]
    heapq.heapify(queue)
    left = budget
    # A room still queued when the count runs out is left with `more`.
    while queue and count:
        _, seq, index = heapq.heappop(queue)
        reading = readings[index]
        message = store.message(seq)
        if message is not None:
            try:
                encoded = _encode(dump(message))
            except ValueError:
                # Stored but not expressible in a response. Stop before it, so
                # reading on does not step over it.
                reading.broken = True
                continue
            if len(encoded) > left:
                reading.oversized = not reading.messages and len(encoded) > budget
                continue
            left -= len(encoded)
            count -= 1
            reading.used += len(encoded)
            reading.messages.append(encoded)
            reading.last_seq = seq
        reading.taken += 1
        if reading.taken < min(len(reading.seqs), limit):
            heapq.heappush(queue, (reading.used, reading.seqs[reading.taken], index))

    ready = False
    out: list[bytes] = []
    for index, room in enumerate(asked):
        reading = readings.get(index)
        if reading is not None and reading.broken and not reading.messages:
            room_error = {
                "error": "unreadable_message",
                "detail": "the next message cannot be encoded",
            }
        else:
            room_error = room.error
        if reading is None or (reading.broken and not reading.messages):
            # A request's own mistakes wait with the rest; a message that
            # cannot be sent is news.
            ready = ready or reading is not None
            out.append(_encode(room_error))
            continue
        entry: dict[str, Any] = {
            "more": reading.taken < len(reading.seqs),
            "next_since": room.since if reading.last_seq is None else reading.last_seq,
        }
        if reading.oversized:
            entry["oversized"] = True
        if room.agent_id:
            entry["unread_dms"] = store.count_unread(
                workspace=room.workspace, channel=f"@{room.agent_id}",
                agent_id=room.agent_id, now=now,
            )
        ready = ready or bool(reading.messages) or reading.oversized
        out.append(
            _encode(entry)[:-1] + b',"messages":[' + b",".join(reading.messages) + b"]}"
        )
    return Answer(b'{"rooms":[' + b",".join(out) + b"]}", ready or not readings)
