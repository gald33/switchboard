# Design: pairing a hosted bridge

Status: built, with the changes from the adversarial review of the first draft.
Base: `claude/borrowed-key-and-exchange-key-swap` (#327).

A client of the hosted bridge that has no shell (ChatGPT, say) cannot run
`switchboard pair accept`. This design has the bridge do it, as the
**responder** in the existing protocol ([pairing.md](../pairing.md)). There is
no new protocol and nothing new on the wire. The owner runs `pair start` on
their own machine and pastes the code on the bridge's sign-in page.

## Fixed requirements

1. `pair_*` and `share_*` stay withheld from the model. The pair's **work
   room** only: no shared rooms, heal or export.
2. The sign-in page shows the SAS.
3. The bridge sends nothing into the pair's room before the pair is confirmed.
4. `room="pair:x"` never falls back to a default, linked or plaintext room.
5. Pair records are filed per sign-in, never shared across sign-ins.
6. The page warns that pasting someone else's code pairs your agent with them.
   No prefill from a URL.

## Page flow

Pairing is behind an operator flag, `--pairing`, off by default.

The one fact that shapes it: **the responder cannot compute the SAS when it
accepts.** The SAS needs the initiator's nonce, which is disclosed only when the
initiator collects. So the page has to wait for the owner's machine.

1. **The sign-in page** gets a second, optional field, *Pairing code*, filled
   only from the POST body. The GET never reads a code, a key or a name from the
   query string. The keys box becomes optional when a code is given (a
   pair-only sign-in). Beside the field:
   > Paste only a code **you** just made with `switchboard pair start` on your
   > own machine. A code somebody sent you pairs your agent with **them**: they
   > read what it writes there, and what they write reaches it.
2. **Submit.** The bridge checks everything else first (the keys, the code's
   shape, its expiry, that its hub is one the bridge serves), because `accept`
   spends the code. The hub check comes **before any network call**: the URL in
   a code is chosen by whoever made it. It then calls `pairing.accept` with an
   in-memory store.
3. **Waiting page.** "Run `switchboard pair wait <name>` on your machine, then
   press *Check*." Buttons: *Check*, *Cancel*. No JavaScript (the CSP stays
   `default-src 'none'`). *Check* calls `pairing.resolve`.
4. **SAS page**, once confirmed: the string, and "`switchboard pair status` on
   your machine must show this same string against `<name>`. If it shows no
   such pair or another string, do not continue." Buttons: *They match,
   continue* and *They don't match*.
5. *Continue* redirects with the OAuth code. The record waits in memory beside
   the keyring and is written to disk in the same transaction that issues the
   tokens. *Don't match* drops it and says to `pair forget` on the machine.

*They match* protects the **bridge's** side only: the sign-in holds nothing the
person on that page did not continue with. It does nothing for the initiator,
whose side is paired from the moment it collects. So *They don't match*,
*Cancel*, timeout and restart each say to run `pair forget` there. Nothing posts
"ended" into the pair room for a pairing that was never continued.

**Resent forms.** Answering a code twice voids it, so the pending sign-in is
filed under a digest of the code, under one lock, **before** `accept`. A repeat
POST from the same sign-in page gets the same pending sign-in; from another page
it gets nothing. If `accept` raises `unsent`, the record is kept and *Check*
resends. *Continue* is repeatable and returns the same redirect.

The pending sign-in lives in memory. It lasts 30 minutes from `accept`, and the
waiting and SAS pages sign their hidden field with that expiry, not the first
page's 10 minutes. At most 256 are held; at the cap a new one is refused before
its code is spent, and none is evicted.

One code per sign-in. A new pair means signing in again, which already is how
keys are changed.

## Sending nothing before confirmation

`accept` today posts its answer into the handshake room and then writes this
side's record into the **pair room** (`_publish_side`). `resolve` writes it too.
The answer has to go: it is the protocol. The pair room write must not.

One new field, `PairRecord.quiet` (default false, set by `accept(...,
quiet=True)`), and one choke point: `_publish_side` returns without writing
while it is set. That covers `accept`, `resolve`, resend and `_void`. The bridge
clears it on *Continue* and writes the record when the tokens are issued.
Nothing reaches the work room either, because no tool can name a pair before the
tokens exist. Nothing changes on the wire. Until then the initiator's `pair
status` warns that the other side's record is not in the pair room; the SAS page
says that this is expected at that point.

One cost: if the code is raced **while the page waits**, `_void` cannot post
"ended" to the pair room. An initiator that collected the bridge's answer a
moment earlier then sees "the other side's record is not in the pair room"
instead of "ended". The page tells the owner to `pair forget`.

## Using the pair

The front door handles a `pair:` room itself, before the handle table.

- Test `pairing.parse_handle(room)` first, for an explicit `room` and for the
  session's room. Once a value starts `pair:`, every path ends in that pair's
  work room or in an error. There is no fall-through.
- No sign-in: the sign-in request. No pair of that name **in this sign-in**: an
  `unknown_pair` error naming this sign-in's pairs only.
- Ended, voided, unreadable record, wrong key, hub no longer served: an error.
- `pairing.resolve(name, base, store=LinkPairs(link))`, cached 30 s per
  (link, name), with a local check on every call that the record still exists.
  The other side's heals are followed, as `resolve` does already. `resolve`'s
  warnings ride on each result as `pair`, and a *moved* or *ended* note read
  from the room drops the cached resolution.
- `base` carries the sign-in's hub token for the record's hub, if it linked one.
  Never another hub's token. `accept` gets the same `base`, from the keys pasted
  beside the code.
- The work-room agent is built like every hosted agent (memory only), keyed by
  link and room. **No `room_…` handle is minted for a pair**: a handle would pin
  one generation and skip `resolve`.
- `join_room(name="pair:x")` makes `"pair:x"` itself the session's room.
  `linked_keys` lists the pairs by name. With pairing on, a pasted room whose
  name starts `pair:` is filed as `pair -…`, so the prefix means one thing.
  With pairing off, a linked room of that exact name is joined as any other. A
  sign-in linked while it was off keeps the old name and cannot join that room
  by it once pairing is on; signing in again renames it.
- `Bridge._pairs()`, `_pair_room` and the withheld list are unchanged: the
  second lock stays shut.
- `unlink_keys` and `/oauth/revoke` delete first, then mark each pair's side
  record ended (best effort), so the owner's machine hears it. Expiry and reuse
  detection delete without telling: there is no token to open the records with.
- A `swbp1_` passed to `join_room` is refused without being echoed: "treat it
  as disclosed; codes go on the sign-in page".

The bridge answers with `note="hosted bridge run by <operator>"`. The
initiator stores it in its record, but no command there shows it today (see the
decisions below).

## Storage

### What changes, and what does not

A pair record changes on almost every use (generation, when the room was last
read), and a request holds only the access token. So records cannot live inside
the token-sealed payload, which the other token's row would never see.

- Each **new** sign-in gets a random 256-bit **data key** (`dk`), stored as one
  more field **inside the existing sealed payload**. The payload is already
  sealed under each token separately, so this *is* the data key wrapped under
  each token. The `tokens` table does not change.
- The keyring stays where it is. It never changes.
- Records go in a new table:

```sql
CREATE TABLE IF NOT EXISTS pair_records (
    link_id TEXT NOT NULL,
    slot    BLOB NOT NULL,   -- HMAC(dk, kind || name): no name in the clear
    sealed  BLOB NOT NULL,   -- nonce || AES-GCM
    PRIMARY KEY (link_id, slot)
);
CREATE TRIGGER IF NOT EXISTS pair_records_die_with_link
AFTER DELETE ON tokens
WHEN NOT EXISTS (SELECT 1 FROM tokens WHERE link_id = OLD.link_id)
BEGIN DELETE FROM pair_records WHERE link_id = OLD.link_id; END;
```

- Record key: `HKDF(dk, salt=seal_key, info="switchboard/bridge-link/pairs/v1")`.
  AAD: `link_id || slot`, so a row moved to another link or name does not open.
  Random 96-bit nonce per write. Plaintext: `{kind, name, data}` with `data` =
  `PairRecord.to_json()`, or a verdict.
- The connection sets `PRAGMA secure_delete = ON`.

### `LinkPairs`, the `pairing.Store`

One instance per use. `lock()` is the `LinkStore`'s own lock plus `BEGIN
IMMEDIATE`, so it excludes other instances and threads on the shared connection,
and the two processes a deploy can briefly run. The core makes
no hub call inside it. Every write first checks, in the same transaction, that
the link still has a token row: **a request in flight during an unlink cannot
bring a record back.** The `pending` methods return nothing and `save_pending`
refuses (the bridge is never an initiator). SQLite errors surface as `OSError`.

Two requests resolving one pair at once are already handled by the core: the
conditional side-record write, and `_keep`'s merge (generation only goes up).

### Migration and rollback

**No existing row is rewritten.** Pairs can only be added on the sign-in page,
which creates a new link. An existing link has no `dk` and no pairs, keeps
working exactly as before, and never needs one. The upgrade is a `CREATE TABLE`
and a `CREATE TRIGGER`. Nobody is signed out and nobody loses keys.

| Case | What happens |
|---|---|
| Roll back to the previous release | It ignores the new table. It opens payloads by the keys it knows, and `refresh` re-seals the **whole** payload dict, so `dk` survives. `pair:` rooms answer `room_expired` (sessions are memory and restarted); nothing falls back. |
| Unlink, revoke, expiry or reuse **under the old release** | The trigger lives in the database, so records go with the last token row. |
| Roll forward again | Surviving sign-ins find their records. A heal made meanwhile is followed, or the 6-day lapse rule applies, as for any machine that was away. |
| Refresh-grace retry | The spent row still holds the payload, so the retried pair of tokens carries the same `dk`. |
| Refresh token reused | All token rows deleted; the trigger deletes the records. |
| Access rows deleted by a refresh while a request runs | The request already holds `dk`; the link still has rows; its write lands. |
| Copied database, with or without the seal key | `dk` exists only inside token-sealed blobs. Opens nothing. |
| Database restored or rows replayed by someone with write access | An older record can come back. `resolve` takes the higher generation from the pair room, so a heal is not undone while the other side's record is there. |

`dk` is not rotated on refresh: rotating would mean re-encrypting records under
a request in flight and under grace retries. So an old token **plus** an old
database copy **plus** the seal key yields a `dk` that also opens later copies of
that link's records. The same three already open the keyring, which never
changes either.

## Threat model

| Threat | Answer |
|---|---|
| Model or transcript sees a code | The code enters only on the page. No tool takes one, returns one, or returns a room key. A user can still paste one into chat; the refusal says to treat it as disclosed. |
| Someone talks the owner into pasting *their* code | The warning, and the SAS page: the owner's own machine shows no such pair. It does not stop an owner who does not look. |
| Someone sends the owner a **sign-in link** of their own (their app, `state` and PKCE), and the owner pastes their own code into it | **Not prevented.** The redirect goes to the attacker's session in an allowed app, and the SAS matches, truthfully. The pages say to continue only if you started this sign-in from your own app just now. |
| Someone else reads the owner's code first | The protocol's own rules: the bridge is refused (`already_redeemed`), or a second answer voids it. A hub that also holds the code can choose which answer the initiator sees; then the bridge's page never confirms, or the SAS differs. |
| Code carries a hostile hub URL | Refused before any connection: served hubs only. |
| Cross-site POST to the page | The page sets and uses no cookie, so a forged POST carries nothing of the victim's and links nothing to them. Nothing is read from the query. |
| Code's name or note carries markup or instructions | Name is `validate_name`d; both are HTML-escaped on the page. Neither is put in front of the model except the name. |
| Flooding the page to spend memory or hub calls | Cap on pending sign-ins, served hubs only, code parsed before anything else is done. |
| One sign-in reaching another's pair | Records are keyed by link and sealed under that link's `dk`. No lookup is by name alone. |
| Silent fall-back to a room others read | `pair:` is routed before anything else and only ever to the pair or an error. |

## What the operator can still see

This goes into `chatgpt.md` and `pairing.md` when built. A hosted pair is **not**
a pair between two machines you own. One end is the operator's.

The operator (and anyone terminating TLS in front of the bridge, such as
Cloudflare):

- sees the pairing code, the SAS, and every message, board entry and lease the
  agent reads or writes;
- while serving a request, holds the **pair secret**. That opens every work
  room generation, past and future, not only the current one, and the pair room.
  It also opens **every shared room you offer over this pair**, although the
  bridge itself never reads those. Do not `share` over a bridge pair unless the
  operator may read that room;
- can write as the bridge's side, including moving the pair to another room.
  `share new --from` carries the bridge's pair into the new room's list without
  marking it, and `pair forget` does not take back room keys already offered;
- can keep a copy of the secret. `unlink_keys` deletes the bridge's records, not
  a copy. Only `pair forget` on your machine ends your side;
- **is not caught by the SAS.** The SAS checks that your machine and this page
  agree. It cannot check the page itself.

It cannot reach your other pairs, or rooms under keys you did not link. The hub
sees what it sees for any pairing.

At rest the database shows which sign-ins have pair records, how many, their
size and when they change. No name, hub, key or secret.

## Code changes

| File | Change |
|---|---|
| `pairing.py` | `quiet` field and `accept(quiet=)`; the check in `_publish_side`. |
| `bridge_pairs.py` (new) | `LinkPairs`, the in-memory store, the page's pairing steps. |
| `bridge_links.py` | `dk` in the payload, table, trigger, `end_link`, the code field, pair-only keyring. |
| `mcp_server.py` | `pair:` routing in `HostedFront`, `linked_keys`, `unlink_keys`, refusal of codes. Wording of `HOSTED_WITHHELD`. |
| docs | `chatgpt.md`, `pairing.md`, `sharing.md`, `upgrading.md`; the plugin listing and privacy text if Gal turns it on. |

## Test plan

Against an in-process hub and bridge, with the initiator a real `PairStore` in a
temporary directory. Codes are generated in the test and never printed.

- **End to end:** start, paste, wait, collect, SAS equal on both, token, `say`
  both ways, initiator heals and the bridge follows.
- **Silence:** record every hub write; before *Continue* the only one is the
  answer in the handshake room. Also for cancel, mismatch, race and timeout.
- **No fall-back:** `pair:x` with no sign-in, another sign-in, unknown name,
  ended pair, corrupt record, unserved hub, `room` and session forms, with a
  linked default room present: always an error and no write anywhere.
- **Withheld:** tool list and calls unchanged for `pair_*`, `share_*`,
  `shared:`; no result holds a code, `P` or a room key.
- **Isolation:** two sign-ins, same pair name; swapped rows do not open.
- **Storage:** access-only update seen after refresh; grace retry; reuse;
  revoke; unlink racing a save; expiry; database copy holds no name, key or
  secret.
- **Rollback:** a database from the base release opens and refreshes unchanged.
  The **base release's** `LinkStore` (loaded from git in the test, or a frozen
  copy of its SQL) refreshes and revokes a new database: `dk` survives, records
  go.
- **Page:** query parameters ignored, warning present, code for an unserved hub
  makes no connection, spent and expired codes, escaping, caps.
- **Store contract:** `LinkPairs` through the cases in `test_pairing_store.py`.

## For Gal to decide

Built with these defaults; each can change.

1. **Operator flag, off by default** (`--pairing`).
2. **Residual risk: a sign-in link somebody else sends.** An owner who pastes
   their own code into it pairs with that person's app, and the SAS matches. Only
   the warning stands against it. Closing it needs something tying the page to
   the owner's own app, which OAuth here does not give.
3. **Shared rooms over a bridge pair** hand their keys to the operator, and the
   initiator's side shows nothing marking a bridge pair. Warned in the docs;
   marking it in `pair status` would be a small CLI change.
4. **Pair-only sign-in** (no keys linked): allowed.
5. **One pair per sign-in, ending with it.**
6. **The listed ChatGPT plugin.** OpenAI's policy names one-time codes among
   data a plugin must not collect. The code is taken on the sign-in page, not by
   a tool, like keys today, but the listing and privacy text would need it said
   before the flag is turned on for the managed bridge.
