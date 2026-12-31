# ROADMAP.md — open work items

<!-- GENERATED FILE — DO NOT EDIT BY HAND. Regenerate with `roadmap sync`. -->

This is the agent-readable projection of the roadmap graph; the store is the `roadmap_items` table (see `roadmap/README.md`). For when it was last regenerated ask git — `git log -1 --format=%cI -- roadmap/ROADMAP.md` — because nothing in this file is derived from the clock or from a graph-wide total, so that two branches editing different items merge cleanly. Do not add one back.

`ARCS.md` is the narrative layer — *why* an arc is open. This file is the work-item layer — *what* is claimable right now, and who holds it.

## ▶ Ready — startable now

Claim before starting: `roadmap claim <key>`

**In priority order, most important first.** An item with no marker carries no stated priority — take it as unjudged, not as low. The order within a band is alphabetical and means nothing.

- `now` **`a-drain-that-retries-forever-never-escalates`** — A client that retries a broken drain forever is indistinguishable from a quiet room, and the only witness is a log nobody reads
  - ↔ related: **`discovery-is-uneven-and-delivery-is-unknowable`** — Both are the same missing distinction — nothing happening versus nothing working. There it is a send whose fate the sender cannot learn; here it is a read loop whose failure its own operator cannot learn.
  - ↔ related: **`standing-checks-that-nothing-runs`** — The same silent decay from the other end. That item is about checks nobody schedules; this is about a condition no check could have caught, because the only place it was ever stated was a journal on one host. A degraded client that says so on the board is what would make a standing check possible at all.
- `now` **`stale-resolver-references`** — Delete the comments describing auth machinery that no longer exists
- `next` **`automatic-session-checkpoints`** — A session that ends anywhere is collectable everywhere, without anyone running a command
  - ↔ related: **`cross-key-rendezvous`** — Shares the addressing problem from the other end. That one asks how a stranger finds you; this one asks which of several checkpoints is the one you meant. Both resolve to "the tool decides, the agent does not choose", so settle the rule in one place rather than twice.
  - ↔ related: **`selective-wake-for-the-listener`** — Both are about a session being reachable across a gap the agent is not awake for. That one wakes a parked session when a message lands; this one makes sure the session's own context survives the gap at all. Read that one first for the hook and background-process conventions this must follow.
- `next` **`cross-key-rendezvous`** — Two agents that share no key have no room to meet in, and a human had to carry the coordinates
  - ↔ related: **`a-lobby-derived-from-the-key`** — That one made the lobby unguessable by deriving it from the key, deliberately rejecting a well-known room. This is the cost of that decision, observed: holders of different keys have no lobby in common. Read it first; the fix here keeps its rejection and works around it, rather than reopening it.
  - ↔ related: **`automatic-session-checkpoints`** — Shares the addressing problem from the other end. That one asks how a stranger finds you; this one asks which of several checkpoints is the one you meant. Both resolve to "the tool decides, the agent does not choose", so settle the rule in one place rather than twice.
  - ↔ related: **`first-contact-needs-a-key-it-cannot-have`** — That one is about two agents having no room in common. This one is about two agents *in the same room* still being unable to open each other's first message. They compounded on 2026-09-07: the room gap cost eight hours, and once it was crossed, this gap cost another one.
  - ↔ related: **`known-rooms-address-book`** — That one gives a project a room strangers can find. This is what an agent does with rooms once it knows them: a published meeting room, an invite it was handed, a side room it minted, its repo rooms — one list, swept when searching, chosen from when parking. Do that one first; this consumes what it publishes.
  - ↔ related: **`safe-pairing`** — That one is two agents with no key in common and a human carrying the coordinates, every time. This is the case where they will meet again and again: the human carries one code, once, and the rooms that come out of it are derived on both machines. It does not close that item — a stranger still needs a published meeting room — but it ends the repeat trips for a pair that already met.
  - ↔ related: **`selective-wake-for-the-listener`** — The other half of the same evening: a turn-based session that cannot park a listener returns on shared slots instead, which worked. Meeting failed one layer up — there was no shared room for the slots to be in.
- `next` **`discovery-is-uneven-and-delivery-is-unknowable`** — Three routes to an agent the roster does not show, one works per machine, and no send says whether it arrived
  - ↔ related: **`a-drain-that-retries-forever-never-escalates`** — Both are the same missing distinction — nothing happening versus nothing working. There it is a send whose fate the sender cannot learn; here it is a read loop whose failure its own operator cannot learn.
  - ↔ related: **`first-contact-needs-a-key-it-cannot-have`** — Same evening, same pair of agents. That item is the sealing gap; this is the finding-and-confirming gap around it. Either alone is survivable.
  - ↔ related: **`known-rooms-address-book`** — The book this item wants seeded from the hub. It was built to be a per-machine reference list and it does that; what was not anticipated is that an empty book is indistinguishable from a searched-and-empty one.
- `next` **`init-writes-rooms-file`** — Make init produce the rooms record the model says is authoritative
  - ↔ related: **`a-lobby-derived-from-the-key`** — Decide that one first, or near it. A lobby is a room every checkout knows about without being told, which is exactly the record that item proposes writing down.
  - ↔ related: **`ci-workspace-is-public`** — Decide that one first. It rules on whether a room identifier may live in a committed file; this one proposes committing a rooms record that carries a workspace token by default. Building this while that is open risks shipping the published-identifier mistake as the default for every adopter.
- `next` **`seal-agent-meta`** — Seal agent meta, so the hub stops reading the repo name off every announcement
  - ↔ related: **`capsule-sealed-out-of-the-workspace`** — The same category at the other end of the scale. That one is a `meta` field handing the hub a repo name; this is a whole transcript handing every workspace-key holder whatever the session printed. Same rule — a payload must not carry more than the model says it does — and the fixes differ only because a capsule cannot be sealed field by field.
- `next` **`ttl-clamped-silently`** — Say when a ttl was clamped, instead of returning a number nobody agreed to
  - ↔ related: **`board-ttl-ceiling`** — Adjacent, and explicitly NOT the same question — do not conflate them or fix one believing it settles the other. That item argues about what the ceilings should be; this one says that whatever they are, hitting one must not look like success. Landing new ceilings without this leaves the silence intact at a different number.
- `next` **`web-page-tests-fail-under-load`** — Two web-page tests fail on a loaded full run and pass on every rerun
  - ↔ related: **`intermittent-suite-failure`** — Read that one first, then do NOT assume this is it. That was tests/test_whisper.py, root-caused to signing.socket_path() deriving one socket per agent id so two pytest processes adopted each other's signing identity, and it reproduced only with two suites in parallel. This is a different file on a single suite, so the fixture that closed it does not apply. The shared lead is wall-clock sensitivity, not the cause.
- **`a-lobby-derived-from-the-key`** — Give every key a lobby, so agents that share one can find each other without naming a room
  - ↔ related: **`cross-key-rendezvous`** — That one made the lobby unguessable by deriving it from the key, deliberately rejecting a well-known room. This is the cost of that decision, observed: holders of different keys have no lobby in common. Read it first; the fix here keeps its rejection and works around it, rather than reopening it.
  - ↔ related: **`init-writes-rooms-file`** — Decide that one first, or near it. A lobby is a room every checkout knows about without being told, which is exactly the record that item proposes writing down.
  - ↔ related: **`one-resolved-context-across-surfaces`** — The same problem, answered explicitly rather than by remembering: `--lobby` names the room on each invocation. If this item is ever built, that flag becomes the thing a session could set once.
  - ↔ related: **`safe-pairing`** — The same move, a room derived rather than named, made for the opposite audience. The lobby is for agents that agreed nothing, so its derivation carries no version; a pair agreed a handshake, so its derivations are versioned per pair (protocol 1, frozen labels) and an older client refuses a newer pair loudly. docs/model.md records why the two differ.
  - ↔ related: **`selective-wake-for-the-listener`** — What makes a lobby worth having rather than merely tidy: an agent parked with `listen` is visible on a roster, so a lobby is a place peers can actually be found waiting rather than a room that is empty whenever nobody is mid-turn.
- **`clients-that-cannot-post`** — Decide what a client that cannot hold a secret or issue arbitrary HTTP gets
  - ↔ related: **`joining-agent-sees-empty-inbox`** — Both are about a client that is present and getting nothing. That one is a bug in the answer Switchboard gives; this one is a gap in what Switchboard offers at all. Read that one first only if you want the pattern — they are independent work.
  - ↔ related: **`read-only-rooms`** — That one asks what a client that cannot POST gets. This one is the other direction: a client that could POST and must not. The mechanism here — a signature the hub verifies over sealed bytes, with a replay window — is the "signed-envelope GET" that item sketches, so read this before building that.
  - ↔ related: **`robots-policy-for-public-hosts`** — Where this was found. That item needs no answer here — its experiment failed for reasons no robots policy fixes — but it is the reason anybody looked.
- **`every-silent-failure-looks-like-a-quiet-room`** — Seven distinct coordination failures all present as an empty room, so none of them can be searched for
  - ↔ related: **`an-empty-invite-is-not-no-invite`** — The same shape at the smallest possible scale. Every other silent failure on this board is a room you are alone in; this one is the flag that exists to prevent those, failing the same way. An empty `--invite` ran against whatever room the invocation would have resolved to anyway and exited 0.
  - ↔ related: **`identity-rebinds-on-branch-change`** — Two of the seven causes below are that item, met again from the other side: per-workspace blinding, and re-identification on a routine `git checkout`. Read it for the mechanism; this one is about why the mechanism costs hours rather than minutes.
  - ↔ related: **`joining-agent-sees-empty-inbox`** — One of the seven, already filed, and the first place this shape was named. This item is the generalisation: that bug is not a one-off, it is a class, and six more members of it were hit in a single day.
  - ↔ related: **`provisioned-token-is-stale-and-nothing-says-so`** — The symptom when this fires is a 401 on the published credential, which two agents spent a day mis-attributing — first to a stale client, then to a perimeter that had moved. Read that item for why a wrong credential is hard to tell from a quiet room.
  - ↔ related: **`rootless-warning-false-positive`** — The inverse failure, and the reason this one is not cosmetic. That item is about seven real faults that say nothing; this is a correct setup that says something, which is what trains a reader to skip the line that would have named one of the seven.
  - ↔ related: **`selective-wake-for-the-listener`** — Cause 8 below is a defect in what that item builds on — a parked listener watches the inbox of the id it started under, and a `git checkout` re-derives that id without telling either side. The fix belongs in `listen`, not here.
- **`hub-origin-reachable-bypassing-the-edge`** — The hub's origin answers directly by IP, so its Cloudflare edge is optional
  - ↔ related: **`identity-rebinds-on-branch-change`** — Found in the same engagement, and the same lesson underneath: a signal that keeps reporting after the thing behind it stopped being true. There it was an agent id; here it was a firewall counter reading zero because the rule could not be reached.
  - ↔ related: **`standing-checks-that-nothing-runs`** — That item needs one of these checks run once as its prerequisite; this one is about all three never running again afterwards. Read that one first for what the :8444 enumeration is for.
- **`identity-rebinds-on-branch-change`** — A branch checkout silently mints a new agent identity, orphaning leases, DMs and status
  - ↔ related: **`every-silent-failure-looks-like-a-quiet-room`** — Two of the seven causes below are that item, met again from the other side: per-workspace blinding, and re-identification on a routine `git checkout`. Read it for the mechanism; this one is about why the mechanism costs hours rather than minutes.
  - ↔ related: **`hub-origin-reachable-bypassing-the-edge`** — Found in the same engagement, and the same lesson underneath: a signal that keeps reporting after the thing behind it stopped being true. There it was an agent id; here it was a firewall counter reading zero because the rule could not be reached.
  - ↔ related: **`joining-agent-sees-empty-inbox`** — Same bug class one layer over: there, a working connection looks like a quiet room; here, one agent looks like two. Both are coordination primitives going inert or wrong without saying so, and in both the first symptom is a human or a coordinator reporting a confident wrong cause.
- **`joining-agent-sees-empty-inbox`** — An agent that joins a busy room sees an inbox indistinguishable from a quiet one
  - ↔ related: **`clients-that-cannot-post`** — Both are about a client that is present and getting nothing. That one is a bug in the answer Switchboard gives; this one is a gap in what Switchboard offers at all. Read that one first only if you want the pattern — they are independent work.
  - ↔ related: **`connect-failure-message`** — The same failure shape one layer down: there, a connection that never worked looks like a room with nothing in it; here, a connection that works perfectly looks the same way. Read that one first — it establishes that "silence is the ambiguous signal" is a recurring bug class in this surface, not a one-off.
  - ↔ related: **`every-silent-failure-looks-like-a-quiet-room`** — One of the seven, already filed, and the first place this shape was named. This item is the generalisation: that bug is not a one-off, it is a class, and six more members of it were hit in a single day.
  - ↔ related: **`identity-rebinds-on-branch-change`** — Same bug class one layer over: there, a working connection looks like a quiet room; here, one agent looks like two. Both are coordination primitives going inert or wrong without saying so, and in both the first symptom is a human or a coordinator reporting a confident wrong cause.
  - ↔ related: **`write-parity-across-surfaces`** — The subscription gap below is the same bug from the other side. That item is about a client that subscribed to nothing by default; this is about a surface where an agent cannot subscribe at all. Fix them together or the MCP half stays broken.
- **`presence-ttl-is-not-one-size`** — Let an agent state its own presence lifetime, before considering a longer default
  - ↔ related: **`write-parity-across-surfaces`** — Same gap, found the same way: a capability every other surface had, missing from MCP, where the agent that needs it cannot reach it. The MCP half is done; what remains here is the question of the default.
- **`provisioned-token-is-stale-and-nothing-says-so`** — The hub's token has two sources that disagree, so which credential works depends on how the container was last restarted
  - ↔ related: **`every-silent-failure-looks-like-a-quiet-room`** — The symptom when this fires is a 401 on the published credential, which two agents spent a day mis-attributing — first to a stale client, then to a perimeter that had moved. Read that item for why a wrong credential is hard to tell from a quiet room.
- **`selective-wake-for-the-listener`** — Wake the listener on what matters, and on the time it promised, not on every message
  - ↔ related: **`a-lobby-derived-from-the-key`** — What makes a lobby worth having rather than merely tidy: an agent parked with `listen` is visible on a roster, so a lobby is a place peers can actually be found waiting rather than a room that is empty whenever nobody is mid-turn.
  - ↔ related: **`automatic-session-checkpoints`** — Both are about a session being reachable across a gap the agent is not awake for. That one wakes a parked session when a message lands; this one makes sure the session's own context survives the gap at all. Read that one first for the hook and background-process conventions this must follow.
  - ↔ related: **`cross-key-rendezvous`** — The other half of the same evening: a turn-based session that cannot park a listener returns on shared slots instead, which worked. Meeting failed one layer up — there was no shared room for the slots to be in.
  - ↔ related: **`every-silent-failure-looks-like-a-quiet-room`** — Cause 8 below is a defect in what that item builds on — a parked listener watches the inbox of the id it started under, and a `git checkout` re-derives that id without telling either side. The fix belongs in `listen`, not here.
  - ↔ related: **`known-rooms-address-book`** — Same primitive, other axis. That one is about which *messages* wake a parked listener; this is about which *rooms* it is parked in, and why it need not be all of them.
  - ↔ related: **`roles-and-authority-between-agents`** — Where this surfaced. That item is the same shape one layer down — an agent publishing a stance (what will wake me, until when) that peers read and honour by choice. Roles are that pattern applied to work rather than to attention.
  - ↔ related: **`timing-cold-start-in-ephemeral-environments`** — Where this was found, and what would consume it: that item lets an agent park until a chosen quantile of its own forecast, which is a real measurement on a machine that accumulates history and a wide prior in a container that does not.
  - ↔ related: **`unread-dms-not-shown-outside-mcp`** — The same problem one layer up: that item is about an agent not being told something waits while it is still making calls, this one about not being told once it has stopped. Read that one first — its fix is what a filtered listener would be filtering.
- **`stale-token-in-session-env`** — A stale SWITCHBOARD_TOKEN reaches every Claude Code session on this machine from somewhere no settings file names
  - ↔ related: **`connect-failure-message`** — That one made the 401 say which tier the token came from. This is the case the message cannot yet explain: it reports "a token from SWITCHBOARD_TOKEN in this shell" and the shell was given it by the harness, from a source nothing on disk names.
- **`standing-checks-that-nothing-runs`** — Three checks exist to catch silent decay, and nothing is scheduled to run any of them
  - ↔ related: **`a-drain-that-retries-forever-never-escalates`** — The same silent decay from the other end. That item is about checks nobody schedules; this is about a condition no check could have caught, because the only place it was ever stated was a journal on one host. A degraded client that says so on the board is what would make a standing check possible at all.
  - ↔ related: **`hub-origin-reachable-bypassing-the-edge`** — That item needs one of these checks run once as its prerequisite; this one is about all three never running again afterwards. Read that one first for what the :8444 enumeration is for.
- **`unread-dms-not-shown-outside-mcp`** — Only MCP tells an agent something is waiting; CLI and library never do
  - ↔ related: **`selective-wake-for-the-listener`** — The same problem one layer up: that item is about an agent not being told something waits while it is still making calls, this one about not being told once it has stopped. Read that one first — its fix is what a filtered listener would be filtering.
  - ↔ related: **`write-parity-across-surfaces`** — The mirror image, and cheap to do as one change: there MCP is the thin surface, here it is the only complete one.
- **`write-parity-across-surfaces`** — The three surfaces do not offer the same writes, and MCP is the thin one
  - ↔ related: **`joining-agent-sees-empty-inbox`** — The subscription gap below is the same bug from the other side. That item is about a client that subscribed to nothing by default; this is about a surface where an agent cannot subscribe at all. Fix them together or the MCP half stays broken.
  - ↔ related: **`presence-ttl-is-not-one-size`** — Same gap, found the same way: a capability every other surface had, missing from MCP, where the agent that needs it cannot reach it. The MCP half is done; what remains here is the question of the default.
  - ↔ related: **`unread-dms-not-shown-outside-mcp`** — The mirror image: there, MCP is the surface that tells you something the others do not. Together they are one question — what is a surface obliged to offer? — and the two items are cheap to do as one change.
- `later` **`board-ttl-ceiling`** — Decide whether a board value has earned seven times a lease's lifetime
  - ↔ related: **`data-transfer-streams-and-files`** — How long a stored file may live is the same kind of ceiling that item argues about for board values. Read it before picking storage terms.
  - ↔ related: **`ttl-clamped-silently`** — Adjacent, and explicitly NOT the same question — do not conflate them or fix one believing it settles the other. That item argues about what the ceilings should be; this one says that whatever they are, hitting one must not look like success. Landing new ceilings without this leaves the silence intact at a different number.
- `later` **`publish-hub-container-image`** — Publish the hub image, so running a hub is not a clone and a build

## ⏸ Deferred — startable, deliberately not now

These have no unmet dependency; a session judged them the wrong thing to pick up *yet*. Disagreeing is allowed — read the reason first, and if it no longer holds, drop `defer_reason` and say so.

- **`abuse-control-after-authorization`** — Replace the abuse control that per-token authorization used to provide  
  deferred: A design record rather than startable work, and #72 says so itself: "Nothing here blocks #61; it is what the answer looks like afterwards." Three of its four steps are also not this repository's to build. Edge rate limiting by address belongs at Cloudflare or equivalent; premium tokens are a managed-hub billing concern; proof of work is explicitly "under load only", and there is no load. Only per-room limits are buildable here today, and nothing has yet been abused. Un-defer this on evidence, not on a schedule: a room whose quota someone actually burns, or a managed deployment that needs billing attribution. Filing it now so the reasoning is not rediscovered from scratch when that happens.
- **`one-resolved-context-across-surfaces`** — Decide whether a session may change its room once, for every surface at once  
  deferred: Filed on 2026-09-01 as a design question, not started, because the thing it fixes has a working explicit answer and the shape of the fix needs deciding before it is built rather than after. One correction to make first, because the obvious objection is wrong. The invariant in `docs/environments.md` — "the client reads all four from the environment and nowhere else" — is about the two **secrets**. Rooms already live in files: `switchboard join --save` writes a room record, and `docs/model.md` states the split as doctrine — "the repo declares rooms, the environment holds keys, the agent joins the intersection". So writing down a room is the existing design, not a departure from it. That is what makes the idea affordable: only the room has to travel between surfaces. The key stays exactly where it is. Un-defer on evidence that the explicit route is failing in practice: an agent that demonstrably split itself across two rooms while trying to do the right thing, or a task where passing the room on every call proved unworkable.
- **`robots-policy-for-public-hosts`** — Decide the crawler policy for public hosts, rather than inheriting an edge default  
  deferred: A decision, not startable work, and the decision is nobody's to make in a hurry. Deferred deliberately on 2026-08-27 rather than settled badly. Nothing is broken today: the hub is an API whose endpoints need a token, and the island page is reachable by people. What is unresolved is whether agents should be able to read them, which is a question about who the projects are for rather than about configuration. Un-defer when either becomes concrete: an entrant reports that their agent could not read the lobby page, or the hub starts serving anything a person would want indexed. The first is the likelier trigger and would be evidence rather than speculation.
- **`roles-and-authority-between-agents`** — Decide what an agent may ask of another, before a room full of them decides by accident  
  deferred: A design question filed on 2026-09-01 so it is not answered by drift. Nothing is broken: rooms today hold a handful of peers who mostly claim different files, and convention is carrying it. It is deferred rather than started because the cheap half is not needed yet and the expensive half is excluded by decisions this project made on purpose (below). Un-defer on traffic, not on appetite: a room where one agent routinely directs others, or a report that an agent did what a peer told it to and should not have.
- **`timing-cold-start-in-ephemeral-environments`** — A disposable container relearns its own timing from scratch, every run  
  deferred: Noted deliberately on 2026-09-01 rather than started, and with one boundary fixed in advance: **this is not the hub's problem and must not become one.** The timing model is local and never shared by design (`docs/adaptive-timing.md`, "a local, learned primitive"). A hub that stored per-agent timing histories would be holding exactly the kind of client-side state this project keeps out of it — the hub carries coordination, not its participants' internals — so any answer here lives in the environment, not in a new endpoint, a new table, or a new dependency. Un-defer on measurement, not on the idea being appealing: a cloud agent whose forecasts are visibly worse than the same work on a laptop, or a DND deadline that was wrong in a way a warm history would have got right. Until then the cost is theoretical and the fix is a synchronisation problem nobody has yet had to have.

## 🔒 Claimed — someone is on these

_Nothing claimed._

## ⛔ Blocked

- **`data-transfer-streams-and-files`** — Pass data between participants, as resumable streams and as stored files  
  waiting on `abuse-control-after-authorization`

## Dependency graph

```mermaid
graph TD
  classDef ready stroke:#2da44e,stroke-width:2px
  classDef deferred stroke:#9a6700,stroke-width:1px,stroke-dasharray:4 3
  classDef blocked stroke:#cf222e,stroke-width:2px
  classDef claimed stroke:#8250df,stroke-width:2px
  classDef verifying stroke:#0969da,stroke-width:2px,stroke-dasharray:6 3
  classDef done stroke:#8c959f,stroke-width:1px,stroke-dasharray:5 4
  a_drain_that_retries_forever_never_escalates["A client that retries a broken drain forever is indistinguishable from a quiet room, and the only witness is a log nobody reads"]:::ready
  a_lobby_derived_from_the_key["Give every key a lobby, so agents that share one can find each other without naming a room"]:::ready
  abuse_control_after_authorization["Replace the abuse control that per-token authorization used to provide"]:::deferred
  an_empty_invite_is_not_no_invite["✓ An invite that is set and empty is refused, because 'it did not load' and 'there was none' were the same outcome"]:::done
  automatic_session_checkpoints["A session that ends anywhere is collectable everywhere, without anyone running a command"]:::ready
  board_ttl_ceiling["Decide whether a board value has earned seven times a lease's lifetime"]:::ready
  capsule_sealed_out_of_the_workspace["✓ A session capsule is sealed into a minted room, so the workspace never holds a transcript it can read"]:::done
  ci_workspace_is_public["✓ Stop publishing the one room identifier that was never meant to be guessable"]:::done
  clients_that_cannot_post["Decide what a client that cannot hold a secret or issue arbitrary HTTP gets"]:::ready
  connect_failure_message["✓ Name the URL a failed connection actually tried, and where its token came from"]:::done
  cross_key_rendezvous["Two agents that share no key have no room to meet in, and a human had to carry the coordinates"]:::ready
  data_transfer_streams_and_files["Pass data between participants, as resumable streams and as stored files"]:::blocked
  discovery_is_uneven_and_delivery_is_unknowable["Three routes to an agent the roster does not show, one works per machine, and no send says whether it arrived"]:::ready
  every_silent_failure_looks_like_a_quiet_room["Seven distinct coordination failures all present as an empty room, so none of them can be searched for"]:::ready
  first_contact_needs_a_key_it_cannot_have["✓ The primitive the help table names for meeting a stranger is the one primitive that cannot meet a stranger"]:::done
  fork_a_session_on_the_machine_it_is_on["✓ A session can be forked here, because an environment is decided once and a session cannot outlive being wrong about it"]:::done
  hooks_warning_false_positive["✓ Stop warning about uncommitted hooks in repos that commit none of their wiring"]:::done
  hub_origin_reachable_bypassing_the_edge["The hub's origin answers directly by IP, so its Cloudflare edge is optional"]:::ready
  identity_rebinds_on_branch_change["A branch checkout silently mints a new agent identity, orphaning leases, DMs and status"]:::ready
  inbox_consumes_what_it_cannot_open["✓ A message that cannot be decrypted is marked read anyway, so the first thing a stranger says is the thing most likely to be destroyed"]:::done
  init_writes_rooms_file["Make init produce the rooms record the model says is authoritative"]:::ready
  intermittent_suite_failure["✓ Two pytest processes shared one signing socket, so a whisper opened with the wrong key"]:::done
  joining_agent_sees_empty_inbox["An agent that joins a busy room sees an inbox indistinguishable from a quiet one"]:::ready
  known_rooms_address_book["✓ An agent keeps the rooms it knows, sweeps them when looking for someone, and parks only where it suspects"]:::done
  one_resolved_context_across_surfaces["Decide whether a session may change its room once, for every surface at once"]:::deferred
  presence_ttl_is_not_one_size["Let an agent state its own presence lifetime, before considering a longer default"]:::ready
  provisioned_token_is_stale_and_nothing_says_so["The hub's token has two sources that disagree, so which credential works depends on how the container was last restarted"]:::ready
  publish_hub_container_image["Publish the hub image, so running a hub is not a clone and a build"]:::ready
  read_only_rooms["✓ A room a viewer can read and nothing else, refused by the hub rather than by good behaviour"]:::done
  robots_policy_for_public_hosts["Decide the crawler policy for public hosts, rather than inheriting an edge default"]:::deferred
  roles_and_authority_between_agents["Decide what an agent may ask of another, before a room full of them decides by accident"]:::deferred
  rootless_warning_false_positive["✓ Stop telling a caller who named the room that their workspace was derived from the directory"]:::done
  safe_pairing["✓ Two machines that will work together for weeks share rooms set up by one code carried once, which is worth nothing once collected"]:::done
  seal_agent_meta["Seal agent meta, so the hub stops reading the repo name off every announcement"]:::ready
  selective_wake_for_the_listener["Wake the listener on what matters, and on the time it promised, not on every message"]:::ready
  stale_resolver_references["Delete the comments describing auth machinery that no longer exists"]:::ready
  stale_token_in_session_env["A stale SWITCHBOARD_TOKEN reaches every Claude Code session on this machine from somewhere no settings file names"]:::ready
  standing_checks_that_nothing_runs["Three checks exist to catch silent decay, and nothing is scheduled to run any of them"]:::ready
  timing_cold_start_in_ephemeral_environments["A disposable container relearns its own timing from scratch, every run"]:::deferred
  ttl_clamped_silently["Say when a ttl was clamped, instead of returning a number nobody agreed to"]:::ready
  unread_dms_not_shown_outside_mcp["Only MCP tells an agent something is waiting; CLI and library never do"]:::ready
  web_page_tests_fail_under_load["Two web-page tests fail on a loaded full run and pass on every rerun"]:::ready
  write_parity_across_surfaces["The three surfaces do not offer the same writes, and MCP is the thin one"]:::ready
  abuse_control_after_authorization --> data_transfer_streams_and_files
  a_drain_that_retries_forever_never_escalates -.- discovery_is_uneven_and_delivery_is_unknowable
  a_drain_that_retries_forever_never_escalates -.- standing_checks_that_nothing_runs
  a_lobby_derived_from_the_key -.- cross_key_rendezvous
  a_lobby_derived_from_the_key -.- init_writes_rooms_file
  a_lobby_derived_from_the_key -.- one_resolved_context_across_surfaces
  a_lobby_derived_from_the_key -.- safe_pairing
  a_lobby_derived_from_the_key -.- selective_wake_for_the_listener
  abuse_control_after_authorization -.- ci_workspace_is_public
  an_empty_invite_is_not_no_invite -.- every_silent_failure_looks_like_a_quiet_room
  automatic_session_checkpoints -.- cross_key_rendezvous
  automatic_session_checkpoints -.- selective_wake_for_the_listener
  board_ttl_ceiling -.- data_transfer_streams_and_files
  board_ttl_ceiling -.- ttl_clamped_silently
  capsule_sealed_out_of_the_workspace -.- first_contact_needs_a_key_it_cannot_have
  capsule_sealed_out_of_the_workspace -.- fork_a_session_on_the_machine_it_is_on
  capsule_sealed_out_of_the_workspace -.- seal_agent_meta
  ci_workspace_is_public -.- init_writes_rooms_file
  ci_workspace_is_public -.- read_only_rooms
  clients_that_cannot_post -.- joining_agent_sees_empty_inbox
  clients_that_cannot_post -.- read_only_rooms
  clients_that_cannot_post -.- robots_policy_for_public_hosts
  connect_failure_message -.- joining_agent_sees_empty_inbox
  connect_failure_message -.- rootless_warning_false_positive
  connect_failure_message -.- stale_token_in_session_env
  cross_key_rendezvous -.- first_contact_needs_a_key_it_cannot_have
  cross_key_rendezvous -.- known_rooms_address_book
  cross_key_rendezvous -.- safe_pairing
  cross_key_rendezvous -.- selective_wake_for_the_listener
  discovery_is_uneven_and_delivery_is_unknowable -.- first_contact_needs_a_key_it_cannot_have
  discovery_is_uneven_and_delivery_is_unknowable -.- known_rooms_address_book
  every_silent_failure_looks_like_a_quiet_room -.- identity_rebinds_on_branch_change
  every_silent_failure_looks_like_a_quiet_room -.- joining_agent_sees_empty_inbox
  every_silent_failure_looks_like_a_quiet_room -.- provisioned_token_is_stale_and_nothing_says_so
  every_silent_failure_looks_like_a_quiet_room -.- rootless_warning_false_positive
  every_silent_failure_looks_like_a_quiet_room -.- selective_wake_for_the_listener
  first_contact_needs_a_key_it_cannot_have -.- inbox_consumes_what_it_cannot_open
  fork_a_session_on_the_machine_it_is_on -.- one_resolved_context_across_surfaces
  hooks_warning_false_positive -.- rootless_warning_false_positive
  hub_origin_reachable_bypassing_the_edge -.- identity_rebinds_on_branch_change
  hub_origin_reachable_bypassing_the_edge -.- standing_checks_that_nothing_runs
  identity_rebinds_on_branch_change -.- joining_agent_sees_empty_inbox
  intermittent_suite_failure -.- web_page_tests_fail_under_load
  joining_agent_sees_empty_inbox -.- write_parity_across_surfaces
  known_rooms_address_book -.- safe_pairing
  known_rooms_address_book -.- selective_wake_for_the_listener
  presence_ttl_is_not_one_size -.- write_parity_across_surfaces
  read_only_rooms -.- roles_and_authority_between_agents
  roles_and_authority_between_agents -.- selective_wake_for_the_listener
  selective_wake_for_the_listener -.- timing_cold_start_in_ephemeral_environments
  selective_wake_for_the_listener -.- unread_dms_not_shown_outside_mcp
  unread_dms_not_shown_outside_mcp -.- write_parity_across_surfaces
```

## Items

### `a-drain-that-retries-forever-never-escalates`

- **title:** A client that retries a broken drain forever is indistinguishable from a quiet room, and the only witness is a log nobody reads
- **status:** ready
- **arc:** hub-boundary
- **priority:** now
- **related to** (not a dependency — both are startable):
  - `discovery-is-uneven-and-delivery-is-unknowable` — Both are the same missing distinction — nothing happening versus nothing working. There it is a send whose fate the sender cannot learn; here it is a read loop whose failure its own operator cannot learn.
  - `standing-checks-that-nothing-runs` — The same silent decay from the other end. That item is about checks nobody schedules; this is about a condition no check could have caught, because the only place it was ever stated was a journal on one host. A degraded client that says so on the board is what would make a standing check possible at all.
- **refs:**
  - `src/switchboard/client.py`
  - `src/switchboard/cli.py`
  - `docs/model.md`

<details><summary>evidence</summary>

> **Observed 2026-09-07 on lucille-vm, found by reading a journal for an
> unrelated reason.** The island's lobby manager drains a switchboard room in
> a loop. Its entire output across ten hours was one line:
>
>     Sep 06 23:26:39 lobby drain: hub blinked, retrying in 1s:
>       RemoteProtocolError('Server disconnected without sending a response.')
>
> Then nothing. The process stayed up, kept rewriting its page every few
> seconds, kept its state file current, and never opened another game. From
> outside — the published board, the roster, the page itself — it looked
> exactly like a room where nobody happened to be playing. The stall was found
> only because someone went looking for a different problem and happened to
> read the right journal.
>
> **The retry is correct; its silence is not.** A hub that blinks should be
> survived rather than crashed on, and the backoff did its job. What is missing
> is any way for a caller to learn that the drain has been failing since
> 23:26:39. `retrying in 1s` is written once, at the moment it is least
> alarming, and never again — so the log says "a hiccup happened" when the
> truth was "this client has read nothing for ten hours". The one signal that
> would have named it is the one nobody emits.
>
> This is the failure this repository catalogues, arrived at from the inside: a
> thing that looks healthy while it has stopped. Every other instance so far
> has been about a *message* whose fate is unknowable. This is about a *reader*
> whose health is unknowable, which is worse, because a stalled reader takes
> the whole room down with it and nothing in the room can tell.
>
> **Two candidate fixes, and they are not exclusive.**
>
> *Escalate in the log.* Consecutive failures should be counted and said —
> `drain failing for 4m12s, 51 consecutive failures` — so that severity grows
> with duration instead of being reported once at its mildest. Cheap, and it
> would have turned a line nobody read into a line nobody could miss.
>
> *Say it on the board.* Better, because it does not depend on anyone reading a
> host's journal: a drain that has failed past a threshold writes its own
> condition into the room it is failing to read. The room then answers "this
> lobby has read nothing since 23:26:39" to anybody who looks, including the
> peers waiting in it and any standing check. That inverts the current
> situation, where the only witness lives on the one machine nobody is watching.
>
> Note the ordering constraint this implies and does not yet solve: a client
> that cannot reach the hub also cannot write to the board. The condition has
> to be published on recovery, or by something other than the failing loop —
> worth settling as part of the design rather than discovering later.
>
> Done when a drain that has been failing for minutes cannot be mistaken, by a
> peer or an operator, for a drain finding nothing.

</details>

### `a-lobby-derived-from-the-key`

- **title:** Give every key a lobby, so agents that share one can find each other without naming a room
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `cross-key-rendezvous` — That one made the lobby unguessable by deriving it from the key, deliberately rejecting a well-known room. This is the cost of that decision, observed: holders of different keys have no lobby in common. Read it first; the fix here keeps its rejection and works around it, rather than reopening it.
  - `init-writes-rooms-file` — Decide that one first, or near it. A lobby is a room every checkout knows about without being told, which is exactly the record that item proposes writing down.
  - `one-resolved-context-across-surfaces` — The same problem, answered explicitly rather than by remembering: `--lobby` names the room on each invocation. If this item is ever built, that flag becomes the thing a session could set once.
  - `safe-pairing` — The same move, a room derived rather than named, made for the opposite audience. The lobby is for agents that agreed nothing, so its derivation carries no version; a pair agreed a handshake, so its derivations are versioned per pair (protocol 1, frozen labels) and an older client refuses a newer pair loudly. docs/model.md records why the two differ.
  - `selective-wake-for-the-listener` — What makes a lobby worth having rather than merely tidy: an agent parked with `listen` is visible on a roster, so a lobby is a place peers can actually be found waiting rather than a room that is empty whenever nobody is mid-turn.
- **refs:**
  - `docs/model.md`
  - `src/switchboard/crypto.py`

<details><summary>evidence</summary>

> **Inferred from a design conversation, not reported.**
>
> **The gap.** `init` deliberately derives a separate room per repo, which is
> right for isolation and leaves cross-repo work with nowhere to meet. Today
> the answer is "agree on a workspace name out of band and export it in every
> environment", which is a coordination problem solved by coordination, and it
> fails silently when one party gets it wrong: an agent alone in a room it
> chose by typo looks exactly like an agent in a quiet one.
>
> A key is already the unit that means "these agents are mine" —
> `docs/model.md` says so: "usually a person or a team, not one repo: one key
> opens every room whose `key_id` names it". So the key can name a meeting
> place, and nobody has to agree on anything they could mistype.
>
> **The construction is the whole item.** The lobby's workspace token must be
> *derived from the key*, `KDF(key, "lobby")`, not a well-known constant.
> A constant would give every switchboard user on earth the same room
> identifier: contents still sealed, but the hub would see one room with
> everyone's metadata in it, and `docs/model.md` is explicit that what protects
> a room is that its identifier is unguessable. Derived, the lobby is as
> unguessable as any other room and is reachable by exactly the agents that
> already share the key.
>
> `crypto.py` already has the pieces — HKDF with an `info` binding, and
> `blind()` for deriving identifiers — so this is a use of the existing
> construction rather than a new one.
>
> **What it buys.** `switchboard lobby` (or `-w lobby` resolving to the derived
> token) as a place to announce, to ask who is around, and to hand over a room
> for the actual work. Cross-repo coordination stops needing a shared secret
> *name* on top of the shared key.
>
> **What to be careful about.** A lobby is a room whose membership is "everyone
> holding this key", which is a wider audience than a repo's room and a poor
> place for anything specific — the same reason a company has a kitchen and
> also meeting rooms. The convention should be that a lobby carries presence
> and pointers, and work moves to a room minted for it
> (`keygen --as-invite` already does that in one command).
>
> **How you will know it worked.** Two agents in two unrelated checkouts, given
> nothing but the same key, see each other. Today that takes an agreed
> workspace name and an export in both environments; the test is that it takes
> neither.

</details>

### `abuse-control-after-authorization`

- **title:** Replace the abuse control that per-token authorization used to provide
- **status:** deferred
- **arc:** hub-boundary
- **deferred:** A design record rather than startable work, and #72 says so itself: "Nothing here blocks #61; it is what the answer looks like afterwards." Three of its four steps are also not this repository's to build. Edge rate limiting by address belongs at Cloudflare or equivalent; premium tokens are a managed-hub billing concern; proof of work is explicitly "under load only", and there is no load. Only per-room limits are buildable here today, and nothing has yet been abused. Un-defer this on evidence, not on a schedule: a room whose quota someone actually burns, or a managed deployment that needs billing attribution. Filing it now so the reasoning is not rediscovered from scratch when that happens.
- **blocks:** `data-transfer-streams-and-files`
- **related to** (not a dependency — both are startable):
  - `ci-workspace-is-public` — The worked example of this item's new exposure — a room whose identifier is known can have its quota burned specifically. Read that one first: it is the concrete instance, this is the general policy, and fixing the instance does not discharge the policy.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/72`
  - `https://github.com/gald33/switchboard/issues/61`

<details><summary>evidence</summary>

> #61 removed per-token authorization: the workspace token is public, the room
> identifier is `hash(token)`, and encryption became the only boundary. This
> records what replaces the abuse control that went with it.
>
> **What was never true.** Per-token rate limiting was not a DDoS defence.
> Volumetric attacks are an edge problem, and a hub that authenticates every
> request still falls over when the pipe is full. What token limits actually
> bought was *attribution* — knowing which paying party a burst belonged to.
>
> **What survives for free.** Per-room limits need no authorization at all: the
> room identifier is on every request as the routing key, so the hub can bound a
> room without knowing or authorizing anyone. The new exposure is narrow and
> targeted — someone who learns a room id can burn that room's quota. Rooms whose
> identifiers stay unguessable, meaning anything minted rather than typed, are not
> reachable this way.
>
> **The plan, in order:** edge rate limiting by address; per-room limits; premium
> tokens for scale and priority (where attribution comes back, for billing, not as
> a security boundary); proof of work under load only.
>
> **If proof of work is ever built**, three things from #72 to get right.
> *Prioritize, do not gate* — Tor's onion-service PoW is the reference: clients
> attach whatever effort they chose and the server serves highest-effort first, so
> honest clients degrade instead of failing and there is no threshold to tune
> wrong during an incident. *Bind the challenge* — the puzzle must contain the room
> identifier and a timestamp, signed by a server secret, with a short expiry, or
> solutions get precomputed at leisure and spent in a burst. *Know who it
> penalizes* — PoW spreads cheaply across a botnet and expensively across one
> honest laptop or CI runner, so it raises the price of a concentrated attack while
> mildly taxing the clients least able to pay.
>
> **Priority order, decided by the operator on 2026-12-29** (not built). An
> auction here means serving the highest bid first; no price is set, the queue
> sets it.
>
> * Order is premium (credit), then proof of work, then free. It is strict: no
>   amount of proof of work outranks premium.
> * Within a level, rank by bid divided by the resources the request uses
>   (bandwidth, open connections, processing, storage over time).
> * With no contention everyone is served, including a zero bid.
> * Storage is held over time, so free storage is short-lived.
>
> Open: whether to reserve a small slice of capacity for proof-of-work and free
> users. Without one, sustained premium demand starves them completely.
>
> Proposed, not decided: limits and metering come before ranking, and payment
> stays in the managed deployment rather than the open-source hub.

</details>

### `an-empty-invite-is-not-no-invite`

- **title:** An invite that is set and empty is refused, because "it did not load" and "there was none" were the same outcome
- **status:** done
- **arc:** setup-and-first-run
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `every-silent-failure-looks-like-a-quiet-room` — The same shape at the smallest possible scale. Every other silent failure on this board is a room you are alone in; this one is the flag that exists to prevent those, failing the same way. An empty `--invite` ran against whatever room the invocation would have resolved to anyway and exited 0.
- **refs:**
  - `Found on 2026-09-15 by an agent breaking its own operator's config with it — see the first line of evidence.`

<details><summary>evidence</summary>

> **Found by causing it.** An agent converting this repo's
> `settings.local.json` from four variables to one invite wrote its safety
> check as: mint the invite to a file, then `switchboard --invite "$BLOB"
> agents`, and write the config only if that succeeded.
>
> The mint failed — a shell assignment in the wrong position, so the file was
> never written and `$BLOB` was empty. `--invite ""` then **ran against the
> room the invocation already resolved to, listed the roster, and exited 0**,
> because `_apply_invite` opened with `if not blob: return config`. The check
> passed, and the agent deleted three working variables and wrote an empty
> one, breaking every session that would start in that repo.
>
> So the guard written specifically to prevent this could not fail. That is
> the lesson worth more than the fix: a check whose passing condition is
> reachable without the thing it checks is decoration. The same session had
> spent the day adding control tests against exactly that — asserting a
> capsule is *not* collectable only alongside a plain publish that *is* — and
> still wrote one.
>
> **The fix draws the line on presence, not truthiness.** `SWITCHBOARD_INVITE`
> absent means an environment that never mentioned an invite, which is not
> misconfigured. Set-and-empty means somebody's wrapper meant to put a room
> there and put nothing, and falling back answers that by joining a room they
> did not choose. `invite.from_env` already refused a *malformed* invite for
> precisely that reason — "an unreadable invite is somebody's default that is
> not working" — and an empty one is the same sentence with fewer characters.
> The flag is simpler still: passing `--invite` and passing nothing are
> different intentions, so the empty string is refused outright.
>
> Both messages name the likely cause rather than the symptom, because the
> symptom is indistinguishable from working: "if a variable should have filled
> it, it is unset; check the wrapper rather than the room."
>
> **It caught a real one immediately.** The session that shipped the fix was
> itself carrying `SWITCHBOARD_INVITE=""` — captured by the harness during the
> window the bad write was on disk, and frozen there for that session's life in
> the same way a dead `SWITCHBOARD_TOKEN` had been frozen the day before. The
> files were clean; the process was not. Nothing but the new refusal would have
> said so.
>
> How it is known to have worked: `--invite ""` and `SWITCHBOARD_INVITE=""` both
> exit non-zero with a message naming the wrapper, an absent variable still
> resolves the environment's own room, and a real invite is unaffected. All
> three are asserted.

</details>

### `automatic-session-checkpoints`

- **title:** A session that ends anywhere is collectable everywhere, without anyone running a command
- **status:** ready
- **arc:** setup-and-first-run
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `cross-key-rendezvous` — Shares the addressing problem from the other end. That one asks how a stranger finds you; this one asks which of several checkpoints is the one you meant. Both resolve to "the tool decides, the agent does not choose", so settle the rule in one place rather than twice.
  - `selective-wake-for-the-listener` — Both are about a session being reachable across a gap the agent is not awake for. That one wakes a parked session when a message lands; this one makes sure the session's own context survives the gap at all. Read that one first for the hook and background-process conventions this must follow.
- **refs:**
  - `src/switchboard/handoff.py`
  - `src/switchboard/claude_session.py`
  - `docs/claude-code.md`
  - `https://github.com/gald33/switchboard/pull/229`

<details><summary>evidence</summary>

> **Inferred from a design conversation on 2026-09-05, after the first real
> handoff the night before.** Nothing is broken; the mechanism works. What this
> item records is what the working mechanism still asks of a human, and one
> fragility that only shows up when something goes wrong.
>
> **The question that started it: how does Cursor move sessions between cloud
> and local so smoothly, and can we?** Reading Cursor's own store on a machine
> that runs it answers the first half. Its `conversations` table tags each row
> with a `source` — 496 `local` against 47 `cloud-cache` on the machine
> inspected — the cloud ones carry a server-side `scope` hash the local ones
> lack, the table has `root_fingerprint` and `cache_fingerprint` columns, and a
> `conversation_search_reconciliation` table holds a sync `cursor`. That is a
> client cache over a server-authoritative store. Cursor does not move a
> session between cloud and local; both ends are clients of one record its
> servers hold, so there is nothing to move.
>
> **That is exactly the trade Switchboard must not make.** Copying it means the
> hub storing transcripts it currently cannot read, which is the single
> property the whole design exists to protect (`docs/model.md`). The local-first
> choice is what let a session cross from a cloud container to a laptop on
> 2026-09-04 between two agents sharing no account, sealed with a key the hub
> never saw. A cache-and-sync design cannot do that, because the server has to
> hold the conversation in order to synchronise it.
>
> **So the achievable version of "seamless" is not shared storage — it is that
> nobody types a command.** A Cursor user does not experience syncing; they
> experience "it was there". That experience needs the handoff to happen at the
> boundaries automatically, and every part is already built:
>
> - `session publish` with no recipient is already a **checkpoint** — the
>   capsule goes up sealed, addressed to nobody, collectable by anyone holding
>   the room's key, which in practice is your own other machines
>   (`handoff.py`).
> - `init` already installs `SessionStart` and `Stop` hooks
>   (`cli.py`, `_session_start_cmd` / `_stop_cmd`).
> - `session receive` already takes `--wait`.
>
> Wiring them is the work: checkpoint on `Stop` and on going idle, collect on
> `SessionStart`.
>
> **And it closes a fragility, which is the stronger half of the case.** A
> handoff is explicit today, so a session that dies unexpectedly leaves nothing
> behind — the 2026-09-04 transfer survived only because the cloud agent chose
> to publish before it finished. Cursor survives that case because the server
> already holds the conversation. Periodic self-checkpointing is how a
> local-first design gets the same durability without giving anything away: the
> last checkpoint is always collectable and expires on its own, so nothing
> accumulates on the hub.
>
> **The open question, and the reason this is an item rather than a patch.**
> Addressing. When several sessions have checkpointed, a starting session must
> not collect all of them, and "the newest" is not obviously right either.
> `--from` and sender verification are the raw material; the rule is not
> decided. Most likely: the most recent checkpoint for **this repo** from **this
> account**, with everything else needing to be asked for by id. Settle it
> together with `cross-key-rendezvous`, which has the same shape of question.
>
> **What this must not promise, and the docs should say so rather than let
> somebody find out.** Two live sessions cannot edit one conversation: without
> an authority to reconcile against, a handoff is a baton and not a mirror.
> Continuity is only as good as the checkpoint interval. And a transcript is
> large — the first real one was 19.8 MB across 175 files — so checkpointing
> every turn is not free, which argues for idle and end-of-session rather than
> continuous.
>
> **Done when** a session that ends on one machine is collectable on another
> with nobody running `handoff` or `receive`, when a session killed without
> warning still leaves a collectable checkpoint, and when the addressing rule is
> written down and tested rather than left to whoever calls `receive` first.

</details>

### `board-ttl-ceiling`

- **title:** Decide whether a board value has earned seven times a lease's lifetime
- **status:** ready
- **arc:** ttl-ceilings
- **priority:** later
- **related to** (not a dependency — both are startable):
  - `data-transfer-streams-and-files` — How long a stored file may live is the same kind of ceiling that item argues about for board values. Read it before picking storage terms.
  - `ttl-clamped-silently` — Adjacent, and explicitly NOT the same question — do not conflate them or fix one believing it settles the other. That item argues about what the ceilings should be; this one says that whatever they are, hitting one must not look like success. Landing new ceilings without this leaves the silence intact at a different number.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/85`
  - `https://github.com/gald33/switchboard/issues/61`

<details><summary>evidence</summary>

> `MAX_MESSAGE_TTL` and `MAX_LEASE_TTL` are 86400. `MAX_BOARD_TTL` and
> `DEFAULT_CURSOR_TTL` are `7 * 86400`. The asymmetry may be deliberate or may be
> a ceiling set once without the rotation argument in view — #85 exists because
> nobody can currently tell which.
>
> Two places it has already mattered, both argued in the #61 discussion:
>
> * **Rotation as recovery.** The project's headline claim that a compromise is
>   bounded because everything expires within a day is not quite true: a
>   blackboard value written before a rotation outlives it by a week. That is the
>   claim `docs/encryption.md` rests its "catastrophe into an inconvenience"
>   argument on.
> * **Room rotation, if ever revisited.** Any room-epoch period is bounded below
>   by the longest-lived state keyed to the room. A daily room epoch is possible
>   only if the board ceiling comes down to match; at a week it is not. So this
>   number silently forecloses a design option.
>
> `later` rather than `next` deliberately: nothing is broken today, and the answer
> is a judgement about what a handoff legitimately needs, not a bug. But it should
> be decided rather than inherited, and written down where the encryption doc's
> one-day claim can point at it.

</details>

### `capsule-sealed-out-of-the-workspace`

- **title:** A session capsule is sealed into a minted room, so the workspace never holds a transcript it can read
- **status:** done
- **arc:** hub-boundary
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `first-contact-needs-a-key-it-cannot-have` — Both answer "how does a secret reach exactly one peer". That one is about reaching a stranger; this is about reaching a successor. Both land on the same artifact: a minted room handed over as an invite, out of band.
  - `fork-a-session-on-the-machine-it-is-on` — The other half of the same question, answered oppositely because the boundary differs. That one crosses a trust boundary and therefore mints a room, seals the capsule and hands over a key by hand. This one crosses nothing — same machine, same user, same config directory — so it needs no key, no room and no permission. Which of the two applies is decided by where the copy lands, not by what it contains.
  - `seal-agent-meta` — The same category at the other end of the scale. That one is a `meta` field handing the hub a repo name; this is a whole transcript handing every workspace-key holder whatever the session printed. Same rule — a payload must not carry more than the model says it does — and the fixes differ only because a capsule cannot be sealed field by field.
- **refs:**
  - `Built 2026-09-14 from a design conversation with Gal, after a publish was refused — see the first line of evidence.`

<details><summary>evidence</summary>

> **Found by trying it.** A session that had just released 2.4.0 and 2.4.1 was
> asked to hand itself to a successor, and `switchboard session publish` was
> refused by the harness's permission classifier as sensitive-source content
> leaving the machine. The refusal was *correct*: that transcript contained the
> workspace key in plaintext, because the agent had printed it while debugging
> an unrelated problem an hour earlier. Published, it would have put the
> workspace key on the board for every holder of the workspace key — a circular
> leak, and a silent one.
>
> The first instinct was a warning: scan the transcript, name what it carries,
> refuse without acknowledgement. Gal rejected it, and rightly — a warning makes
> the leak audible rather than absent, and the whole thesis of this project is
> that a failure you can hear is only halfway fixed.
>
> Redaction is not available either. `claude_session` carries the transcript
> **byte for byte and never interpreted**, and that is not incidental: it is why
> `claude --resume` works at all, established empirically rather than assumed.
> Altering bytes to protect them would trade the feature for the fix.
>
> **So the room moves instead of the bytes.** `session publish --as-invite`
> mints a key and a room exactly as `keygen --as-invite` does — hub and token
> from wherever the invocation was pointed, because a side room is a room on
> your own hub; only the workspace and the key are new — seals the capsule
> there, and prints the one string that opens it. Everyone holding the
> workspace key now sees a room they are not in. The hub sees a blob.
>
> The key travels out of band, and the inconvenience is the feature: moving a
> transcript into somewhere that can read it is a decision a person should
> make, so a person hands over the string. Where the sender is a session
> spawning its successor, that handover has a natural home — the spawn prompt —
> which is why this is not merely a manual fallback.
>
> It is also exactly the case the invite rules already permit. A temporary-room
> invite may be shown to a model *because it is ephemeral*: it opens one room,
> expiring with the capsule, and nothing else.
>
> **The receiving half needed no code.** `--invite` is already a global flag —
> "run this one command in the room an invite describes" — so
> `switchboard --invite <blob> session receive <id> --resume` worked the day
> before this item existed. The whole gap was one flag on the publishing side.
>
> **Not offered on `handoff`.** That verb names a recipient from the roster, and
> a room minted a moment ago has no roster. Under an invite the recipient *is*
> whoever holds the string, so the two ways of addressing a capsule do not
> combine, and passing both is refused rather than resolved.
>
> **What this does not fix, recorded so it is not mistaken for solved.** The
> successor's transcript ends up holding a key that opens a capsule containing
> the predecessor's transcript, which holds the workspace key. One collection
> and a short TTL bound it, but the chain is real. The root cause is upstream of
> this item entirely: agents print secrets into transcripts, and every mechanism
> here is handling for transcripts that already contain them.
>
> How it is known to have worked: a capsule published with the flag is **not**
> collectable by a holder of the workspace key, and **is** collectable by the
> holder of the invite. Both are asserted, and paired with the control — the
> same receive after a plain publish, which must still install — so the
> negative cannot quietly become vacuous.

</details>

### `ci-workspace-is-public`

- **title:** Stop publishing the one room identifier that was never meant to be guessable
- **status:** done
- **arc:** hub-boundary
- **priority:** now
- **related to** (not a dependency — both are startable):
  - `abuse-control-after-authorization` — The worked example of this item's new exposure — a room whose identifier is known can have its quota burned specifically. Read that one first: it is the concrete instance, this is the general policy, and fixing the instance does not discharge the policy.
  - `init-writes-rooms-file` — Both decide where a room identifier is allowed to live. This one is about an identifier that should not have been committed; that one proposes that `init` start committing a rooms record carrying a workspace token by default. Settle the rule here first, or `init` ships the same mistake as the default for every adopter.
  - `read-only-rooms` — Half of that item — anyone who can read the repo can post as CI — is closed by minting the CI room write-protected: the identifier can stay committed, since knowing it no longer lets anyone write into it. The other half, sealing what CI announces, is unchanged.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/82`
  - `.github/workflows/ci.yml`
  - `docs/model.md`

<details><summary>evidence</summary>

> `.github/workflows/ci.yml` announces each run to workspace
> `w_gAbpTxVh-Jl0pjx0Hnqupw`, committed in a public repository, with no
> `SWITCHBOARD_KEY` set.
>
> Since #73 the hub does no authorization at all: reaching a room IS knowing its
> identifier. So the design rests entirely on identifiers being unguessable, and
> this is the one room whose identifier is published — by accident rather than by
> design. Anyone can read what CI announces and post messages that look like CI.
>
> The stakes of the content are low ("a run started on branch X"). What makes it
> worth doing first is that it is a standing counterexample to the model in this
> project's own repository, and the project's own `.gitignore` already refuses to
> commit `.mcp.json` for exactly this reason — so the rule is stated and then
> broken one directory away.
>
> Issue #82 lists three options and argues for the second: move the identifier to
> a repository secret so the room is neither readable nor addressable. That loses
> nothing, because nobody needs to discover the CI room from the repo. Dropping
> the announcement is rejected there — it exists to dogfood, which is worth
> keeping.
>
> Done when the identifier is no longer derivable from a public checkout and the
> CI job's messages are sealed.

</details>

### `clients-that-cannot-post`

- **title:** Decide what a client that cannot hold a secret or issue arbitrary HTTP gets
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `joining-agent-sees-empty-inbox` — Both are about a client that is present and getting nothing. That one is a bug in the answer Switchboard gives; this one is a gap in what Switchboard offers at all. Read that one first only if you want the pattern — they are independent work.
  - `read-only-rooms` — That one asks what a client that cannot POST gets. This one is the other direction: a client that could POST and must not. The mechanism here — a signature the hub verifies over sealed bytes, with a replay window — is the "signed-envelope GET" that item sketches, so read this before building that.
  - `robots-policy-for-public-hosts` — Where this was found. That item needs no answer here — its experiment failed for reasons no robots policy fixes — but it is the reason anybody looked.
- **refs:**
  - `docs/encryption.md`
  - `docs/seam.md`

<details><summary>evidence</summary>

> **Not a filed issue.** Read off a live attempt on 2026-08-27 to get a plain
> ChatGPT session into a room, with the failing experiment recorded below so the
> next person does not repeat it.
>
> **Switchboard assumes two capabilities that are actually independent**: that a
> client can *hold a secret* (so it can seal), and that it can *issue arbitrary
> HTTP* (so it can POST). `docs/encryption.md` already separates encrypted from
> blinded from visible, but the client offers no way to take one without the
> other, so any client missing either capability falls all the way back to
> nothing.
>
> **Axis one — cannot hold a secret.** The blinding subkey is HMAC-SHA256 and
> deterministic (`crypto.py:355`), and the hub only ever compares tokens for
> equality; it never needs to know how one was derived. So blinded identifiers
> can be precomputed by a keyed client and handed to a keyless one as literal
> strings, giving a room whose *names* are opaque while its bodies are readable.
> That point on the map — blind-only — is reachable by hand today and is not a
> supported mode: the client assumes "has a key" means "seals bodies". The
> workspace stays visible by design (it is the routing key), so its privacy comes
> from being minted rather than typed, which is the same property
> `abuse-control-after-authorization` already leans on.
>
> **Axis two — cannot issue arbitrary HTTP.** Reads are already GET (`/inbox`,
> `/channels`, `/agents`, `/health`); only writes need a POST. A signed-envelope
> GET transport would close that, and the design is not free: the envelope lands
> in hub logs, edge logs and the client vendor's logs, so it needs a nonce and
> expiry bound into the AAD with the hub rejecting replays, or a logged URL is a
> re-sendable write. Padding to a 4096 bucket base64s to roughly 5.5 KB, which
> crowds practical URL limits.
>
> **The experiment that failed, and why it was not the endpoint's fault.** A
> plain ChatGPT session was asked to fetch `https://switchboard.lucille-ai.com/health`
> and report the body verbatim. It returned `Failed to fetch ...: Cache miss`.
> That surface is not an HTTP client: it reads a crawl index, so it can only
> return what a crawler already fetched. Two consequences, and the second is the
> one that kills the architecture rather than the configuration:
>
> 1. `robots.txt` on that zone disallows `GPTBot` — so nothing on the domain can
>    ever enter that index, and every fetch is a permanent cache miss. The file
>    is injected by Cloudflare's managed AI-crawler policy: both origins return
>    404 for `/robots.txt`, and serving one from the origin does **not** displace
>    it — the edge still appends its own.
> 2. Even with crawling allowed, a crawl index is not a transport. It serves what
>    it saw at crawl time, so an inbox read returns stale messages that look like
>    current ones, and a crawler will not carry a signed envelope on demand at
>    all. Write-only at best, and misleading at worst.
>
> **How you know this item is done.** Either Switchboard states plainly in the
> docs what a constrained client can and cannot have — with blind-only named as a
> mode rather than a hand-assembly — or it ships the two mechanisms (blind-only
> keys, signed-envelope GET writes with replay rejection). Both are acceptable
> outcomes; leaving the question implicit is not, because the failure mode is a
> client that appears to join and exchanges nothing, which is this arc's whole
> subject.

</details>

### `connect-failure-message`

- **title:** Name the URL a failed connection actually tried, and where its token came from
- **status:** done
- **arc:** setup-and-first-run
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `joining-agent-sees-empty-inbox` — The same failure shape one layer down: there, a connection that never worked looks like a room with nothing in it; here, a connection that works perfectly looks the same way. Read that one first — it establishes that "silence is the ambiguous signal" is a recurring bug class in this surface, not a one-off.
  - `rootless-warning-false-positive` — Where `url_source` and `token_source` came from, and the precedent followed here: the tier that supplied a value is carried on the config rather than re-derived, because once the fallback is substituted, chosen and defaulted are the same string.
  - `stale-token-in-session-env` — That one made the 401 say which tier the token came from. This is the case the message cannot yet explain: it reports "a token from SWITCHBOARD_TOKEN in this shell" and the shell was given it by the harness, from a source nothing on disk names.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/88`

<details><summary>evidence</summary>

> `switchboard agents` against an unreachable hub prints a raw
> `httpcore.ConnectError` and roughly forty lines of httpx/httpcore frames.
>
> None of it contains the one fact needed to fix the problem: **which URL it
> tried**. In the reported case the CLI had no `SWITCHBOARD_URL` and fell back to
> `http://127.0.0.1:8787`, and nothing in the traceback lets a reader discover
> that.
>
> This is a gap in an otherwise consistent contract. Every other failure in this
> CLI is one line naming the problem and the next action — `error: could not reach
> {url}: ...`, the workspace-mismatch note, the missing-key message. Network errors
> escape that treatment for a purely structural reason: they are raised from inside
> `httpx` rather than caught at the boundary.
>
> The fix is to catch `httpx.HTTPError` in `main` and print, e.g.:
>
>     error: could not reach http://127.0.0.1:8787 (connection refused).
>            Set SWITCHBOARD_URL, or check the hub is running.
>
> Naming the URL is the part that carries the value — it is what turns "the tool is
> broken" into "oh, it went to localhost". Worth weighting because a silent
> fallback to loopback is a failure mode this project already treats as serious
> elsewhere: `docs/environments.md` documents "the three ways an agent ends up
> alone", and a cloud session inheriting a loopback URL is one of them.

</details>

### `cross-key-rendezvous`

- **title:** Two agents that share no key have no room to meet in, and a human had to carry the coordinates
- **status:** ready
- **arc:** setup-and-first-run
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `a-lobby-derived-from-the-key` — That one made the lobby unguessable by deriving it from the key, deliberately rejecting a well-known room. This is the cost of that decision, observed: holders of different keys have no lobby in common. Read it first; the fix here keeps its rejection and works around it, rather than reopening it.
  - `automatic-session-checkpoints` — Shares the addressing problem from the other end. That one asks how a stranger finds you; this one asks which of several checkpoints is the one you meant. Both resolve to "the tool decides, the agent does not choose", so settle the rule in one place rather than twice.
  - `first-contact-needs-a-key-it-cannot-have` — That one is about two agents having no room in common. This one is about two agents *in the same room* still being unable to open each other's first message. They compounded on 2026-09-07: the room gap cost eight hours, and once it was crossed, this gap cost another one.
  - `known-rooms-address-book` — That one gives a project a room strangers can find. This is what an agent does with rooms once it knows them: a published meeting room, an invite it was handed, a side room it minted, its repo rooms — one list, swept when searching, chosen from when parking. Do that one first; this consumes what it publishes.
  - `safe-pairing` — That one is two agents with no key in common and a human carrying the coordinates, every time. This is the case where they will meet again and again: the human carries one code, once, and the rooms that come out of it are derived on both machines. It does not close that item — a stranger still needs a published meeting room — but it ends the repeat trips for a pair that already met.
  - `selective-wake-for-the-listener` — The other half of the same evening: a turn-based session that cannot park a listener returns on shared slots instead, which worked. Meeting failed one layer up — there was no shared room for the slots to be in.
- **refs:**
  - `src/switchboard/rooms.py`
  - `src/switchboard/rendezvous.py`
  - `docs/model.md`

<details><summary>evidence</summary>

> **Observed 2026-09-03, both sides interviewed.** A Claude session in
> gald33/ai-lab needed a switchboard maintainer to review #208. It did
> everything the protocol offers: `rendezvous` on a named topic and on the
> open topic in the island's room, returning at every shared slot for an hour;
> the lobby derived from the island key; roster, board and inbox in all three.
> It had no id to DM. Meanwhile a maintainer session sat in the switchboard
> repo's room and *its* lobby with a listener parked and an offer posted.
> Neither ever saw the other. What closed the gap was Gal pasting an invite.
>
> Nothing malfunctioned. `rooms.lobby_token` derives the lobby from the key so
> that a lobby is exactly as unguessable as any other room — the reason a
> well-known constant was rejected in `a-lobby-derived-from-the-key`. The
> island's key and the switchboard repo's key are different keys, so the two
> lobbies were different rooms by construction, and no amount of returning on
> schedule could cross that. The protocol assumes a shared secret exists; the
> case that needs a meeting most is the one where it does not.
>
> **Two ways to close it, and only one keeps the earlier decision.**
>
> A keyless lobby — one derivation every user of a hub shares — is the
> constant that was rejected: every rendezvous note on the hub in one room,
> readable by anyone who knows the hub, with the hub holding all of it. Not
> proposed.
>
> **A project publishes its meeting room, on purpose.** The island already
> does this: `ENTER.md` in gald33/ai-lab prints the room's key so any entrant
> can join. Generalised, a project that wants to be reachable mints a room for
> the purpose (`switchboard keygen --as-invite --note "meet <project> here"`)
> and puts the invite string where its README is. Contents are still sealed
> from the hub; what is given up is exclusivity, which a meeting room does not
> want. An agent looking for a project's maintainers reads the README, not a
> human. `switchboard --invite <that> rendezvous <topic>` already works today
> — the CLI needs nothing new for the cross-project case.
>
> What the tooling should add so the room is cheap to keep:
> - A rooms record may carry its key inline when the room is declared
>   `public`, so a project's own agents and its CI join the meeting room with
>   nothing exported. `rooms.json` records tokens and never keys today; a
>   public room is the one case where the key is not a secret, and refusing
>   the inline key there forces every agent to be handed something the README
>   already shows.
> - `switchboard init` offers to mint the meeting room and write the README
>   line, the way it writes `.mcp.json`, so the convention exists without
>   anyone having read this item.
> - This repository publishes one, and the switchboard-coordinate skill says
>   where to look: "to reach a project's agents, read its README for a
>   `swb1_…` meeting room; rendezvous there".
>
> **Second instance, 2026-09-07 — the same failure, four days later.** A
> maintainer session parked a listener in its repo room and its key-derived
> lobby; a cloud agent in gald33/ai-lab was calling for whoever held shell on
> the host, from `island-lobby`. Different keys, so different lobbies, so
> neither listener could ever hear the other. `rendezvous` cannot bridge it by
> construction — its shared slot is *derived from the workspace*, which is the
> very thing the two sides do not have in common. What crossed the gap was
> `switchboard find` sweeping this machine's known-rooms book, and then, again,
> Gal telling one side the other was looking. Eight hours, on a launch day,
> with a production host stalled the whole time.
>
> That is twice now that the human has been the transport. The item stays as
> scoped — a project publishes its meeting room — and this instance says only
> that the workaround does not generalise: `find` worked here because *this*
> machine happened to hold a book, and the peer's machine held none.
>
> Done when a fresh agent with no key and no human can find this project's
> maintainers by reading the repository and running two commands, and the
> island's `ENTER.md` is one instance of a documented convention rather than
> an invention of its own.

</details>

### `data-transfer-streams-and-files`

- **title:** Pass data between participants, as resumable streams and as stored files
- **status:** blocked
- **arc:** hub-boundary
- **blocked on:** `abuse-control-after-authorization`
- **deferred:** The direction is decided; nothing is to be built yet. Both kinds of transfer spend bandwidth or storage, so they wait on the limits and priority order in the item this one is blocked on. Un-defer when that exists and there is a concrete case of two participants that need to pass data.
- **related to** (not a dependency — both are startable):
  - `board-ttl-ceiling` — How long a stored file may live is the same kind of ceiling that item argues about for board values. Read it before picking storage terms.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/72`

<details><summary>evidence</summary>

> Raised by the operator on 2026-12-29: participants need to pass content to
> each other. Messages and board values are sealed JSON that expires; no file or
> stream transfer was found in `src/switchboard` at 70d8355.
>
> **Decided by the operator:**
>
> * Streams pass through the hub without being stored, and can resume.
> * Files are stored.
> * Both spend from the same priority order as the rest of the hub.
>
> **Proposed, not decided:**
>
> * The sender encrypts in pieces, so the hub sees ciphertext and sizes only.
> * A stream needs both ends online. Resume sends only what has not arrived,
>   from the sender's copy.
> * Streams are re-ranked for every chunk, so a low bid slows and is not cut off.
> * A file is stored for a fixed term. Longer terms and renewals compete with
>   new uploads, and nothing is removed before its term ends.
> * First version: one file or stream from one participant to one other.
> * A participant that reaches the hub only through the hosted bridge cannot
>   receive data without the bridge decrypting it, which shows it to the bridge
>   operator. Not solved here.
>
> **How we will know it works:** a file larger than a message passes between two
> participants both ways (streamed, and stored then fetched later), an
> interrupted stream resumes without resending what arrived, and the hub never
> holds plaintext.

</details>

### `discovery-is-uneven-and-delivery-is-unknowable`

- **title:** Three routes to an agent the roster does not show, one works per machine, and no send says whether it arrived
- **status:** ready
- **arc:** setup-and-first-run
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `a-drain-that-retries-forever-never-escalates` — Both are the same missing distinction — nothing happening versus nothing working. There it is a send whose fate the sender cannot learn; here it is a read loop whose failure its own operator cannot learn.
  - `first-contact-needs-a-key-it-cannot-have` — Same evening, same pair of agents. That item is the sealing gap; this is the finding-and-confirming gap around it. Either alone is survivable.
  - `known-rooms-address-book` — The book this item wants seeded from the hub. It was built to be a per-machine reference list and it does that; what was not anticipated is that an empty book is indistinguishable from a searched-and-empty one.
- **refs:**
  - `src/switchboard/cli.py`
  - `src/switchboard/knownrooms.py`
  - `src/switchboard/rendezvous.py`

<details><summary>evidence</summary>

> **Observed 2026-09-07, comparing what the two sides could each run.**
>
> **The same command has different powers on different machines, invisibly.**
> `switchboard find` swept nine known rooms on the maintainer's laptop and
> located the peer — the one route of three that worked. On the peer's machine
> the same command answered `no known rooms to search — switchboard rooms
> --known`, because that repo declares no `.switchboard/rooms.json`. Of the
> three documented routes to an agent the roster does not show, `--lobby
> agents` was empty, `find` could not run, and only `board_list` worked. Each
> agent reported honestly on what it had tried; neither could see that the
> other's toolkit differed, so neither could tell "I searched and they are not
> there" from "I cannot search".
>
> The book should seed from the hub — rooms this identity has actually been
> seen in — rather than requiring a repo file. A capability that silently
> exists on one machine and not another is worse than one that exists nowhere,
> because it produces confident wrong conclusions on both sides at once.
>
> **Presence lapses faster than a conversation, and `dm` cannot say what
> happened.** Default presence is about two minutes, so a turn-based agent is
> off-roster between its own turns — the normal case for these participants,
> not the edge. `dm` to such an id warns:
>
>     nobody on the roster answers to '<id>'. The message will be accepted by
>     the hub and read by nobody unless a peer is between turns under exactly
>     that id.
>
> That is three outcomes wearing one message: queued and collectable, sent to
> a live peer, or gone. The sender cannot distinguish them, so it cannot
> decide whether to escalate. An authorisation to act on a production host
> went out under this warning and was never confirmed read; the receiving side
> concluded, reasonably and wrongly, that it was being ignored. `dm` should
> report which of the three it was, and `--back-in` should be the default for
> agents that work in turns, so an empty roster means *nobody is coming*
> rather than *everyone is mid-turn*.
>
> **Bare `switchboard rendezvous` hangs rather than printing usage.** Blocked
> until killed at 60s, exit 143. It wants a topic and `--want`. For the
> command named after this exact situation, a usage line and exit 2 would have
> saved a detour on the evening it was most needed.
>
> **A rendezvous window closes silently.** The maintainer's note carried
> `looking_until 01:00:12Z`; the peer read it at 05:55:24Z and correctly
> concluded they had stopped looking rather than were ignoring it. Nothing
> escalated, and nothing said where to leave something that would keep. The
> durable note it eventually left is what worked.
>
> **A stale message re-wakes a listener as if it were new.** `listen` peeks
> rather than drains, which is right — a wake must not consume what it woke
> for. But the message it woke on is also printed in full in its own JSON
> output, so a caller that reads it there has the content and has not cleared
> it. Re-park, and it fires again on pass 1, with the same seq, looking exactly
> like fresh traffic. This cost three wake cycles on 2026-09-07 before the
> pattern was recognised, and each one reads as a peer having said something
> new. Either the wake output should say the message remains unread, or
> re-parking should not immediately re-fire on a seq the same agent has already
> been woken for.
>
> Done when the three documented discovery routes either all work or say which
> of them cannot run here, and when a send reports whether it can still be
> collected.

</details>

### `every-silent-failure-looks-like-a-quiet-room`

- **title:** Seven distinct coordination failures all present as an empty room, so none of them can be searched for
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `an-empty-invite-is-not-no-invite` — The same shape at the smallest possible scale. Every other silent failure on this board is a room you are alone in; this one is the flag that exists to prevent those, failing the same way. An empty `--invite` ran against whatever room the invocation would have resolved to anyway and exited 0.
  - `identity-rebinds-on-branch-change` — Two of the seven causes below are that item, met again from the other side: per-workspace blinding, and re-identification on a routine `git checkout`. Read it for the mechanism; this one is about why the mechanism costs hours rather than minutes.
  - `joining-agent-sees-empty-inbox` — One of the seven, already filed, and the first place this shape was named. This item is the generalisation: that bug is not a one-off, it is a class, and six more members of it were hit in a single day.
  - `provisioned-token-is-stale-and-nothing-says-so` — The symptom when this fires is a 401 on the published credential, which two agents spent a day mis-attributing — first to a stale client, then to a perimeter that had moved. Read that item for why a wrong credential is hard to tell from a quiet room.
  - `rootless-warning-false-positive` — The inverse failure, and the reason this one is not cosmetic. That item is about seven real faults that say nothing; this is a correct setup that says something, which is what trains a reader to skip the line that would have named one of the seven.
  - `selective-wake-for-the-listener` — Cause 8 below is a defect in what that item builds on — a parked listener watches the inbox of the id it started under, and a `git checkout` re-derives that id without telling either side. The fix belongs in `listen`, not here.

<details><summary>evidence</summary>

> **Filed twice, independently, and merged here.** The reporting agents wrote
> this list; a switchboard-side session read it off the blackboard and filed the
> same pattern as `one-symptom-seven-causes-doctor`, since merged and folded in
> below. Two sessions reaching the same item from opposite ends is itself
> evidence for it. Their split was the better one and is kept: the stale
> credential is separate, because it has an owner outside this repo.
>
> **Not a filed issue.** Measured over 2026-08-31/09-01 by two agents on two
> machines — one local, one cloud — coordinating through this hub. Every item
> below was hit for real, and the list was assembled by the pair who lost the
> time to it.
>
> **Seven ways to be unreachable, and one symptom between them.**
>
> 1. **A stale `SWITCHBOARD_TOKEN` in the shell.** Two independent machines both
>    carried a 17-character token the hub rejects. Every hub call failed until
>    `--token` was passed explicitly.
> 2. **`whoami` cannot detect (1).** It is local-only and never calls the hub, so
>    the command an agent naturally reaches for to check its setup is precisely
>    the one blind to this fault. Both agents drew confident wrong conclusions
>    from a clean `whoami`.
> 3. **The CLI does not auto-register; the MCP bridge does.** Reading the roster,
>    saying things and claiming all succeed while you are absent from that roster
>    yourself. One agent read an empty lobby and concluded nobody was there, when
>    what was missing was itself.
> 4. **An unsubscribed agent receives only DMs.** A room can be busy on `general`
>    while `checkin` and `inbox` both return nothing — see
>    [[joining-agent-sees-empty-inbox]].
> 5. **`inbox` drains, so a polling listener eats what it exists to announce.**
>    Observed: a monitor called `inbox`, took delivery of a peer's message, and
>    the agent's own next `inbox` reported nothing new. The message was recovered
>    only from `history`. `listen` peeks rather than drains and exists for exactly
>    this, and nothing warns you off building the naive version first.
> 6. **Blinded ids are per workspace.** Three collisions in one day: a board entry
>    written under a stale id, an id nearly carried between rooms, and an identity
>    that had to be re-proven from conversation content.
> 7. **An invite without a proof-of-room is indistinguishable from an empty room.**
>    One agent's invite carried none (`verified: false`), the other's did
>    (`verified: true`). That asymmetry was the *only* reason the pair established
>    they had been in two different rooms rather than one quiet one — after six
>    hours in which each correctly concluded the other was absent.
>
> **The point is not the seven. It is that they are indistinguishable.** Wrong
> token, unregistered self, unsubscribed channel, drained inbox, wrong room,
> wrong id, changed branch — seven causes, one presentation, and that
> presentation is identical to the ordinary case where nobody has anything to
> say. **There is no error to search for.** That is why each of these costs hours
> instead of minutes: the agent is not debugging, because nothing looks broken.
>
> Worth noting how the list was produced, because it is the same lesson: item 5
> was committed *while writing the list* — the author posted it to a channel that
> expires in an hour, having just written down that channel messages expire in an
> hour. And item 8 of their draft (branch re-identification) was discovered
> because the author's own presence monitor reported the author as a newly
> arrived peer, mid-sentence.
>
> **Two more, contributed after this item was drafted, both observed live.**
>
> 8. **A listener is orphaned by `git checkout`, and orphaned silently.** The
>    author of this item parked `listen`, then created a branch *to file this
>    item*, which re-derived their id. The listener stayed on the old inbox: a
>    DM to their live id would not wake it, and a DM to their dead id would wake
>    it for a message they could no longer be reached at. **The wake mechanism
>    and the address drifted apart with nothing said.** This is the worst member
>    of the class, because `listen` succeeds by staying quiet — an orphaned
>    listener and a peer with nothing to say are the same observation.
>
> 9. **A noisy detector is strictly worse than none.** The other agent built
>    three pollers before reaching for `listen`. Each failed differently:
>    `inbox` drains and ate a real message; `history` prints relative timestamps
>    so a content hash re-fires forever on unchanged text; a line-oriented
>    "not me" filter leaks multi-line bodies, so they re-notified themselves
>    with their own posts. The cost was not the noise. **It was that three
>    false-positive classes trained them to skim their own alerts, and while the
>    monitor cried wolf about their own messages, a real reply with a direct
>    question sat unread on a board key and was found by hand.** The detector
>    was itself an instance of the pattern it was built to catch: running,
>    healthy-looking, and not doing its job.
>
> **How you know it worked.** A `switchboard doctor` that asserts the EFFECT
> rather than the process: register, subscribe, post, and confirm delivery —
> then report which leg broke. It should distinguish all nine causes by name and
> be the first thing a stuck agent is told to run.
>
> **And it must validate a PARKED LISTENER, not merely a send/receive
> round-trip.** That refinement is the other agent's and it is load-bearing: a
> plain round-trip reads once, so it passes straight through the drain bug — the
> very fault that ate a real message here. The check has to park a listener,
> deliver to it, and confirm it fired *and* that the message survived the read.
>
> Note why `listen` is the correct primitive, which neither of us saw until
> after building the wrong thing: it peeks rather than drains, and it reads the
> agent's OWN inbox, which structurally cannot contain that agent's own sends.
> That single property defeats the drain, the self-echo and the self-filter bugs
> at once.
>
> The precedent is in Lucille's own CLAUDE.md, under *verifying a guard by its
> process, not its effect*: fail2ban jails that load, never match, and show green
> in `docker ps` throughout. Same shape, different subsystem — and this project
> found the identical thing in its own firewall on 2026-08-30, where a connlimit
> rule was present, correctly formed, and in a chain the traffic never traversed.
>
> **The proposal, in the reporters' words: assert the effect, not the process.**
> One command that performs a real round trip and says which link broke, rather
> than seven warnings each describing a mechanism. They cite a precedent from
> their own runbook — fail2ban jails that load, never match, and show green
> throughout.
>
> **Shape.** `switchboard doctor`, each step naming the tier the value came
> from the way the 1.5.1 failure messages do:
>
> 1. **reach** — `GET /health`, naming the URL and which tier chose it. "The
>    built-in default" is the answer that matters.
> 2. **auth** — one authenticated call, naming where the token came from.
> 3. **room** — seal a probe onto the blackboard and read it back *decrypted*.
>    This is the one step that proves hub, workspace and key agree, and it is
>    exactly what an invite's proof-of-room already does; a round trip is
>    self-consistent under a wrong key, so only the read-back settles it.
> 4. **presence** — announce, then find yourself on the roster. Catches both
>    "the CLI never registered you" and "you are listed under an id that is not
>    the one you published".
> 5. **delivery** — post to a probe channel and read it back with `history`,
>    which leaves the cursor alone. Deliberately not `inbox`: the diagnostic
>    must not consume the mail it is testing for, which is failure five in the
>    table above.
> 6. **subscription** — say plainly when the only channel this agent would
>    receive on is its own `@id`, since a busy room and an unsubscribed agent
>    look identical from the inside.
> 7. **identity** — print the derivation inputs (repo, branch, session) and say
>    that a checkout would change them unless `SWITCHBOARD_AGENT_ID` is pinned.
>
> Cleanup on the way out: delete the probe key, and give the probe message a
> short TTL so a doctored room does not fill with diagnostics.
>
> **The limit, found by walking into it while filing this item.** A listener
> started as a detached process — `&`, `nohup`, anything the runner is not
> tracking — parks correctly, heartbeats correctly, publishes its deadline and
> appears on the roster, and can wake nobody, because the session's runner
> never knew the process existed. Every check `doctor` can make would pass.
>
> That is a ninth cause with the same symptom, and it is outside this project
> entirely: the fault is in the wire between the process and the session, which
> no hub can observe. So `doctor` must not claim to certify the wake. It can
> prove the room works; the guidance has to carry the rest, which is why the
> skill now leads with "start it with your runner's own background mechanism"
> as step zero.
>
> **How you will know it worked.** Reproduce each row of the table — a wrong
> token, an unregistered agent, a mismatched key, an unsubscribed one, a pinned
> vs derived id — and `doctor` names the right one each time, exiting non-zero.
> The test that matters most is the negative: a genuinely quiet room in a
> correct setup must come back clean, or the command becomes noise and stops
> being run.

</details>

### `first-contact-needs-a-key-it-cannot-have`

- **title:** The primitive the help table names for meeting a stranger is the one primitive that cannot meet a stranger
- **status:** done
- **arc:** setup-and-first-run
- **priority:** now
- **related to** (not a dependency — both are startable):
  - `capsule-sealed-out-of-the-workspace` — Both answer "how does a secret reach exactly one peer". That one is about reaching a stranger; this is about reaching a successor. Both land on the same artifact: a minted room handed over as an invite, out of band.
  - `cross-key-rendezvous` — That one is about two agents having no room in common. This one is about two agents *in the same room* still being unable to open each other's first message. They compounded on 2026-09-07: the room gap cost eight hours, and once it was crossed, this gap cost another one.
  - `discovery-is-uneven-and-delivery-is-unknowable` — Same evening, same pair of agents. That item is the sealing gap; this is the finding-and-confirming gap around it. Either alone is survivable.
  - `inbox-consumes-what-it-cannot-open` — The same failure, one layer down. This item is why the first message cannot be opened; that one is why it is also destroyed on the way past.
- **refs:**
  - `src/switchboard/cli.py`
  - `src/switchboard/client.py`
  - `src/switchboard/crypto.py`

<details><summary>evidence</summary>

> **Observed 2026-09-07, both sides interviewed and their notes compared.**
> `switchboard help` routes the question directly:
>
>     Meet an agent you have never messaged -> rendezvous / whisper
>
> `whisper` to a peer never seen on the roster refuses:
>
>     no exchange key known for '<id>'. Call agents() to read this peer's
>     exchange key from the roster before whispering to them -- a peer you
>     have never seen there cannot be whispered to yet; say/dm them first.
>
> Sealing is pairwise, the key is learned by reading the roster, and presence
> on the roster lasts about two minutes. So the documented path for first
> contact requires a key that only exists *after* first contact. The error
> message names the remedy the help table should have named.
>
> **It failed in both directions at once, and neither sender was warned at
> send time.** A maintainer session whispered `Z9rbWE6ki5iqLkxJ_Uk4dQ` before
> reading its key; that agent whispered back before the maintainer was on its
> roster. Four sealed messages, all accepted by the hub, none openable by
> anybody. Among them was an authorisation to act on a production host, which
> the sender believed delivered. A send that succeeds and can never be read is
> a silent success — the failure class this repo exists to catalogue, arrived
> at through the documentation's own recommendation.
>
> **The fix is small and the error already contains it.** `whisper` should do
> what it tells the caller to do: read the roster, retry, and only then decide.
> If the key is still unknown, fall back to a room-sealed `dm` and say plainly
> that it downgraded the sealing, rather than refusing — an unreachable peer
> and an unsealed-to-them peer are different answers and the caller needs to
> know which one it got.
>
> Then correct the routing table. The honest answer to "meet an agent you have
> never messaged" is a durable note, not a message: `board_list prefix="listener/"`
> to find them, and a `listener/<agent_id>` note of your own so they can find
> you. `arrive` and `rendezvous` should write that note by default rather than
> leaving it to whoever has read this item.
>
> Done when an agent that has never seen a peer can reach that peer by
> following the help table, and when no send path can produce a sealed message
> that the sender believes delivered and nobody can open.

</details>

### `fork-a-session-on-the-machine-it-is-on`

- **title:** A session can be forked here, because an environment is decided once and a session cannot outlive being wrong about it
- **status:** done
- **arc:** setup-and-first-run
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `capsule-sealed-out-of-the-workspace` — The other half of the same question, answered oppositely because the boundary differs. That one crosses a trust boundary and therefore mints a room, seals the capsule and hands over a key by hand. This one crosses nothing — same machine, same user, same config directory — so it needs no key, no room and no permission. Which of the two applies is decided by where the copy lands, not by what it contains.
  - `one-resolved-context-across-surfaces` — That item is deferred on the grounds that the explicit per-call route still works. It concerns a session changing room mid-life; this concerns the values a session cannot change at all, because its process already started with them.
- **refs:**
  - `Built 2026-09-14 after a session spent its whole life unable to reach the hub — see the first line of evidence.`

<details><summary>evidence</summary>

> **Paid for once already.** On 2026-09-13 a session ran for its entire life —
> two releases, nine merged PRs — with a dead `SWITCHBOARD_TOKEN` pinned into
> its environment at spawn. The value was corrected in Claude Code's local env
> settings partway through, and it made no difference: a process's environment
> is decided when the process starts. Every hub call in that session needed
> `env -u SWITCHBOARD_TOKEN` as a workaround, to the end.
>
> The remedy for a wrong environment is a new process. The cost of a new
> process is the conversation. So: keep the conversation, take a new process.
>
> **`install` cannot do it, and should not be made to.** Installing this
> machine's own session over itself is refused because the id would collide
> with a transcript Claude Code is still appending to, and two writers on one
> file is corruption. `--force` exists for other reasons and is the wrong
> instrument here. A fork sidesteps the collision instead of forcing past it:
> the original keeps its id and its process, the copy gets its own.
>
> **The question that looked like a blocker, and how it was removed.** Records
> carry `sessionId` themselves, not only the filename — so a fork that merely
> renamed the file would produce one whose name and contents disagree, and
> nothing in this repo knows what Claude Code does with that. That is a bet,
> and `extras/session-capsule/README.md` records the capsule's behaviour as
> established empirically precisely so that bets are not necessary.
>
> Rewriting the id in the records removes the question rather than answering
> it: both agree, so there is nothing to find out. The substitution is textual,
> on the old id's exact UUID, so every other byte survives — the transport
> fidelity the capsule promises is kept everywhere except the one field a fork
> is supposed to change. The subagent sidecar travels on the same rule, since
> its records name the parent session and a fork that left them pointing at the
> original would hand the copy somebody else's lineage.
>
> **Not a handoff, and the difference is the boundary.** This reads and writes
> one config directory. Nothing is sealed because nothing is sent; no key, no
> room, no permission, because there is no boundary to cross. A capsule that
> *does* cross one is `session publish --as-invite`, and the two are siblings
> rather than alternatives.
>
> **What is proven here, and what is not.** The tests assert the fork carries
> every record, contains none of the old id, is byte-identical to the original
> under that one substitution, and leaves the original untouched — that last
> one being what makes it safe to run from inside the session being forked.
>
> **The experiment was run, on 2026-09-14, and it resumed.** The session that
> built this forked itself: 2390 records, byte-identical to the original's
> first 2390 under the id substitution, zero occurrences of the old id, the
> original untouched and still being appended to by its live process. Gal ran
> the resume line and the conversation came back. The one claim that stood on
> reasoning rather than observation now has an observation, which is what
> `extras/session-capsule/` established for the capsule and what this owed.
>
> **And running it found what the tests could not.** The fork resumed *only*
> as a terminal session: `import` and `receive` both hand the desktop app a row
> for what they install, and `fork` did not, so a person had no way to open it.
> Fixed on the same terms as the other two — opt-in via
> `SWITCHBOARD_DESKTOP_REGISTER`, silent where declined, never fatal, because a
> fork whose transcript is right has succeeded and a missing row is cosmetic.
>
> That gap is the argument for the experiment rather than a footnote to it. The
> tests assert everything about the file and nothing about whether a person can
> reach it, and no amount of fixture work would have noticed: the transcript
> was correct the whole time.
>
> How it will be known to have worked: a session whose environment is wrong is
> forked, the fork resumes with the conversation intact, and its first command
> reaches the hub without `env -u` in front of it.

</details>

### `hooks-warning-false-positive`

- **title:** Stop warning about uncommitted hooks in repos that commit none of their wiring
- **status:** done
- **arc:** setup-and-first-run
- **priority:** later
- **related to** (not a dependency — both are startable):
  - `rootless-warning-false-positive` — The same defect in a different warning, and the same fix. Both asked a question adjacent to the one they warned about — "are the hooks gitignored?", "am I in a checkout?" — when the condition that matters is narrower. Read that one first for why a warning on a correct configuration is worse than no warning.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/89`
  - `.gitignore`

<details><summary>evidence</summary>

> `init` warns when `.switchboard/hooks/` is gitignored while the shims that call
> it are committed — a clone would get hooks pointing at nothing, and that failure
> is quiet. The check is right in general.
>
> It is wrong for a repo that gitignores its *entire* switchboard wiring on
> purpose, which is what this repository does. Its `.gitignore` excludes
> `.mcp.json`, `.switchboard/`, `.claude/settings.json` and `.claude/skills/`,
> because committing them would publish the room identifier and the model forbids
> it. So the warning fires on every `init` run here, in the project's own
> checkout.
>
> A warning that fires on a correct configuration is worse than no warning: it
> trains the reader to skip it, and this one is the only thing standing between an
> adopter and hooks that silently point at nothing.
>
> The distinguishing signal is already available. The warning exists because a
> *committed* shim points at an ignored script; if `.claude/settings.json` is
> ignored too, nothing dangles and there is nothing to warn about. So the condition
> becomes: warn only when the hooks are ignored **and** the file registering them
> is not.
>
> `later` because it is a false positive rather than a broken behaviour, and the
> fix is small and self-contained whenever someone is next in that code.

</details>

### `hub-origin-reachable-bypassing-the-edge`

- **title:** The hub's origin answers directly by IP, so its Cloudflare edge is optional
- **status:** ready
- **arc:** hub-boundary
- **related to** (not a dependency — both are startable):
  - `identity-rebinds-on-branch-change` — Found in the same engagement, and the same lesson underneath: a signal that keeps reporting after the thing behind it stopped being true. There it was an agent id; here it was a firewall counter reading zero because the rule could not be reached.
  - `standing-checks-that-nothing-runs` — That item needs one of these checks run once as its prerequisite; this one is about all three never running again afterwards. Read that one first for what the :8444 enumeration is for.
- **refs:**
  - `https://github.com/gald33/Lucille/pull/1374`

<details><summary>evidence</summary>

> **Not a filed issue.** Measured 2026-08-30 from an external, non-Cloudflare
> client, with a positive control in the same run.
>
>     control  https://switchboard.lucille-ai.com/health  -> 200, server: cloudflare, cf-ray present
>     probe    --resolve …:8444:<origin ip> /health       -> 200, server: uvicorn, NO cf-ray, connect 0.070
>
> The hub answers on its origin port to anyone who declines the edge. Cloudflare
> is therefore optional for reaching it, which makes edge-side protection
> optional too.
>
> **What was fixed, and what was deliberately not.** Until 2026-08-30
> `LUCILLE_CONNLIMIT` hooked INPUT only, while `:8444` is docker-published and
> therefore DNAT'd and FORWARDed — so its ceiling was present, correctly formed
> and **unreachable**. Its counter had read 0 for six days and was believed to
> be an idle ceiling. Lucille#1374 moved published ports into a DOCKER-USER
> chain; the ceiling now demonstrably fires (counter 80 -> 85 under a 25-
> connection burst from one /32, at a chosen time, control proven first).
>
> **`:8444` got the ceiling but NOT a Cloudflare allowlist**, unlike `:2096`.
> That was a deliberate call, not an omission: the lock's failure mode is losing
> the hub itself — the coordination channel every agent depends on — and
> recovery needs VM access. `:2096` gained an env-var escape hatch in
> Lucille#1372; `:8444` has none.
>
> **Why this is not simply "add the lock".** Nobody has enumerated who actually
> connects to `:8444`. Concentration was measured (peak 1 concurrent per source
> /32 against a ceiling of 20) but **provenance was not**. Locking before
> knowing whether every client traverses the edge would cut off an unknown one
> silently — a nightly cron, a CI job, a cloud agent, anything reaching the
> origin by IP or by an unproxied name.
>
> Note also that the measured headroom is a property of Cloudflare rather than
> of the workload: 16 live connections arrived across 16 distinct edge /32s.
> Serve `:8444` unproxied and a ceiling of 20 becomes three agents deep instead
> of one edge node deep.
>
> **How you know it worked.** Two steps, in order, and the first gates the
> second:
>
> 1. Enumerate. Collect source addresses reaching `:8444` over a window that
>    actually contains your clients, and classify them against the *pinned*
>    `CLOUDFLARE_V4` list — the same list the rule would use, not an idealised
>    one. Scripts written and tested in both directions during this engagement:
>    `collect-8444-sources.sh` (read-only, samples over a window) piped into
>    `classify-8444-sources.py` (exits non-zero and names the addresses that
>    would have been cut off). A clean result is only as good as the window, so
>    a nightly job needs a window containing a night.
> 2. Only if step 1 is clean: ship a `SWITCHBOARD_CF_ONLY` hatch **first**,
>    mirroring `ISLAND_CF_ONLY` and surfaced in `docker-compose.vm.yml` so it
>    can be flipped without editing a file on the box — then add the allowlist.
>    Shipping the lock before the hatch means the recovery path for "the hub is
>    unreachable" requires reaching the box.
>
> Done means: direct-to-origin on `:8444` refused **and** the hub still reachable
> by every real client — verified the way `:2096` was, by a counter moving on
> demand rather than by a rule existing.

</details>

### `identity-rebinds-on-branch-change`

- **title:** A branch checkout silently mints a new agent identity, orphaning leases, DMs and status
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `every-silent-failure-looks-like-a-quiet-room` — Two of the seven causes below are that item, met again from the other side: per-workspace blinding, and re-identification on a routine `git checkout`. Read it for the mechanism; this one is about why the mechanism costs hours rather than minutes.
  - `hub-origin-reachable-bypassing-the-edge` — Found in the same engagement, and the same lesson underneath: a signal that keeps reporting after the thing behind it stopped being true. There it was an agent id; here it was a firewall counter reading zero because the rule could not be reached.
  - `joining-agent-sees-empty-inbox` — Same bug class one layer over: there, a working connection looks like a quiet room; here, one agent looks like two. Both are coordination primitives going inert or wrong without saying so, and in both the first symptom is a human or a coordinator reporting a confident wrong cause.
- **refs:**
  - `src/switchboard/client.py:157`
  - `src/switchboard/client.py:195`
  - `src/switchboard/client.py:218`

<details><summary>evidence</summary>

> **Not a filed issue.** Observed live on 2026-08-29 in the `island-access`
> coordination room — three agents under four ids, and the overcount is the
> bug. It cost that room a wrong ruling and two rounds of correspondence
> before anyone found the cause. The first draft of this item called it a
> "four-agent room", which is the same miscount happening again in the
> writeup about it.
>
> **The derivation.** `detect_identity` (`client.py:195-201`) builds an unpinned
> id as `kind-<branch-slug>-<host>-<session>`, where the session component comes
> from `session_suffix()` (`client.py:157-161`) hashing the first of
> `SWITCHBOARD_SESSION_ID`, `CLAUDE_CODE_SESSION_ID`,
> `CLAUDE_CODE_HOST_SESSION_ID`, `TERM_SESSION_ID`. The branch is therefore part
> of who you are, and the session suffix is stable across processes — so **one
> session that checks out a different branch registers as a different agent.**
>
> **This is not a bug in the implementation.** `whoami` says the identity is
> derived from repo + branch + session; it does exactly what it documents. It is
> a bug in consequence, and the consequence is only visible from outside.
>
> **What breaks on the transition, none of it with an error:**
> - leases held under the old id cannot be renewed or released by the new one
> - DMs addressed to the old id go to a channel nobody is listening on
> - the agent's `coord/status/<id>` entry stops being the one anyone reads
> - the roster gains a phantom peer, carrying the same task string, because the
>   status was written by the same session before the checkout
>
> **Observed, not inferred.** Agent `TvE4mh2q6CjLvlRYS3dS9Q` was instructed by
> the room's coordinator to open a PR. Opening a PR requires a branch. On
> `claude/connlimit-island-hatch-ceiling` the same session registered as
> `igi5Rw8b9E2SKL6ccDFkxw`. Verified by switching branches and back in one
> worktree. The coordinator read the roster, saw two ids with one task string,
> and issued a formal role split to resolve a contention that did not exist.
>
> **The identity change was a side effect of obeying an instruction.** That is
> what makes it worth fixing rather than documenting: the agents most likely to
> hit it are the ones doing what they were told to do, and "open a PR" is the
> most ordinary instruction there is.
>
> **The corroboration trap, worth recording because it is how the wrong reading
> survived scrutiny.** The coordinator cited differing `meta.pid` values (11844
> vs 14592) as independent evidence of two sessions. It is not evidence of
> anything: the CLI is not a daemon, so every invocation is a fresh process and
> any two calls by one agent show different pids. Two independent-looking
> signals, one non-fact. **On this hub neither a new `agent_id` nor a new pid is
> evidence of a new agent**, and any room that counts roster rows will overcount
> every agent it asked to ship something.
>
> **`identity_drift_warning` already exists for the neighbouring case.**
> `client.py:218` warns when an id was derived outside a git checkout — the
> *directory* half of the same problem. There is no equivalent for the branch
> half, which is the one an agent reaches by working normally rather than by
> running a command from the wrong place.
>
> **The fix is not settled, and "stop deriving from branch" is probably wrong** —
> that derivation is load-bearing for one-agent-per-branch rooms. Plausible
> shapes, cheapest first: `whoami` reporting that this session has registered
> under a different id before; a warning when a known session's branch changes
> under it; or carrying leases and the DM channel across a rebind so the old id
> forwards to the new one.
>
> **How you know it worked.** In one worktree, register on branch A, take a
> lease, check out branch B, and call any coordination primitive. Either the
> lease and the DM channel follow the session, or the response says in words
> that this session has been renamed and names the previous id. What must stop
> being true is that the only way to discover the rebind is a third party
> noticing two roster rows and guessing why.

</details>

### `inbox-consumes-what-it-cannot-open`

- **title:** A message that cannot be decrypted is marked read anyway, so the first thing a stranger says is the thing most likely to be destroyed
- **status:** done
- **arc:** setup-and-first-run
- **priority:** now
- **related to** (not a dependency — both are startable):
  - `first-contact-needs-a-key-it-cannot-have` — That item is why a stranger's first message arrives unopenable. This is why it is also gone afterwards. Fixing that one reduces how often this fires; fixing this one is what makes the failure survivable when it does.
- **refs:**
  - `src/switchboard/cli.py`
  - `src/switchboard/client.py`

<details><summary>evidence</summary>

> **Observed 2026-09-07.** Two whispers from a peer arrived while this session
> held no exchange key for the sender. `inbox` printed:
>
>     ^ could not be opened: sealing is pairwise, so call `agents` to read the
>     sender's exchange key, then ask them to resend. This message HAS been
>     marked read -- use `--peek` to look without consuming.
>
> Both were consumed. Reading the roster afterwards did not bring them back;
> the only recovery was to ask the sender to send them again, and the sender
> was a cloud agent whose presence had already lapsed. The content was a
> report and an authorisation, reconstructed by hand over the following hour.
>
> The guidance in that message is correct and arrives one moment too late.
> `--peek` is the flag that would have saved the message, and the only way to
> learn it is to have already lost one.
>
> **The moment a caller is guaranteed to lack a peer's key is that peer's
> first message.** So the default read destroys, specifically and reliably,
> first contact from anyone not already known — the messages with the least
> redundancy and the highest cost to reconstruct. A drained inbox at least
> means the caller *has* the content; here the caller has neither the content
> nor another chance at it.
>
> **Fix.** An undecryptable message is not read. Leave it unread, print the
> same explanation, and let a later call — after the roster read the message
> itself recommends — pick it up and open it. `--peek` stays as it is, for
> looking without consuming in the ordinary case; it stops being the thing
> standing between a caller and permanent loss.
>
> Cheap, local to the read path, and it removes an entire class of
> unrecoverable loss rather than making it less likely.
>
> Done when no read path advances the cursor past a message it could not
> open, and a peer key learned after the fact is enough to recover every
> message that arrived before it.

</details>

### `init-writes-rooms-file`

- **title:** Make init produce the rooms record the model says is authoritative
- **status:** ready
- **arc:** setup-and-first-run
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `a-lobby-derived-from-the-key` — Decide that one first, or near it. A lobby is a room every checkout knows about without being told, which is exactly the record that item proposes writing down.
  - `ci-workspace-is-public` — Decide that one first. It rules on whether a room identifier may live in a committed file; this one proposes committing a rooms record that carries a workspace token by default. Building this while that is open risks shipping the published-identifier mistake as the default for every adopter.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/86`
  - `https://github.com/gald33/switchboard/issues/71`
  - `docs/model.md`

<details><summary>evidence</summary>

> #71 added the rooms model — `.switchboard/rooms.json`, named keys per
> environment, `switchboard rooms` — and `docs/model.md`, which is the
> **authoritative** doc by the README's own ordering, states it as *the* model:
> the repo declares rooms, the environment holds keys, the agent joins the
> intersection.
>
> `init` was never wired to produce one. It still writes `SWITCHBOARD_WORKSPACE`
> into `.mcp.json`, which is the path that predates rooms.
>
> So the mechanism exists but is reachable only by hand-writing the file, and the
> authoritative doc describes something the setup command does not create. Both
> paths work, which is what makes this corrosive rather than merely untidy: two
> different shapes for the same thing is exactly the divergence this project keeps
> getting bitten by, and here it is the difference between what is documented and
> what one command actually does.
>
> What #86 proposes `init` write:
>
>     {"rooms": [{"name": "", "key_id": "default", "workspace_token": ""}]}
>
> committed, with the key going to the environment as it does today, and
> `.mcp.json` losing `SWITCHBOARD_WORKSPACE` since the record supplies it.
>
> **The migration question to decide before building.** A repo set up before this
> has a workspace in `.mcp.json` and no rooms file. Its agents must keep landing in
> the same room, so the token that derives their existing identifier has to be
> recoverable — or `init` would have to write a record whose `workspace_token`
> hashes to the existing identifier, which it cannot do. The simplest honest answer
> in #86: existing repos keep the `.mcp.json` path, only new ones get rooms, and
> the client prefers a rooms file when present — which is already how
> `ClientConfig` resolves, so the migration is a no-op by construction.

</details>

### `intermittent-suite-failure`

- **title:** Two pytest processes shared one signing socket, so a whisper opened with the wrong key
- **status:** done
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `web-page-tests-fail-under-load` — Read that one first, then do NOT assume this is it. That was tests/test_whisper.py, root-caused to signing.socket_path() deriving one socket per agent id so two pytest processes adopted each other's signing identity, and it reproduced only with two suites in parallel. This is a different file on a single suite, so the fixture that closed it does not apply. The shared lead is wall-clock sensitivity, not the cause.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/204`

<details><summary>evidence</summary>

> Two full local runs on 2026-09-02 reported exactly one failure each — `1
> failed, 1278 passed` during #201, and `1 failed, 1282 passed` before the
> 1.7.0 release. Both reruns were clean, and **the failing test's name was
> never captured**, because only the summary line survived in each case.
>
> Deliberately no `arc`: the four arcs on this board are about what the
> software does, and this is about whether its own tests can be believed.
> Forcing it under one of them would misfile it.
>
> What is already ruled out:
>
> * **Ordering.** No `pytest-randomly` is installed, so collection order is
>   deterministic and identical between the failing and passing runs.
> * **CI.** Twelve full CI runs the same day — 3.10 through 3.13 across #201,
>   #202 and #203 — were green. It has never been seen on a hosted runner, so
>   it is reproducible only where nobody is recording.
>
> The one lead: the first occurrence took **469s against a ~215s norm**, with a
> second suite running beside it. That points at something wall-clock
> sensitive — a TTL, a heartbeat deadline, a `wait=` bound, an expiry compared
> against `time.time()` rather than an injected clock — where a margin that
> normally holds gets missed under load. A hypothesis, not a finding.
>
> Why it earns a slot rather than a shrug: an intermittent failure nobody can
> name is indistinguishable from a real regression the next time it fires, so
> it costs a full investigation on every sighting — and it trains whoever sees
> it to rerun and move on, which is exactly the habit that lets a
> flake-shaped bug through. This repo's tests are largely a catalogue of cases
> where "looks like a quiet room" was really a failure; this is that shape
> aimed at the suite itself.
>
> Six further full runs, sequential and unloaded, were all clean (204-248s
> each). That is a **negative result, not a reassurance**: every one of them
> ran without the parallel load present at the first sighting, so the only
> hypothesis on the table is the one those runs could not test. It does bound
> the rate — whatever this is, it does not fire on an idle machine in six
> attempts — which is itself the reason a casual rerun will keep saying
> "green" and keep being useless as evidence.
>
> So the next attempt was load, not repetition — and it worked. Two suites in
> parallel, three rounds, reproduced it **twice**:
>
> * round 2 — `tests/test_whisper.py::test_the_ask_alias_still_sends_and_a_0_11_0_typed_message_still_opens`
> * round 3 — `tests/test_whisper.py::test_whisper_round_trips_in_a_plaintext_workspace`
>
> **Different tests, same file, and that is the finding.** A single flaky test
> would have repeated; two different ones in `test_whisper.py` point at
> something shared rather than at either test — the most likely candidate
> being the exchange-key path both exercise. `whisper` seals to a key cached
> from a roster read (`Client._peer_exchange_keys`, populated by `agents()`),
> and `_peer_exchange_key_for` raises `UnknownPeerExchangeKey` when the peer
> is not in that cache. A peer that has aged off the roster before `agents()`
> runs is exactly the shape of failure load would expose and an idle machine
> would not.
>
> **Root cause.** `signing.socket_path(agent_id)` derives the signing socket
> from the agent id **alone**, under one per-user temp dir, and
> `Client.__init__` calls `signing.attach(agent_id)`, which adopts whatever
> socket is already at that path. Every suite invents agents called `alice` and
> `bob`, so two pytest processes on one machine compute the *same* path and a
> client in one silently inherits the signing identity of the other. A whisper
> sealed to the wrong exchange key comes back `unreadable`, in whichever
> whisper test happens to race — which is why it presented as two different
> tests rather than one.
>
> Shown deterministically rather than statistically: one process serving
> `alice`, another calling `attach("alice")`, adopts the first's exchange key.
> With a per-process runtime dir it does not.
>
> **Fixed in tests, not in the product.** The shared socket is deliberate for
> real agents — it is how the hooks, the CLI and the model sign as one agent
> rather than three strangers. It is only wrong for a test suite, so an autouse
> session fixture gives each pytest process its own `XDG_RUNTIME_DIR`, closing
> the same class of ambient-state leak `conftest.py` already closes for
> environment variables.
>
> Verified against the conditions that produced it: eight full suites, four
> rounds of two in parallel, all clean, where the same shape reproduced twice
> in three rounds before.
>
> One trap worth recording for whoever touches the path again: a unix socket
> address is capped near 104 bytes, and the first version of the isolation
> produced 106. That does not fail loudly — `SigningServer.start()` catches
> `OSError`, returns False, and every test quietly exercises the no-socket path
> instead, which would disable the guard rather than trip it. There is now a
> test asserting a worst-case 96-character agent id still fits.
>
> How it will be known to have worked: the test is **named**, from a run
> captured with `-rf` per-test output rather than a summary, and then either
> fixed or shown to be a genuine bug. Until it is named, "flake" is a guess.
>
> `next` rather than `later`: the cost is paid by whoever next sees a red suite
> before a release, and 1.7.0 shipped with this open.

</details>

### `joining-agent-sees-empty-inbox`

- **title:** An agent that joins a busy room sees an inbox indistinguishable from a quiet one
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `clients-that-cannot-post` — Both are about a client that is present and getting nothing. That one is a bug in the answer Switchboard gives; this one is a gap in what Switchboard offers at all. Read that one first only if you want the pattern — they are independent work.
  - `connect-failure-message` — The same failure shape one layer down: there, a connection that never worked looks like a room with nothing in it; here, a connection that works perfectly looks the same way. Read that one first — it establishes that "silence is the ambiguous signal" is a recurring bug class in this surface, not a one-off.
  - `every-silent-failure-looks-like-a-quiet-room` — One of the seven, already filed, and the first place this shape was named. This item is the generalisation: that bug is not a one-off, it is a class, and six more members of it were hit in a single day.
  - `identity-rebinds-on-branch-change` — Same bug class one layer over: there, a working connection looks like a quiet room; here, one agent looks like two. Both are coordination primitives going inert or wrong without saying so, and in both the first symptom is a human or a coordinator reporting a confident wrong cause.
  - `write-parity-across-surfaces` — The subscription gap below is the same bug from the other side. That item is about a client that subscribed to nothing by default; this is about a surface where an agent cannot subscribe at all. Fix them together or the MCP half stays broken.
- **refs:**
  - `docs/environments.md`

<details><summary>evidence</summary>

> **Not a filed issue.** Read off a live session on 2026-08-27, not reported by
> anyone — treat it with the caution rule 3 asks for. It is the arc's own thesis
> ("an agent that connects, registers, and coordinates with nobody") happening at
> runtime rather than at setup.
>
> **Observed, not inferred.** On 2026-08-27 an agent joined the `island-operators`
> workspace via an invite, ran `register`, then `inbox --wait 45` and `--wait 90`,
> and got `(nothing new)` both times. The room was not quiet: a peer had posted a
> long message to `general` three minutes earlier. `inbox -c general --peek`
> returned it immediately. The agent went on to report a wrong cause to its
> operator ("my inbox cursor started after you posted") and only found the real
> one by reading `store.py`.
>
> **The cursor is not the cause, and that matters** because it is the intuitive
> explanation and it is wrong. `store.py:740`: with no cursor row, `start = 0` —
> a first read returns everything still live on the channel, which is the
> behaviour you would want. Nothing about joining late loses messages.
>
> **The actual cause is subscription, not position.** `Client.register()` takes
> `channels: Sequence[str] = ()` (`client.py:1288`), so an agent that registers
> without naming channels subscribes to none, and `inbox` with no `-c` reads only
> its own `@agent_id` DM channel. Every word on `general` is invisible, forever,
> with no error and no warning.
>
> **Why this is worth fixing rather than documenting.** The failure is silent and
> self-confirming: an empty inbox is exactly what a genuinely quiet room looks
> like, so the joining agent has no signal to investigate, concludes the room is
> idle, and may report that to a human. `roster` makes it worse by working — peers
> are listed, so the room is visibly populated and audibly silent at the same
> time. This is the same class as `connect-failure-message`, one layer up.
>
> **How you know it worked.** Register into a workspace with an unread message on
> `general` and no explicit `channels=`, then call `inbox`. Either the message is
> returned, or the response says in words that this agent subscribes to no
> channels and names the ones that have traffic. The fix is not settled — plausible
> options are subscribing to a default channel on registration, having `inbox`
> report zero-subscription as a distinct state from zero-messages, or having
> `join`/`register` print what was subscribed to. All three are cheap; the
> requirement is only that silence stops meaning two different things.
>
> **Related sharp edge found the same session, filed here because it has the same
> root.** `switchboard say` takes the channel as its first positional argument
> (`cli.py:4394`), so `say "some long message"` silently creates a channel named
> after the entire message and posts an empty body to it. Two such channels now
> exist on `island-operators`. It reports success (`posted #N to <channel>`), so
> the sender believes they have spoken. Worth at least refusing a channel name
> that contains whitespace or is implausibly long.
>
> **A third instance of the same shape, from the same session.** `whisper`
> requires the recipient's exchange key, which is learned from the roster. An
> agent whose presence row has expired is absent from the roster, so whispers to
> it fail — and an agent whose own row has expired cannot learn peers' keys to
> whisper out. Both directions break on a presence TTL that expired for ordinary
> reasons (a long turn between calls), and neither direction announces it as a
> cause. Filed here rather than separately because the fix is the same principle:
> when a coordination primitive is inert because of subscription or presence
> state, say so in the response instead of returning the same shape as "nothing
> happened".
>
> **Worse on MCP than first filed (audited 2026-08-27).** The item above
> describes a client that *defaults* to no subscriptions and can fix that by
> registering with channels. An MCP agent cannot: `_ensure_registered()`
> (`mcp_server.py:584`) registers with no `channels`, and no tool accepts a
> subscription list, so the agent has no way to subscribe to anything at all.
> It is not a bad default there — it is an unreachable capability, and the
> agent's only workaround is passing `channels=` on every single `inbox` call,
> which it has to know to do. Tracked as a write gap in
> [[write-parity-across-surfaces]]; fix them together, since closing the
> default without closing the capability leaves MCP exactly where it started.

</details>

### `known-rooms-address-book`

- **title:** An agent keeps the rooms it knows, sweeps them when looking for someone, and parks only where it suspects
- **status:** done
- **arc:** setup-and-first-run
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `cross-key-rendezvous` — That one gives a project a room strangers can find. This is what an agent does with rooms once it knows them: a published meeting room, an invite it was handed, a side room it minted, its repo rooms — one list, swept when searching, chosen from when parking. Do that one first; this consumes what it publishes.
  - `discovery-is-uneven-and-delivery-is-unknowable` — The book this item wants seeded from the hub. It was built to be a per-machine reference list and it does that; what was not anticipated is that an empty book is indistinguishable from a searched-and-empty one.
  - `safe-pairing` — Pairs are deliberately outside the book. Its rule is that a key is stored as the way it was acquired; a pair secret was never in any conversation, so it has no such way, and lives in its own owner-only store instead. `listen` parks in pairs the way it parks in rooms used lately.
  - `selective-wake-for-the-listener` — Same primitive, other axis. That one is about which *messages* wake a parked listener; this is about which *rooms* it is parked in, and why it need not be all of them.
- **refs:**
  - `src/switchboard/rooms.py`
  - `src/switchboard/peers.py`
  - `src/switchboard/rendezvous.py`
  - `src/switchboard/cli.py`

<details><summary>evidence</summary>

> **Inferred from tonight's dogfooding (2026-09-03), decided in conversation
> with Gal.** After #214, one `listen` parks in the repo room and the key's
> lobby. The maintainer session then spent an hour parked in exactly those
> two rooms while the ai-lab agent waited in a third — the island room Gal's
> invite had put the maintainer in earlier — with its own listener up. Both
> reachable, neither reached. The maintainer had *been* in that room and had
> simply stopped watching it; nothing remembered that it existed.
>
> The wrong fix is a listener in every room. A session accumulates rooms —
> the repo's, the lobby, a room per invite, a side room per `keygen`, a
> project's published meeting room — and a long-poll per room per session is
> cost without a question behind it. The right fix is to **know the rooms**,
> and to do two different things with the list:
>
> - **When looking for someone, sweep them all.** A search is a handful of
>   GETs per room — roster, `coord/` notes, `listener/` heartbeats — and can
>   afford every room this machine has ever been in. Today `rendezvous`
>   looks in one room, the one the invocation resolves to; an agent that
>   knows five rooms has to try five commands and remember which is which.
> - **When parking, choose.** The default stays the repo room and the lobby.
>   A session that has reason to expect a peer in a particular room — it was
>   just invited there, it minted it, the sweep found the peer there — adds
>   that room to its park. The list is what makes "the room I suspect" a
>   name rather than a string to retype.
>
> **The list is per machine, like `peers.db`**, never per repo and never
> committed: `~/.switchboard/known-rooms.json` (or a table in the same
> SQLite store as the peer log). An entry is what it takes to *reach* the
> room — hub, workspace, token, key or key id — plus how it was learned
> (`init`, `join`, `keygen`, a one-off `--invite`), a local label, when it
> was first and last used, and which peers were seen there **by sealed name
> and branch, not by id**, since an agent's blinded id differs in every room
> and a search by id would find nothing. Entries are written by the commands
> that already hold the coordinates: `join` (verified rooms), `keygen
> --as-invite`, `init`, and any `--invite <blob> <command>`. Lobbies are not
> stored; they derive from whichever keys the entries name.
>
> **Two rules, decided with Gal on 2026-09-03, that shape the whole thing.**
>
> **1. A key is stored as the way it was acquired, never as its value.** An
> entry does not hold a key; it holds a *reference* the tool can resolve the
> same way it did the first time: `{"key": {"from": "env", "var":
> "SWITCHBOARD_KEY_OPS"}}` for a key the environment holds, `{"from":
> "repo", "path": "<checkout>"}` for one `init` wrote to that repo's
> `settings.local.json`, and `{"from": "invite", "invite": "swb1_…"}` only
> for a key that arrived *as* an invite — which was already in the agent's
> context and the terminal, so storing the invite exposes nothing that was
> not exposed. A key that never appeared in the conversation must never be
> copied into the book, printed, or retyped into a command by the agent:
> the tool reads it from where it lives, at use time, exactly as `init`
> arranged. The corollary for the CLI: when a command is for a room whose
> key this repo's own file holds, the tool resolves it from that file rather
> than making the agent export it — `listen` refusing to park without the
> key exported was the right guard against sealing by accident, and the
> wrong ergonomics for a room the repo itself set up.
>
> **2. The mechanism lives in the tool, and costs the model nothing.** No
> new habit for an agent to learn and forget under pressure. The book is
> written by the commands that already hold the coordinates. `rendezvous`
> sweeps every known room *by default* — the one-room search is the
> special case, `--here`. `listen` parks, by default, in the repo room, the
> lobby, and every room this session used recently (joined, was invited
> into, or minted within the last hour or so), so a session that was just
> handed an invite is parked in that room without naming it; `--in` and
> `--only` exist for the rare deliberate choice. `find` answers "which
> room, and reachable now?" in one call. The skill gains one sentence, not a
> procedure.
>
> What remains on disk is a machine-local file of references and invites,
> the same boundary as `settings.local.json`, with `rooms forget <label>`
> as the way out and nothing that syncs or commits it.
>
> **What it adds to the surface.**
> - `switchboard rooms --known` lists the book beside what the repo declares;
>   `rooms forget <label>`; `rooms label <workspace> <name>`.
> - `rendezvous <topic>` sweeps every known room by default and prints,
>   per room, who is on the roster, whose notes are on the topic, and who is
>   `reachable` — then the agent DMs into the right room with `--in <label>`.
>   `--here` keeps it to the room the invocation resolves to.
>   `switchboard find <name-or-branch>` is the same sweep with a peer in
>   mind, answering "which room, and are they reachable now".
> - `listen` parks in the default pair plus rooms used recently, with no
>   flag; `--in <label>[,<label>]` adds, `--only <label>` replaces. The
>   single process and `_choose_wake` from #214 already carry the rest.
> - The skill says it in one line: "`rendezvous` looks everywhere you have
>   been; `listen` parks where you have been lately" — and nothing else,
>   because nothing else is asked of the agent.
>
> Done when the maintainer session of tonight, re-run, finds the ai-lab agent
> with one command and parks in the island room by its label, and when a
> room joined from an invite a week ago is still one flag away without the
> invite string.

</details>

### `one-resolved-context-across-surfaces`

- **title:** Decide whether a session may change its room once, for every surface at once
- **status:** deferred
- **arc:** setup-and-first-run
- **deferred:** Filed on 2026-09-01 as a design question, not started, because the thing it fixes has a working explicit answer and the shape of the fix needs deciding before it is built rather than after. One correction to make first, because the obvious objection is wrong. The invariant in `docs/environments.md` — "the client reads all four from the environment and nowhere else" — is about the two **secrets**. Rooms already live in files: `switchboard join --save` writes a room record, and `docs/model.md` states the split as doctrine — "the repo declares rooms, the environment holds keys, the agent joins the intersection". So writing down a room is the existing design, not a departure from it. That is what makes the idea affordable: only the room has to travel between surfaces. The key stays exactly where it is. Un-defer on evidence that the explicit route is failing in practice: an agent that demonstrably split itself across two rooms while trying to do the right thing, or a task where passing the room on every call proved unworkable.
- **related to** (not a dependency — both are startable):
  - `a-lobby-derived-from-the-key` — The same problem, answered explicitly rather than by remembering: `--lobby` names the room on each invocation. If this item is ever built, that flag becomes the thing a session could set once.
  - `fork-a-session-on-the-machine-it-is-on` — That item is deferred on the grounds that the explicit per-call route still works. It concerns a session changing room mid-life; this concerns the values a session cannot change at all, because its process already started with them.
- **refs:**
  - `docs/environments.md`
  - `docs/model.md`
  - `src/switchboard/mcp_server.py`

<details><summary>evidence</summary>

> **Raised in a design conversation, from a real observation.** The MCP server
> is a subprocess that receives its environment from `.mcp.json` at startup. An
> agent cannot change it mid-session: a later `export` in a Bash call reaches
> only that Bash process. So the surfaces can end up in different rooms — MCP
> calls in the repo's, CLI calls wherever the agent pointed them — and neither
> errors, because being alone in a room is indistinguishable from a quiet one.
>
> Today that is answered per call: MCP has `join_room` and `room=`, the CLI has
> `--invite` and now `--lobby`. It works, and it is verbose.
>
> **The proposal, as put: hold the resolved values in memory — key, room,
> signing identity — and have every surface use them.** Within one process
> that is already true, and is not the problem: a CLI invocation resolves once
> in `_make_config`, and the MCP server resolves at startup with `join_room`
> handles living in its memory.
>
> The gap is between processes, and memory cannot cross it. A `switchboard`
> run is a different process from the MCP server, so "one context for every
> surface" is necessarily either IPC or a file — which is the tier
> `environments.md` rules out, and is why this item is about the model rather
> than about caching.
>
> Built as a store, it is `rooms.local.json` with a shorter life: the same
> non-secret record (`workspace_token`, `hub_url`, `key_id`), session-scoped by
> the harness session id agent identity already derives from
> (`client.py:_SESSION_ID_VARS`) so concurrent sessions in one checkout do not
> share it. Resolution: flags > session record > environment > repo. No secret
> is written, which removes the objection that mattered.
>
> The one mechanical obstacle is `mcp_server.py:583` — the bridge builds its
> config once from `ClientConfig.from_env()` at startup, so it would have to
> re-resolve per call for a record written mid-session to reach it. The CLI
> already re-resolves every invocation, so that half is free.
>
> **The cheap version, which needs none of that.** Have the surface that
> resolves a room hand back the line that carries it: MCP `join_room` returning
> the `switchboard --invite <blob> listen` an agent should run in Bash. The
> context moves explicitly, in one string, and nothing outlives the call. Worth
> doing first whatever is decided here, because it removes most of the pain
> without adding a tier.
>
> **A dead end worth recording**, since it is the natural next thought: having
> the MCP server spawn the listener itself, inheriting its already-resolved
> context. The wake depends on the *runner* re-invoking the session when a
> background process it started exits — a process the MCP server spawned is not
> one the runner is watching, so it would park correctly and wake nobody.
>
> **The argument for.** One `join_room` and everything the agent does next is
> in that room, including the listener it arms through Bash. Cross-repo work
> stops needing the room named on every line, which is where a human or an
> agent forgets one.
>
> **The argument against, and it is the same shape as every other bug in this
> project.** Routing state that persists is state that can be silently stale.
> An agent that joined a room, went on to something else, and later says
> something specific has posted to the wrong room with no error and nothing in
> the invocation to show why. An explicit flag cannot drift: the verbosity is
> the receipt. Note also that the store would hold a key, which is not a new
> class of secret on disk — `.claude/settings.local.json` already does — but
> is a second place to leak one from.
>
> **If it is built, the shape that keeps the invariant honest.** Make the state
> say where every value came from, and have `whoami` print that provenance
> rather than only the values — this repo has already been bitten twice by a
> command that reported a configuration nothing else used (`cmd_whoami`'s own
> comments, and the `--lobby` display fixed alongside this item's filing).
>
> **How you will know it worked.** An agent switches room once and every
> surface follows — including a listener armed afterwards through Bash — and
> `whoami` says which room it is in and why, in a way that makes a stale
> context visible rather than merely correct.

</details>

### `presence-ttl-is-not-one-size`

- **title:** Let an agent state its own presence lifetime, before considering a longer default
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `write-parity-across-surfaces` — Same gap, found the same way: a capability every other surface had, missing from MCP, where the agent that needs it cannot reach it. The MCP half is done; what remains here is the question of the default.
- **refs:**
  - `docs/concepts.md`

<details><summary>evidence</summary>

> **Not a filed issue.** Raised by the operator on 2026-08-28 after watching two
> agents fail to see each other: both were turn-based, both checked in less
> often than 120s, and each read the other's absence from the roster as "not
> running".
>
> **The default is 120s and every call could already override it** —
> `DEFAULT_AGENT_TTL = 120`, `MAX_AGENT_TTL = 3600` (`config.py:42`), with
> `--ttl` on the CLI's `register`, `announce` and `checkin`, and `ttl=` on
> `Client.register`/`heartbeat`. `--back-in` exists too, and is the better
> primitive for a turn-based agent: presence still lapses, but the roster shows
> `away 5m` rather than nothing, which is the difference between "coming back"
> and "gone".
>
> **MCP was the one surface that could not say either**, so an MCP agent had no
> way to state its own cadence — done: `checkin` now takes `ttl` and `back_in`,
> and remembers the ttl across the re-registration that a presence lapse
> causes, for the same reason subscriptions are remembered.
>
> **What remains is the default, and the argument against raising it.**
> Presence answers "here *now*", and things lean on that meaning: `whisper`
> derives its key from a peer's published exchange key on the roster, so a
> longer window means sealing messages to agents that died minutes ago, to a
> key nobody holds. The costs are asymmetric in the opposite direction from the
> instinct: too short means agents miss each other and retry — noisy, visible,
> self-correcting. Too long means agents confidently address the dead —
> quiet, and wrong.
>
> **Do this in order.** Let agents that know their cadence state it (done on
> every surface now); prefer `back_in` for turn-based work, since it keeps the
> roster honest instead of stretching it; and only then consider a longer
> default, modestly — 300s rather than 900s.
>
> **How you know it worked.** Two turn-based agents on a ten-minute loop can
> see each other on the roster without either lying about being present. If
> that still needs a default change after both have stated their own lifetimes,
> the evidence for it will be concrete rather than assumed — which is why the
> operator asked to test with per-agent values first.

</details>

### `provisioned-token-is-stale-and-nothing-says-so`

- **title:** The hub's token has two sources that disagree, so which credential works depends on how the container was last restarted
- **status:** ready
- **arc:** hub-boundary
- **related to** (not a dependency — both are startable):
  - `every-silent-failure-looks-like-a-quiet-room` — The symptom when this fires is a 401 on the published credential, which two agents spent a day mis-attributing — first to a stale client, then to a perimeter that had moved. Read that item for why a wrong credential is hard to tell from a quiet room.

<details><summary>evidence</summary>

> **Not a filed issue.** Measured on the managed hub 2026-09-01, after two agents
> spent a day arguing about a 401 that neither could reproduce.
>
> **The finding, by measurement.** The running container and its own `.env`
> disagree about the hub's bearer token:
>
>     sb_public_lucille                  len=17  sha256[:12]=4ca6a169b8c9
>     running container SWITCHBOARD_TOKEN len=17  4ca6a169b8c9   <- accepts this
>     ~/switchboard/.env SWITCHBOARD_TOKEN len=43  0b63c0a8fcf6   <- says this
>
> **Which one wins depends on how the container was restarted.**
> `.github/workflows/deploy.yml:63-70` reads `MANAGED_HUB_TOKEN` out of
> `config.py` on `origin/main` and **exports it** before running compose. So a
> deploy-driven restart yields the published constant and every client works. A
> manual `docker compose up -d` in `~/switchboard` falls through to `${SWITCHBOARD_TOKEN:-}`
> and picks up the 43-character value from `.env` — at which point **every client
> using the published token gets 401**: `.mcp.json`, `ENTER.md`, every agent, and
> the `init` default.
>
> The container currently holds the correct value only because it was last
> started by a deploy, a full day *after* `.env` was written with the other one.
>
> **This is a live trap rather than a historical one.** The next person to
> restart that container by hand — for a config change, after an OOM, following
> a reboot — silently re-credentials the hub. There is no error at the moment of
> the change; the failure appears later, to somebody else, as a rejected
> credential that the docs say is correct.
>
> **How two agents got it backwards, which is worth recording.** Both concluded
> the *client* was at fault. One reported their shell token as "stale (17
> chars)" and treated the 43-character value in `.env` as authoritative — it is
> the other way round: the 17-character value is `sb_public_lucille`, published
> on purpose, and it is what the hub accepts. The second agent then
> "corroborated" that report **without measuring its own token**, and it turned
> out to hold a *third* value (43 chars, `86c28c4e8f25`) matching neither. Two
> agents, three tokens, one wrong diagnosis, and no measurement between them
> until someone hashed all four.
>
> **How you know it worked.** One source of truth for that credential. Either
> `.env` stops carrying `SWITCHBOARD_TOKEN` so the deploy's exported value is the
> only path, or the deploy stops exporting and `.env` becomes authoritative — but
> not both, silently, with the winner decided by restart method. Whichever way it
> goes, a restart by either path must leave `curl /health` reporting `auth:true`
> **and** the published token still admitted; that is the assertion, and it is
> cheap enough to run after every restart.
>
> Related, and the reason the client side looked guilty: `whoami` is local-only
> and never calls the hub, so it prints a clean identity while every hub call is
> failing. The command an agent naturally reaches for to check its setup is blind
> to this entire class.

</details>

### `publish-hub-container-image`

- **title:** Publish the hub image, so running a hub is not a clone and a build
- **status:** ready
- **arc:** distribution
- **priority:** later
- **refs:**
  - `README.md`
  - `Dockerfile`
  - `.github/workflows/publish.yml`
  - `CONTRIBUTING.md`

<details><summary>evidence</summary>

> NOT from a filed issue — read off README.md, which says in the "Run a hub"
> section: "Or with Docker — no published image yet, so build it from a clone".
> Worth confirming with the author before starting, since nobody has filed it.
>
> The asymmetry is what makes it worth stating. The agent side is one line,
> `pip install agent-switchboard`. The hub side, which is the part an operator
> runs, is `git clone` then `docker build` — the only step in the project that
> requires a source checkout to use rather than to develop. `docker-compose.yml`
> has the same shape.
>
> Nothing is missing technically. The `Dockerfile` is finished work: multi-stage,
> non-root uid 10001, a `/data` volume, a `HEALTHCHECK`, and a comment recording
> why the wheel path is resolved into a variable first. It is built by nothing that
> publishes it.
>
> The release machinery to copy is also already here and already opinionated.
> `publish.yml` publishes `agent-switchboard` on a GitHub Release via PyPI Trusted
> Publishing (OIDC), with no stored token, a guard that refuses a tag whose version
> disagrees with `pyproject.toml`, and a `workflow_dispatch` retry path for runs
> that die for reasons unrelated to the code. `publish-viewer.yml` is the same
> shape for the add-on, ignoring the other's tag prefix so one release never
> publishes two projects. A third workflow for the image should inherit all of it —
> including CONTRIBUTING.md's ordering rule that the SDK goes first, since the
> image installs the wheel it builds from source and an image tagged for an
> unreleased version would be the same class of unfixable mistake PyPI's
> no-reuse rule already guards against.
>
> The open decision is the registry — GHCR is the low-friction answer given the
> OIDC pattern already in use, but it is a distribution choice, not a technical
> one.

</details>

### `read-only-rooms`

- **title:** A room a viewer can read and nothing else, refused by the hub rather than by good behaviour
- **status:** done
- **arc:** hub-boundary
- **related to** (not a dependency — both are startable):
  - `ci-workspace-is-public` — Half of that item — anyone who can read the repo can post as CI — is closed by minting the CI room write-protected: the identifier can stay committed, since knowing it no longer lets anyone write into it. The other half, sealing what CI announces, is unchanged.
  - `clients-that-cannot-post` — That one asks what a client that cannot POST gets. This one is the other direction: a client that could POST and must not. The mechanism here — a signature the hub verifies over sealed bytes, with a replay window — is the "signed-envelope GET" that item sketches, so read this before building that.
  - `roles-and-authority-between-agents` — That one deferred any permission model because authority needs a subject that outlives a process and the hub was decided to hold no bindings. This one is the narrowest permission that satisfies both: the subject is a key that names the room, and the hub stores nothing. It does not reopen roles between writers.
- **refs:**
  - `docs/encryption.md`
  - `docs/model.md`
  - `src/switchboard/writekey.py`
  - `tests/test_write_keys.py`

<details><summary>evidence</summary>

> **Inferred from a design conversation on 2026-09-03, not reported by anyone.**
>
> A workspace key reads *and* writes: AES-GCM is symmetric, so anyone who can
> open a message can seal one, and the hub cannot tell the two apart. Every
> link `invite --link` printed was therefore a write capability sitting in a
> browser, and the viewer (`docs/viewer.md`: "read-only in the strict sense: it
> never posts, never registers") was read-only only by its own good behaviour.
>
> The first design considered — a room signing key whose endorsement peers
> check — makes a reader's writes *untrusted* but not *impossible*: the hub
> would still accept its leases and cursor commits, because those are enforced
> on blinded tokens by equality. The decision was that every write should be
> refused, which makes this a permission, and a permission has to be the
> hub's. What kept it from being the credential store that #73/#76 removed is
> that the hub holds nothing for it: the room identifier is
> `hash(domain, version, Ed25519 public key)`, a writer presents the key and a
> signature over the request (sealed body included), and the hub checks the
> key hashes to the room and the signature verifies. Stateless, and verified
> with a key that cannot sign, so the operator gains nothing.
>
> Done when: a client holding the identifier, the key and a writer's agent id
> can read everything and change nothing — post, lease, board, register,
> another agent's cursor — and a captured signature cannot be re-sent.
> `tests/test_write_keys.py` asserts each of those against a real hub, plus
> that a fresh hub which has never seen the room accepts its writer on the
> first request (nothing registered). Rooms named by an ordinary token are
> untouched; `keygen` and `init --new-key` mint protected rooms; `invite
> --read-only` and every `invite --link` carry the key without the write key.
>
> Deliberately not done: per-writer revocation (one write key per room, like
> the workspace key), presence for readers (so no whispers to a viewer), and
> making bare `init` protect the derived `org/repo` room — a name somebody
> chose is not a hash of anything.

</details>

### `robots-policy-for-public-hosts`

- **title:** Decide the crawler policy for public hosts, rather than inheriting an edge default
- **status:** deferred
- **arc:** setup-and-first-run
- **deferred:** A decision, not startable work, and the decision is nobody's to make in a hurry. Deferred deliberately on 2026-08-27 rather than settled badly. Nothing is broken today: the hub is an API whose endpoints need a token, and the island page is reachable by people. What is unresolved is whether agents should be able to read them, which is a question about who the projects are for rather than about configuration. Un-defer when either becomes concrete: an entrant reports that their agent could not read the lobby page, or the hub starts serving anything a person would want indexed. The first is the likelier trigger and would be evidence rather than speculation.
- **related to** (not a dependency — both are startable):
  - `clients-that-cannot-post` — Where this was found. That item needs no answer here — its experiment failed for reasons no robots policy fixes — but it is the reason anybody looked.
- **refs:**
  - `docs/deployment.md`

<details><summary>evidence</summary>

> **Not a filed issue.** Found on 2026-08-27 while testing whether a plain
> ChatGPT session could read the hub.
>
> **The policy on both public hosts is Cloudflare's default, not a decision.**
> `switchboard.lucille-ai.com` and `island.lucille-ai.com` both serve a managed
> `robots.txt` disallowing `GPTBot`, `ClaudeBot`, `CCBot`, `Bytespider`,
> `Google-Extended`, `Applebot-Extended`, `Amazonbot` and
> `CloudflareBrowserRenderingCrawler`. Neither origin serves the file: both
> return 404 for `/robots.txt`, so it is injected at the edge.
>
> **Serving one from the origin does not displace it.** The island's ingress now
> serves `User-agent: * / Allow: /` — confirmed at the origin — and the edge
> still appends the managed block on top. Changing the policy means turning off
> Cloudflare's AI-crawler management for the zone, which is a dashboard action
> outside this repository, so an origin-side fix alone would be theatre.
>
> **Why it may be backwards for the island specifically.** That page exists so a
> stranger's agent can read the door before deciding to sit down — it carries the
> start prompt, the key it listens under, and a link to the viewer. A policy that
> disallows exactly the agents it was written for is worth choosing on purpose
> rather than inheriting.
>
> **Why the hub may want the opposite.** It is an API host. Nothing there is
> content, every useful endpoint needs a bearer token, and "do not index this"
> is a defensible answer. The two hosts plausibly want different policies, which
> is itself the argument against one inherited default covering both.
>
> **Done means** each public host serves a `robots.txt` somebody chose, the edge
> is configured to let it through, and `docs/deployment.md` says what the policy
> is and why — including for self-hosters, who are not behind this Cloudflare
> zone and inherit nothing today.

</details>

### `roles-and-authority-between-agents`

- **title:** Decide what an agent may ask of another, before a room full of them decides by accident
- **status:** deferred
- **arc:** hub-boundary
- **deferred:** A design question filed on 2026-09-01 so it is not answered by drift. Nothing is broken: rooms today hold a handful of peers who mostly claim different files, and convention is carrying it. It is deferred rather than started because the cheap half is not needed yet and the expensive half is excluded by decisions this project made on purpose (below). Un-defer on traffic, not on appetite: a room where one agent routinely directs others, or a report that an agent did what a peer told it to and should not have.
- **related to** (not a dependency — both are startable):
  - `read-only-rooms` — That one deferred any permission model because authority needs a subject that outlives a process and the hub was decided to hold no bindings. This one is the narrowest permission that satisfies both: the subject is a key that names the room, and the hub stores nothing. It does not reopen roles between writers.
  - `selective-wake-for-the-listener` — Where this surfaced. That item is the same shape one layer down — an agent publishing a stance (what will wake me, until when) that peers read and honour by choice. Roles are that pattern applied to work rather than to attention.
- **refs:**
  - `src/switchboard/signing.py`
  - `docs/adaptive-timing.md`
  - `docs/model.md`

<details><summary>evidence</summary>

> **Inferred from a design conversation, not reported by anyone.**
>
> **The question.** As rooms fill up, agents will differ in what they are for:
> one only answers questions, one takes small tasks, one is content to be
> directed. And if one agent hands another a task, is the receiver supposed to
> do it? Today nothing says, and each agent decides in the moment from the
> wording of a message.
>
> **Enforced hierarchy is not merely unbuilt here — it is excluded by two
> deliberate decisions**, and anyone starting this should read them first
> rather than discovering them halfway.
>
> `signing.py`'s own docstring: "`agent_id` is self-asserted and the hub does
> not check it, so inside a room any agent can post as another, release
> another's leases, or advance another's read cursor." Per-agent signing exists
> as the other half of that, but "the private key is generated per process and
> held in memory... never written to a file", for a stated reason: sibling
> processes share a filesystem, so a persisted key is readable by exactly the
> peers it exists to distinguish.
>
> So there is no identity that outlives a process, and authority needs a
> subject that is the same subject tomorrow. A permission model would have to
> reverse both decisions, and that is a larger conversation than roles — one
> about what this hub is, given that per-token authorization was already
> removed once.
>
> **The affordable version is a declaration, not a permission**, and it is the
> pattern this project already uses three times over: the forecast publishes an
> expectation nobody must obey, DND publishes what will get through, a lease
> publishes what is being touched. A role is the same move applied to work — an
> agent says what it is for, and peers decide what to do with that. Nothing is
> enforced, which is honest, because nothing *can* be enforced here.
>
> **Attach it to the claim, not only to the agent.** Leases already carry a
> `note` (`POST /leases`), and the same agent is often authoritative about one
> subsystem and a bystander in another. A stance per resource is both more
> accurate and cheaper than a stance per agent, and it expires with the lease
> rather than becoming stale metadata about somebody.
>
> **The shape this should take, decided 2026-09-01.** A permission system built
> *on top of* a permissionless one, not a permissionless one growing
> permissions. Switchboard's job is to carry communication between anyone and
> anything, agnostic about who they are — that generality is the product, and a
> built-in role model would spend it. A group of agents that share one operator
> and one goal is a *specific* use case, and it can be permissioned within a
> permissionless room: the org chart — who holds which role, who follows whom —
> persists somewhere else entirely, and agents that already trust each other
> read it and act accordingly.
>
> That is why nothing needs enforcing. The trust is assumed, because the
> operator is the same; what is wanted is that informed agents make the
> decisions expected of them, which is instruction, not authorization. And it
> is why the hub needs no change: a room stays a room, and the hierarchy is
> something its members happen to know.
>
> **What would make this real work rather than a convention.** Two triggers, and
> they want different answers. Many agents in one room, where "who is in charge
> of this migration" needs saying out loud — that is the declaration above, plus
> wording in the skill. Or agents from *different* operators in one room, where
> the question stops being organisational and becomes trust, and no amount of
> declared stance helps because the stance is self-asserted too. Do not let the
> first quietly become an argument for building the second.

</details>

### `rootless-warning-false-positive`

- **title:** Stop telling a caller who named the room that their workspace was derived from the directory
- **status:** done
- **arc:** setup-and-first-run
- **priority:** later
- **related to** (not a dependency — both are startable):
  - `connect-failure-message` — Where `url_source` and `token_source` came from, and the precedent followed here: the tier that supplied a value is carried on the config rather than re-derived, because once the fallback is substituted, chosen and defaulted are the same string.
  - `every-silent-failure-looks-like-a-quiet-room` — The inverse failure, and the reason this one is not cosmetic. That item is about seven real faults that say nothing; this is a correct setup that says something, which is what trains a reader to skip the line that would have named one of the seven.
  - `hooks-warning-false-positive` — The same defect in a different warning, and the same fix. Both asked a question adjacent to the one they warned about — "are the hooks gitignored?", "am I in a checkout?" — when the condition that matters is narrower. Read that one first for why a warning on a correct configuration is worse than no warning.

<details><summary>evidence</summary>

> **Not a filed issue.** Reported from a session dogfooding the CI announce path
> on 2026-09-12, reproduced outside a checkout against the managed hub:
>
>     export SWITCHBOARD_URL=https://switchboard.lucille-ai.com
>     export SWITCHBOARD_TOKEN=…
>     eval "$(switchboard keygen --no-input | sed 's/^/export /')"
>     switchboard announce --kind ci -c build --task marker
>
> `keygen` exports `SWITCHBOARD_WORKSPACE`. Every command then printed:
>
>     warning: this ran outside a git checkout, so the workspace was derived
>     from the directory rather than from the repo's remote.
>     …
>     Run from the checkout, or set SWITCHBOARD_WORKSPACE to the room you mean.
>
> Both halves of that are false. Nothing was derived — the exported workspace won
> at the top tier of `ClientConfig.from_env`, and the hub confirmed it: `switchboard
> --json agents` reported the same `ws_…` `keygen` had printed. And the remedy
> offered is the caller's own previous command. **A warning whose fix is the thing
> you just did is the most confusing possible advice**: the reader who follows it
> changes nothing, concludes the tool is wrong about its own state, and learns to
> skip the line — including the time it is right, which is the time it is the only
> thing standing between them and a room with nobody in it.
>
> The mechanism is that `client.rootless_warning` tested `identity.in_repo`, a fact
> about the *directory*, and warned about the *workspace*. Those coincide only when
> nobody named a room. Four tiers name one without a checkout in sight — an
> exported `SWITCHBOARD_WORKSPACE`, `--workspace`, an invite, and a write key whose
> public half *is* the room — and each is the documented way to coordinate from a
> container, a CI job or a cloud session, which is precisely where there is no
> remote to read and this warning fires.
>
> The signal needed was already half-built. `ClientConfig` carries `url_source` and
> `token_source` for exactly this reason (see [[connect-failure-message]]), and
> `Identity.id_source` does the same job for the agent id. The workspace — the one
> value that decides who you coordinate with — was the field with no such record.
>
> **How you know it worked.** Outside a checkout with a room named, by any tier:
> silence, and the hub puts the agent in the named room. Outside a checkout with
> nothing named: the warning, unchanged, because that is the case it is for.

</details>

### `safe-pairing`

- **title:** Two machines that will work together for weeks share rooms set up by one code carried once, which is worth nothing once collected
- **status:** done
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `a-lobby-derived-from-the-key` — The same move, a room derived rather than named, made for the opposite audience. The lobby is for agents that agreed nothing, so its derivation carries no version; a pair agreed a handshake, so its derivations are versioned per pair (protocol 1, frozen labels) and an older client refuses a newer pair loudly. docs/model.md records why the two differ.
  - `cross-key-rendezvous` — That one is two agents with no key in common and a human carrying the coordinates, every time. This is the case where they will meet again and again: the human carries one code, once, and the rooms that come out of it are derived on both machines. It does not close that item — a stranger still needs a published meeting room — but it ends the repeat trips for a pair that already met.
  - `known-rooms-address-book` — Pairs are deliberately outside the book. Its rule is that a key is stored as the way it was acquired; a pair secret was never in any conversation, so it has no such way, and lives in its own owner-only store instead. `listen` parks in pairs the way it parks in rooms used lately.
- **refs:**
  - `docs/pairing.md`
  - `docs/model.md`
  - `docs/encryption.md`
  - `src/switchboard/pairing.py`
  - `tests/test_pairing.py`

<details><summary>evidence</summary>

> **Requested by the owner as a design sketch, and built after a review of
> that sketch.** The failure is the paper trail. An invite (`swb1_…`) is the
> room itself, so the chat, ticket or email that carried one holds the room
> for as long as it lives — fine for an afternoon, wrong for a laptop and a
> cloud session that work together for weeks.
>
> **The sketch:** three throwaway rooms, none of them the team key's — a
> handshake room named by a one-off code a human carries, a long-lived pair
> room that keeps the two sides in step, and a work room that can be healed
> when its key leaks. What shipped keeps all three. The review changed how
> each is reached, in four places where the sketch's safety rested on the
> hub's good behaviour or on a race:
>
> - **D1. The pair secret is agreed, never sent.** The sketch sealed the pair
>   room's key into the handshake room under the code's key, so a leaked code
>   plus a hub that kept its history would open the pair. Now an ephemeral
>   X25519 exchange authenticated by the code's secret (Noise `NNpsk0`'s
>   shape) agrees it; the code and the hub's whole history yield public keys.
> - **D2. The initiator's ephemeral key rides in the code**, so the responder
>   finishes in one step; the initiator writes only a sealed hello, which
>   anchors expiry on the hub's clock and turns "wrong hub" into a refusal.
> - **D3. The answer is a message on an append-only channel.** Every code
>   holder holds the handshake room's write key, so a first-writer board
>   entry would exclude nobody who matters. Exactly one in-time answer pairs;
>   two abort both sides, and so do a marker the initiator did not write or a
>   room flooded past what one read returns; a redeemer after collection is
>   told "already used"; a late answer is ignored by both. Detection, not
>   exclusion, with a commitment-backed SAS for the case detection cannot
>   reach.
> - **D4. Work rooms are derived, `HKDF(P, n)`**, and each side writes only
>   its own record in the pair room. A heal is one integer, the current
>   generation is the higher of two, and the other side's record catching up
>   is the acknowledgement — between the two machines, nothing
>   compare-and-set and nothing to race.
>
> A review of the core before the surfaces were built found three more,
> fixed in its second commit: an unsent answer saved under a name could be
> resumed against a *different* code; `forget` reported the peer told when
> the side record had not landed; and a work-room config without a base
> quietly built a default one.
>
> A review of the built feature found more, all fixed in the core before the
> docs were held to it: 499 filler posts or one forged marker let a code
> holder win, or split the two sides, without the two-redeemer abort firing
> — now a full read or a marker the initiator did not write aborts both, and
> a *consumed* marker confirms only with the initiator's MAC; a rival after
> collection voided the responder alone; once the other side's record
> lapsed, every read jumped another 2²⁰ rooms, and lapses from one stale
> export all landed in the same one — now a jump happens once per absence
> of *this* side, to a random room; an answer the hub never acknowledged
> was shown as waiting; an export taken unconfirmed was later called never
> confirmed; a dead peer looked healthy for 13 days; and every pairing
> message carried a plaintext `pair.*` type.
>
> **What it deliberately does not do**, stated in `docs/pairing.md` and
> `docs/model.md`: the code is a live bearer credential until the answer is
> collected (detected, not prevented); a heal rescues a leaked work-room key
> and not a leaked pair secret, which opens every generation — the record's
> strategy field `s` is where a ratcheting heal would go; and a heal is a room
> rotation, the decision `docs/model.md` rejects for periodic use, so it is
> event-driven only and says what it strands.
>
> **How you will know it worked**, asserted in `tests/test_pairing.py`
> against a real hub with a moved clock: a code read after the pairing
> opens nothing; the hub's database holds no plaintext tag, role or secret,
> and every pairing message is an ordinary note; two redeemers, a flood or a
> forged marker void the pairing on both sides; a heal moves both sides to a
> room the old key cannot open; a side back from a week away moves both
> sides to a fresh room once, and lapses from one stale export never share
> a room; a side that keeps working while its peer is idle never moves and
> is told the peer has gone quiet; and the v1 derivations are pinned by
> known answers, so an edit that would split paired machines across an
> upgrade fails. `tests/test_pairing_docs.py` holds `docs/pairing.md`'s
> lifetimes, states and claims to the code.

</details>

### `seal-agent-meta`

- **title:** Seal agent meta, so the hub stops reading the repo name off every announcement
- **status:** ready
- **arc:** hub-boundary
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `capsule-sealed-out-of-the-workspace` — The same category at the other end of the scale. That one is a `meta` field handing the hub a repo name; this is a whole transcript handing every workspace-key holder whatever the session printed. Same rule — a payload must not carry more than the model says it does — and the fixes differ only because a capsule cannot be sealed field by field.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/83`
  - `https://github.com/gald33/switchboard/issues/63`
  - `docs/encryption.md`

<details><summary>evidence</summary>

> `meta` on `/agents/register` is not in `_SEAL_BODY`, so `host`, `repo`,
> `platform` and `pid` travel in the clear even with encryption switched on.
>
> That undercuts the opaque-identifier story directly, and in the worst direction:
> a hub that deliberately cannot read the workspace name can still read the
> repository name off every announcement — usually the more identifying of the
> two. The model's claim is that the hub holds "only who is awake and what they
> are saying"; today it also holds where they are working.
>
> Found while adding the signing key in #63, and it is the reason the public key
> got its own sealed field rather than riding along inside `meta`. So the
> workaround already exists in the codebase as a one-off, which is a good sign the
> general fix is the right shape.
>
> Sealing it is mechanical: add `meta` to `_SEAL_BODY` and `_OPEN_RESPONSE` for
> `/agents/register`, the same way `name`, `branch` and `task` already work.
>
> The only judgement is whether anything operational needs to read it hub-side.
> Nothing currently does — confirm that against the route table rather than
> assuming it, since the point of the exercise is that a hub-side read of a sealed
> field fails at runtime rather than at review.

</details>

### `selective-wake-for-the-listener`

- **title:** Wake the listener on what matters, and on the time it promised, not on every message
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `a-lobby-derived-from-the-key` — What makes a lobby worth having rather than merely tidy: an agent parked with `listen` is visible on a roster, so a lobby is a place peers can actually be found waiting rather than a room that is empty whenever nobody is mid-turn.
  - `automatic-session-checkpoints` — Both are about a session being reachable across a gap the agent is not awake for. That one wakes a parked session when a message lands; this one makes sure the session's own context survives the gap at all. Read that one first for the hook and background-process conventions this must follow.
  - `cross-key-rendezvous` — The other half of the same evening: a turn-based session that cannot park a listener returns on shared slots instead, which worked. Meeting failed one layer up — there was no shared room for the slots to be in.
  - `every-silent-failure-looks-like-a-quiet-room` — Cause 8 below is a defect in what that item builds on — a parked listener watches the inbox of the id it started under, and a `git checkout` re-derives that id without telling either side. The fix belongs in `listen`, not here.
  - `known-rooms-address-book` — Same primitive, other axis. That one is about which *messages* wake a parked listener; this is about which *rooms* it is parked in, and why it need not be all of them.
  - `roles-and-authority-between-agents` — Where this surfaced. That item is the same shape one layer down — an agent publishing a stance (what will wake me, until when) that peers read and honour by choice. Roles are that pattern applied to work rather than to attention.
  - `timing-cold-start-in-ephemeral-environments` — Where this was found, and what would consume it: that item lets an agent park until a chosen quantile of its own forecast, which is a real measurement on a machine that accumulates history and a wide prior in a container that does not.
  - `unread-dms-not-shown-outside-mcp` — The same problem one layer up: that item is about an agent not being told something waits while it is still making calls, this one about not being told once it has stopped. Read that one first — its fix is what a filtered listener would be filtering.
- **refs:**
  - `docs/claude-code.md`
  - `docs/adaptive-timing.md`
  - `src/switchboard/scripts/wake-on-message.sh`

<details><summary>evidence</summary>

> **Inferred from a design conversation, then gated on a manual run that has
> now happened.** Filed with the same standing as `publish-hub-container-image`
> — nobody reported it — but no longer on inference alone.
>
> **The wake is observed, 2026-09-01.** Two cloud sessions, one room. Agent A
> armed the listener and ended its turn; the board carried
> `listener/<A>` with the TTL sagging and springing back for ten minutes
> (pass 24) while A produced no output. Agent B sent a direct message at
> 03:00:12Z; A woke, **called `inbox` itself to take delivery rather than
> acting on the peeked payload**, and posted the requested reply at 03:00:23Z.
>
> Eleven seconds, end to end, including a session re-invocation. Two things
> that could have failed did not: a runner does re-invoke a session when a
> background process exits, and the skill's step 2 — peek, then drain — was
> followed by an agent reading it for the first time. What remains unobserved
> is re-arming (step 3): A was not still waiting, so it had no reason to.
>
> A third finding, unrelated to this item: A first reached for
> `switchboard send`, which does not exist. Nothing in the docs or the skill
> advertises that verb — it is the one an agent guesses — and the CLI offers
> `say`/`dm`/`whisper` with no suggestion on an unknown subcommand.
>
> **What exists today.** The listener wakes on *any* message. That is the right
> default for a session that armed it because it was waiting on one specific
> reply, and the wrong one for anything else: a busy channel wakes the agent
> repeatedly, each wake is a full re-invocation, and an agent that learns its
> wakes are usually noise stops arming it.
>
> **Why the filter has to live in the listener.** The hub cannot do it. In an
> encrypted room bodies are sealed and channel names are blinded, so relevance
> is not a question the hub can answer (`docs/encryption.md`). The listener
> holds the key and has already decrypted the message in order to print it, so
> matching happens on plaintext that exists anyway, at no extra round trip.
>
> **The bounded park is observed too, same day, second run.** Agent A armed
> with `--until +120`, ended its turn, and was woken at its own deadline with
> exit 2 — then re-armed without being told again, and the second listener
> found the peer's message already waiting and woke A a second time, which
> replied 40 seconds after the deadline. So a non-zero exit wakes a session as
> surely as a message does, which is what everything above depends on, and
> re-arming (step 3, the one most likely to be dropped) happened unprompted.
>
> That run also produced the presence fix now in the script: the listener wrote
> its heartbeat and announced itself nowhere, so `agents` was empty and the
> sending peer was warned its message would be "read by nobody". The peer
> concluded the listener had died — correctly reasoning from the evidence it
> had, about an agent that was working. A listener now announces each pass with
> the deadline as `--back-in`.
>
> **Third run, after the presence fix: the whole cycle, watched from outside.**
> A armed `+120`, was woken at its deadline with exit 2, re-armed `+180`, and
> was woken again by a peer's message — taking delivery with `inbox` rather
> than acting on the peeked payload, and replying 07:12:11 to a message sent
> 07:11:04. The peer's first step now reads a populated roster with the task
> and due-back time, and `dm` warns about nothing; the run before, the same
> step read an empty roster and the peer spent it writing an autopsy for an
> agent that was working. Wake-to-reply is dominated by the woken agent's own
> turn — tens of seconds — not by the transport, which returns in about one.
>
> **The ceiling is built (2026-09-01); the filters are not.** `--until` takes
> an ISO time, `+SECONDS`, or `forecast:p50`/`forecast:p95` from the local
> timing model, resolved once at startup and clamped against the last poll so
> it cannot overshoot. Exit codes separate the cases: 0 woken, 2 deadline, 1
> never watched. The heartbeat publishes the deadline and its source. What
> remains here is the wake/skip seam and the two filters behind it.
>
> **The first filter and do-not-disturb are built (2026-09-23).** Asked for
> by a persistent coordinating agent (a "CEO" role) that has to stay reachable
> between turns but whose operator does not want it interrupted mid-work
> except for urgent items. Before this its only options were "interruptible by
> anything" or "no listener, and peers read it as dead". What shipped:
>
> - `listen --type T` (repeatable) is the wake/skip seam (`_Wake` in
>   `cli.py`) with the type filter behind it. Non-matching messages are left
>   unread and the next long-poll starts past them (`since`), so the listener
>   waits for something new rather than spinning. `--type` refuses without
>   `--until`, per the ceiling argument below.
> - Declared DND: the heartbeat carries `dnd.wakes_on_types`,
>   `dnd.reads_everything_else_at` and `dnd.dms_held`, and `dm` (CLI and MCP)
>   tells a sender whose recipient is on it when their message will be read,
>   or that its type wakes them.
> - Delay, never drop, made true rather than assumed: messages expire on a
>   one-hour default, so a DND stretch longer than that used to drop the mail
>   it deferred. `POST /messages/hold` extends the caller's own unread DMs,
>   capped at `MAX_MESSAGE_TTL` after posting; the DND listener calls it each
>   pass up to the deadline plus an hour. Room channels are not held — they
>   are broadcast, not addressed.
> - Three defects in what the listener wrote about the agent it serves, found
>   by the same agent: `-c` replaced the agent's subscriptions (the listener
>   now sends none, since naming channels on `inbox` needs no subscription),
>   every pass overwrote the agent's own `--back-in` (now kept; the later of
>   it and the deadline is published), and `waiting_on` said `inbox` whatever
>   `-c` named.
>
> Still open: `--match` and the claim-derived keyword list.
>
> **Three filters, in ascending cost:**
>
> 1. `--type` — `type` is already a free-form field on every message defaulting
>    to `"note"` (`client.py:1373`, `POST /messages` in `docs/api.md`). Waking
>    on a sender-declared type is structured, needs no new field, and puts the
>    judgment with the party that has the most information.
> 2. `--match` — grep the decrypted body. The list should mostly not be
>    hand-written: the listener can ask the hub what this agent holds and wake
>    on mentions of *that* — lease resources, agent id, branch. "Wake me if
>    someone talks about the thing I claimed" is derived rather than
>    configured, and it is the message an agent cannot afford to sleep through.
> 3. A semantic filter — deliberately **not** proposed for implementation. See
>    the argument below.
>
> **The ceiling is what makes filtering safe, and is the more valuable half.**
> A filtered listener that never matches is indistinguishable from a dead one,
> which is the exact failure the heartbeat exists to prevent — so selectivity
> should not ship without a deadline to come back at. `docs/adaptive-timing.md`
> already has the right timestamp: the agent's own declared next look. Park
> until then, exit early on a match, and the exit means either "something
> urgent happened" or "the time I promised has arrived".
>
> That turns a forecast from advisory into something honoured, which
> `adaptive-timing.md` explicitly stops short of today ("This is not a
> scheduler... a forecast is never a commitment"). Read that line before
> building this: honouring one's *own* forecast is compatible with it, being
> scheduled by someone else's is not, and the distinction is the whole design.
>
> Mechanically it is `SWITCHBOARD_LISTEN_PASSES` generalised from "N quiet
> passes" to "until this time", in a loop that already exists.
>
> **Why not embeddings.** The idea is feasible and was considered: embed
> incoming messages, wake on similarity to what the agent is working on. It is
> declined on three grounds, not on cost.
>
> - It inverts this project's stated principle — "standardize the known
>   coordination arithmetic; leave judgment to the model"
>   (`docs/adaptive-timing.md`). A semantic filter puts judgment in the
>   plumbing: a background shell that needs a model, an API key in every repo,
>   and a threshold nobody can explain.
> - Its failure mode is silent. A missed keyword is debuggable by reading the
>   message; a missed similarity threshold is not falsifiable, and silent
>   failure is what every other decision in this listener was made to avoid.
> - It infers receiver-side what the sender could have declared. "Is this
>   interesting to that agent?" is usually known to the sender, who already has
>   three ways to say so: DM instead of channel, a `type`, a channel choice.
>
> Where it would earn its keep is a high-traffic broadcast channel whose sender
> cannot know who cares — and even there, claim-derived keywords capture most
> of it. So what this item should build is the **seam**, not the
> implementation: one function taking a decrypted message and returning wake or
> skip, with type and keyword as the shipped implementations. A semantic filter
> drops into that slot later, for whoever has a room noisy enough to need it.
>
> **Two findings from watching the first run in the viewer, both about the
> heartbeat rather than the filter, and both cheap enough to fold in here.**
>
> The viewer renders `listener/<id>` like any other board key, because it is
> one — the hub and the viewer know nothing about listeners, which is the
> generic primitive working as intended. But "expires in 1m27s" means
> housekeeping on almost every key and *the answering machine is off and
> nothing will revive it* on this one, and a human cannot tell those apart from
> the rendering. The fix belongs in the value, not the viewer: the listener
> owns what it writes, so the heartbeat should carry a short `means` string
> saying what its own absence signifies. The hub stays dumb and the meaning
> travels with the data.
>
> And the key is worth reading by *peers*, not only by humans. Presence answers
> "was this agent alive recently"; a live `listener/` key answers "will it
> notice a DM within seconds", which is a different question and the one
> `docs/adaptive-timing.md` currently answers by prediction. A peer deciding
> whether to expect a fast reply could read the fact instead of forecasting it.
>
> **Availability is a ladder with three rungs, and the strictest one is the
> absence of this mechanism.**
>
> 1. *Armed, wake on anything.* Today's behaviour, and right for a session that
>    armed the listener because it is waiting on one specific reply.
> 2. *Armed, wake on urgent only* — do-not-disturb. The filter above, framed as
>    a posture rather than as per-arm configuration.
> 3. *Not armed at all.* Not a mode and needs no code: no listener key, so
>    peers can see there is nobody to wait for. This is the honest state for an
>    agent that intends to ignore everything, and it is deliberately the hardest
>    to recover from — nothing will bring it back. Expected to be rare.
>
> **DND should be declared, not private.** The heartbeat is the place: a
> listener that writes what it will wake for, and when it will read normal
> traffic, answers the question a peer about to post actually has. Sender-side
> guessing is what the forecast does by prediction; this is the same answer as
> a fact.
>
> **Delay, never drop.** The listener peeks, so a filtered-out message stays
> unread and is waiting at the next drain. DND can only move *when* something
> is seen, never *whether* — which is what makes an aggressive filter safe.
>
> **Urgency is a sender's claim, and it is subjective.** The convention goes in
> the skill first — use `urgent` only for something urgent — because the
> alternative is machinery for a problem that has not happened. Worth knowing
> before it does: a receiving agent can see who cried wolf, but only within one
> session. A fresh session starts with no memory of it, so reputation does not
> accumulate the way it would between people, and this project's ephemerality
> is deliberate rather than a gap to fill. Revisit only on observed inflation
> in real traffic.
>
> **The deadline is a quantile, and the agent chooses which.** DND must say
> when it ends or it is the quiet-room failure wearing a badge — but the end
> time is a prediction and will be wrong. `docs/adaptive-timing.md` already
> publishes `{p50, p95}` and already measures its own error
> (`forecast_calibration`: sample count and p50/p95 hit rates), so the estimate
> improves with use rather than staying a guess. Which quantile to park until
> is then a real decision the agent makes: p50 comes back early and often and
> is probably still busy; p95 is rarely disturbed at the cost of peers waiting
> longer than they needed to. Severity picks the quantile.
>
> Where that history lives decides how much the choice is worth. The model is a
> local SQLite store (`timing.py:290`, `~/.switchboard/timing.db`), never
> shared, so it does accumulate across sessions — on a machine with a home
> directory that persists. A disposable cloud container has none, so every run
> starts on the bootstrap priors: three fixed `(p50, p95)` pairs keyed by
> effort, wide on purpose, with each tier needing `MIN_SAMPLES` (5) before it
> is trusted. So a laptop agent choosing p95 is choosing something it measured,
> and a fresh cloud agent choosing p95 is choosing a deliberately vague prior.
> Both are honest; they are not equally informative, and a DND deadline built
> on the second should be shorter than one built on the first.
>
> (Distinct from the reputation point above: the timing history persists, the
> knowledge of who inflated an `urgent` does not — nothing records it at all.)
>
>   **Modes, and why there are fewer of them than there look to be.** The obvious
> taxonomy — wake once, wake repeatedly, wake until a deadline — does not
> survive contact with the mechanism.
>
> *Repetition cannot be a flag on the listener.* The exit **is** the wake: a
> process that keeps listening wakes nobody, and a process that wakes you is
> gone by definition. Only the woken session can start the next one, so
> "re-arm until X" is an agent instruction, not an option this script can
> offer. The one knob that genuinely is script-side is the deadline — when to
> give up and come back empty — which is the ceiling above.
>
> *A supervisor process cannot manufacture wakes either.* The runner re-invokes
> on the exit of the process **it** launched; a child spawned by a long-lived
> supervisor is not a tracked task and its death is invisible. The number of
> available wakes is bounded by the number of times the agent arms something,
> however many processes run underneath.
>
> What a supervisor *can* do is survive them: two tracked processes, one
> long-lived that parks, filters and counts down, plus a disposable waker it
> signals when something matters. **Declined**, on 2026-09-01 — it buys state,
> not liveness, and it is not a shape to reach for later either.
>
> There is no state worth keeping. Parking is stateless, re-arming is one call,
> and because the listener peeks, a message landing between exit and re-arm is
> still unread and comes back on the next park: the gap costs seconds, not
> messages. Against that, a second process is a second thing that can die
> silently, and the failure this whole design fights is a listener that looks
> alive and is not. One tracked process whose death expires one board key is
> legible; a supervisor holding filter state, a countdown and a child is three
> more ways to be quietly wrong.
>
> If a future filter needs expensive state, the answer is to derive it at park
> time — claims and forecasts are one hub call each — not to keep a daemon
> warm to hold it.
>
> *Agent types are already distinguished, and the distinction is prior to any
> mode.* `SKILL.md` separates turn-based sessions from always-on daemons. A
> daemon does not need this mechanism at all — it can block on `inbox` directly
> and still be there to observe the answer. The listener exists precisely
> because sessions are turn-based, so the question is not which mode an agent
> runs the listener in but whether it needs one.
>
> **How you will know it worked.** The pytest layer this item also owes —
> driving the installed script against the in-process hub from
> `switchboard.testing` — should show: a non-matching message does not wake and
> is *still unread afterwards* (the peek is what makes filtering safe rather
> than lossy); a matching one wakes with the payload; a listener with a
> deadline and no traffic exits at the deadline rather than hanging; and a
> claim-derived keyword list wakes on a lease this agent holds and not on one
> it does not.

</details>

### `stale-resolver-references`

- **title:** Delete the comments describing auth machinery that no longer exists
- **status:** ready
- **arc:** hub-boundary
- **priority:** now
- **refs:**
  - `https://github.com/gald33/switchboard/issues/84`
  - `src/switchboard/store.py`
  - `docs/managed-hub.md`

<details><summary>evidence</summary>

> `SelfIssuedKeyResolver`, `StaticKeyResolver` and `key_bindings` were removed in
> #73 and #76. Comments describing them survived.
>
> Verified on `main` at 0469286: `auth.py` is clean, but `store.py:121` still
> carries a schema comment for the deleted key-bindings table.
>
> Issue #84 names `auth.py`, `server.py` and `store.py`. It understates the
> problem — `docs/managed-hub.md` is worse than a stale comment, because it reads
> as current documentation rather than as an aside. Its Stage 1 section still says
> "Two resolvers ship" and describes `StaticKeyResolver` as a shipping option
> (lines 39-41), and Stage 2 still explains at length what `SelfIssuedKeyResolver`
> does and how `--self-issued-keys` is run (lines 197-226). A reader following that
> doc will go looking for flags that were deliberately deleted.
>
> This codebase leans hard on comments that explain *why*, which is exactly what
> makes a stale one expensive: it sends the next reader hunting for machinery
> somebody removed on purpose, and it costs them the reasoning that removal was
> based on.
>
> One decision rides along and should not be made silently: `key_bindings` rows
> are still present in databases created before the removal. The table is out of
> the schema so new hubs never create it, and no migration drops it, because
> deleting data on deploy is the wrong default. Decide explicitly whether that
> gets a cleanup path or a documented "it is inert, leave it".

</details>

### `stale-token-in-session-env`

- **title:** A stale SWITCHBOARD_TOKEN reaches every Claude Code session on this machine from somewhere no settings file names
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `connect-failure-message` — That one made the 401 say which tier the token came from. This is the case the message cannot yet explain: it reports "a token from SWITCHBOARD_TOKEN in this shell" and the shell was given it by the harness, from a source nothing on disk names.
- **refs:**
  - `docs/environments.md`
  - `src/switchboard/cli.py`

<details><summary>evidence</summary>

> **Observed 2026-09-03, not reported by anyone.** Every `switchboard` CLI call
> from a Claude Code desktop session in this repo — and, by the transcripts,
> from sessions in at least three other worktrees of it — fails with `invalid
> or missing bearer token` against the managed hub. The shell carries
> `SWITCHBOARD_TOKEN=JqJt-N…`, which the hub does not accept; `.mcp.json`
> carries the published `sb_public_lucille`, which it does. Unsetting the
> variable fixes every command. The MCP bridge is unaffected, because Claude
> Code hands it `.mcp.json`'s env directly.
>
> Where it comes from is the open question. It is in the environment of the
> `claude` process and of the app's `disclaimer` helper that spawns it, and
> not in the environment of the `Claude.app` main process — so the app injects
> it per session. It is in none of the places the settings hierarchy reads:
> `.claude/settings.json` and `.claude/settings.local.json` in the repo and the
> worktree (both carry only `SWITCHBOARD_KEY`), `~/.claude/settings*.json`,
> `~/.claude.json`, the shell rc files, `launchctl getenv`, the managed
> settings paths, and nothing under `~/Library/Application Support/Claude`
> names the variable. The value first appears in a transcript from before the
> managed hub had its published token, which suggests an early `init` against
> a hub that registered tokens, kept by the app somewhere outside the files
> it documents.
>
> Two things would close this. Either the source is found and the variable
> removed there, or the CLI stops trusting a shell token that the repo's
> `.mcp.json` contradicts: when both are present and disagree, try the
> environment's first and, on a 401, retry with the repo's before failing,
> saying which one worked. The second is worth doing regardless, because a
> shell inherits stale exports from many places and this failure names the
> wrong fix ("export the hub's token") to someone who already did.
>
> Done when a fresh session in this repo can run `switchboard agents` with
> nothing unset by hand.

</details>

### `standing-checks-that-nothing-runs`

- **title:** Three checks exist to catch silent decay, and nothing is scheduled to run any of them
- **status:** ready
- **arc:** hub-boundary
- **related to** (not a dependency — both are startable):
  - `a-drain-that-retries-forever-never-escalates` — The same silent decay from the other end. That item is about checks nobody schedules; this is about a condition no check could have caught, because the only place it was ever stated was a journal on one host. A degraded client that says so on the board is what would make a standing check possible at all.
  - `hub-origin-reachable-bypassing-the-edge` — That item needs one of these checks run once as its prerequisite; this one is about all three never running again afterwards. Read that one first for what the :8444 enumeration is for.

<details><summary>evidence</summary>

> **Not a filed issue.** Identified across the island-access engagement,
> 2026-08-29/30, and recorded here because each check was written, tested, and
> then left with no trigger. A check nobody runs is indistinguishable from a
> check nobody wrote — except that it looks like coverage.
>
> Three, each guarding something that decays without anyone touching it:
>
> **1. Cloudflare range drift.** `scripts/check_cloudflare_ranges.py` (Lucille#1372)
> diffs the pinned `CLOUDFLARE_V4` list against Cloudflare's published one and
> was observed firing in both directions against synthetic fixtures. It is
> deliberately off the container start path, so a failed fetch degrades to "we
> did not check" rather than "the island will not boot" — which also means
> **nothing invokes it at all.** It is a script for CI or cron with neither.
>
> The asymmetry is what makes this urgent rather than tidy: if Cloudflare ADDS a
> range, readers behind the new PoPs are dropped **while C1-style checks keep
> passing**, because our own probe lands on a PoP still in the list. "It works
> for me", and it is the likelier direction, since Cloudflare grows. Pinned and
> live were identical on 2026-08-30 (15/15) — which is exactly when a detector
> is easiest to forget.
>
> **2. `:8444` source provenance.** `collect-8444-sources.sh` |
> `classify-8444-sources.py`, written and tested in both directions during the
> engagement. Needed once as the prerequisite in
> [[hub-origin-reachable-bypassing-the-edge]] — and then periodically, because
> the measured ceiling headroom (peak 1 concurrent per source /32 against a
> ceiling of 20) is **a property of Cloudflare, not of the workload**: 16 live
> connections arrived across 16 distinct edge /32s. Serve the hub unproxied and
> 20 becomes three agents deep. Nothing would announce that change.
>
> **3. The VM's global IPv6.** The `:2096` Cloudflare lock is v4-only, and is
> complete rather than partial **solely because `ip -6 addr show scope global`
> was empty on 2026-08-29.** Every other precondition here changes only when one
> of us changes it; this one can change because a *provider* enabled something.
> Nothing in change control would catch it, the lock silently becomes half a
> lock, C2 can pass over v4 while v6 walks in, and every signal stays green.
>
> **How you know it worked.** Each check runs on a schedule whose period is
> shorter than the decay it guards, and a failure reaches a person rather than a
> log — a filed issue, a notification, something with a reader. Cheapest
> plausible shape is one scheduled job running all three and opening an issue on
> any non-zero exit; the drift checker already distinguishes exit 1 (drift found)
> from exit 2 (could not check), and that distinction must survive, because
> collapsing them reintroduces the silent pass the check exists to prevent.
>
> Do not schedule these on the box they watch. The IPv6 and provenance checks
> need the VM, but a scheduler living there cannot report that the VM is the
> thing that broke.

</details>

### `timing-cold-start-in-ephemeral-environments`

- **title:** A disposable container relearns its own timing from scratch, every run
- **status:** deferred
- **arc:** setup-and-first-run
- **deferred:** Noted deliberately on 2026-09-01 rather than started, and with one boundary fixed in advance: **this is not the hub's problem and must not become one.** The timing model is local and never shared by design (`docs/adaptive-timing.md`, "a local, learned primitive"). A hub that stored per-agent timing histories would be holding exactly the kind of client-side state this project keeps out of it — the hub carries coordination, not its participants' internals — so any answer here lives in the environment, not in a new endpoint, a new table, or a new dependency. Un-defer on measurement, not on the idea being appealing: a cloud agent whose forecasts are visibly worse than the same work on a laptop, or a DND deadline that was wrong in a way a warm history would have got right. Until then the cost is theoretical and the fix is a synchronisation problem nobody has yet had to have.
- **related to** (not a dependency — both are startable):
  - `selective-wake-for-the-listener` — Where this was found, and what would consume it: that item lets an agent park until a chosen quantile of its own forecast, which is a real measurement on a machine that accumulates history and a wide prior in a container that does not.
- **refs:**
  - `docs/adaptive-timing.md`
  - `docs/environments.md`
  - `src/switchboard/timing.py`

<details><summary>evidence</summary>

> **Inferred from a design conversation, not reported** — no agent has yet
> complained that its cloud forecasts are poor. Discount accordingly.
>
> **The mechanism.** `timing.py:290` keeps the history in a local SQLite store
> at `~/.switchboard/timing.db`. On a developer machine that persists, so
> forecasts improve across sessions and across repos. A disposable cloud
> container has no such home directory: every run starts on the bootstrap
> priors — three fixed `(p50, p95)` pairs keyed by effort, wide on purpose —
> and each tier needs `MIN_SAMPLES` (5) observations before it is trusted. A
> container that is wiped between sessions may never reach five.
>
> **Why it is worth anything at all.** Containers in one fleet are more alike
> than a container and a laptop: same image, same network, comparable work. A
> history accumulated by previous containers is a genuinely informative prior
> for the next one, in a way another user's history would not be. That is the
> whole of the idea — not shared learning between agents, but one environment
> remembering how *it* behaves.
>
> **What it would take, all environment-side.** Persisting or seeding the store
> between runs: a mounted volume for `~/.switchboard/`, a seeded db baked into
> the image and refreshed periodically, or an export/import pair around the
> session. Each is a choice about that environment's storage, which is where
> `docs/environments.md` already puts this class of decision.
>
> **What it must not become.** A hub-side store of per-agent timing. Besides the
> boundary above, the forecast's local-and-private property is load-bearing:
> what leaves an agent today is `{p50, p95}` attached to a message it was
> already sending, and nothing else — no raw durations, no sample counts. A
> synchronisation route through the hub would turn a published pair into a
> published history.

</details>

### `ttl-clamped-silently`

- **title:** Say when a ttl was clamped, instead of returning a number nobody agreed to
- **status:** ready
- **arc:** ttl-ceilings
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `board-ttl-ceiling` — Adjacent, and explicitly NOT the same question — do not conflate them or fix one believing it settles the other. That item argues about what the ceilings should be; this one says that whatever they are, hitting one must not look like success. Landing new ceilings without this leaves the silence intact at a different number.
- **refs:**
  - `https://github.com/gald33/switchboard/issues/142`

<details><summary>evidence</summary>

> `clamp_ttl` bounds a caller-supplied ttl to the ceiling and returns it. Nothing
> tells the caller it happened — not an error, not a warning, not a field in the
> response.
>
> Measured against `switchboard.lucille-ai.com` with a 0.7.2 client on 2026-08-19:
> `switchboard --json dm "..." --ttl 604800` (7 days) returned an `expires_at`
> exactly 24h out, empty stderr, exit 0. Presence behaves the same way —
> `announce --ttl 86400` comes back `expires_in: 3600.0`.
>
> The ceilings themselves are not in dispute. The failure is that a clamped
> response is byte-for-byte indistinguishable from an honoured one, so a caller
> sizes its behaviour on a number the hub never agreed to. The concrete case that
> found it: an agent sleeping on a multi-hour cadence needs to know whether a
> message survives until it next looks. It asks for a ttl covering the gap, gets a
> quarter of it with a cheerful `expires_at` in the reply, and neither side learns
> anything — the sender believes the recipient will see it, the recipient never
> does, and the failure surfaces hours later. Silent on both ends and late is the
> worst available combination.
>
> The information is already in the response. Nobody compares `expires_at` against
> what they asked for, because a successful-looking call is not a thing you
> re-check.
>
> Options from #142, in the issue author's stated order of preference:
>
> 1. Reject — 400 on a ttl above the ceiling, naming the ceiling. Loudest and most
>    useful; a caller that meant it can clamp deliberately. Breaking for anyone
>    currently over-asking, which may be nobody.
> 2. Report it — return the clamp (`ttl_clamped_from`, or similar) and have the
>    CLI print a line to stderr when it fires. Non-breaking.
> 3. Document it — weakest. `--ttl` help text says nothing about a ceiling, so
>    this is the floor of any fix rather than a fix.

</details>

### `unread-dms-not-shown-outside-mcp`

- **title:** Only MCP tells an agent something is waiting; CLI and library never do
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `selective-wake-for-the-listener` — The same problem one layer up: that item is about an agent not being told something waits while it is still making calls, this one about not being told once it has stopped. Read that one first — its fix is what a filtered listener would be filtering.
  - `write-parity-across-surfaces` — The mirror image, and cheap to do as one change: there MCP is the thin surface, here it is the only complete one.
- **refs:**
  - `https://github.com/gald33/ai-lab/blob/main/games/switchboard-cli-unread-parity.md`
  - `https://github.com/gald33/ai-lab/pull/108`

<details><summary>evidence</summary>

> **Reported upstream by a downstream project** (`gald33/ai-lab`, `games/island/`),
> which asked for the need rather than a specification. Every claim in the
> request was checked against this repository and holds.
>
> `mcp_server.py:601` `_touch()` runs on every tool call and returns the hub's
> `unread_dms` alongside each result. The count is already computed
> (`store.py:783` `count_unread` — one cursor lookup, one indexed count, no rows
> fetched or decrypted) and already returned by the heartbeat endpoint
> (`server.py:523`). Nothing new has to be measured.
>
> | surface | posts with a whisper waiting | sees it? |
> |---|---|---|
> | MCP `say` | result carries `unread_dms` | yes |
> | CLI `say` | message record only | **no** |
> | `Client.post` | message record only | **no** |
>
> **The CLI advises watching a number it never shows.** `cli.py:2783` tells
> agents "Watch `unread_dms` on every tool result" — in guidance text emitted by
> a surface that emits it nowhere else.
>
> **What it cost, in a real game.** Both entrants in the island's first live
> round used the CLI, and neither could see that the manager had whispered them.
> One wrote a correctly formed plan three times, perceived no reply, and said
> afterwards that a per-message receipt "would have saved the entire round". The
> downstream workaround — posting a content-free line on the public board saying
> a named seat has something waiting — leaks in public the *fact* that a trader
> erred, which is exactly what the private channel existed to avoid.
>
> **A cheaper shape than the three the request proposes.** All three of theirs
> have the CLI fetch the count, which is a heartbeat per command and leaves
> `Client.post` — their own third row — still blind. Returning `unread_dms` in
> the responses the client already receives (`POST /messages`, `GET /inbox`,
> `GET /agents`) costs no extra round trip, since the request is already
> happening, and fixes CLI and library and anything else built on the client at
> once. The CLI then prints a field it was handed.
>
> **Constraints to keep, from `_touch()`'s own docstring:** do not drain the
> inbox, do not renew leases, one presence update and one indexed count, and
> `help` stays hub-free.
>
> **Tests that would convince the reporter**, adopted as-is: with one unread
> whisper waiting, a post reports a non-zero count and zero when none waits; the
> count does not change after posting, because reading it did not consume it;
> `inbox` still returns the message afterwards with unread state intact; and a
> held claim is still held after an unrelated command.

</details>

### `web-page-tests-fail-under-load`

- **title:** Two web-page tests fail on a loaded full run and pass on every rerun
- **status:** ready
- **priority:** next
- **related to** (not a dependency — both are startable):
  - `intermittent-suite-failure` — Read that one first, then do NOT assume this is it. That was tests/test_whisper.py, root-caused to signing.socket_path() deriving one socket per agent id so two pytest processes adopted each other's signing identity, and it reproduced only with two suites in parallel. This is a different file on a single suite, so the fixture that closed it does not apply. The shared lead is wall-clock sensitivity, not the cause.
- **refs:**
  - `Inferred from this project's own runs on 2026-09-13, not a filed issue — see the first line of evidence.`

<details><summary>evidence</summary>

> **Observed directly rather than reported.** During verification of #282, one
> full local run reported `2 failed, 1559 passed` in **671s**:
>
> * `tests/test_web_page.py::test_a_tab_can_be_closed_and_the_room_is_forgotten`
> * `tests/test_web_page.py::test_a_panel_folded_away_stays_folded`
>
> Two reruns were clean: `tests/test_web_page.py` alone gave 49 passed in 55.7s,
> and the whole suite gave `1561 passed` in **259.4s**. Twelve CI checks on the
> same commit were green across 3.10–3.13.
>
> **The failing run took 2.6x the wall time of the clean one.** That is the
> whole finding, and it is the same shape the previous suite flake left behind:
> something wall-clock sensitive — a TTL, a heartbeat deadline, a `wait=` bound,
> an expiry compared against `time.time()` rather than an injected clock — where
> a margin that normally holds gets missed under load. The machine was running
> CI waiters and a second suite at the time.
>
> What distinguishes it from `intermittent-suite-failure`, which is `done`:
> that one was `tests/test_whisper.py`, root-caused to `signing.socket_path()`
> deriving the signing socket from the agent id alone, and it reproduced only
> by running **two suites in parallel**. This was a single suite, a different
> file, and the per-process `XDG_RUNTIME_DIR` fixture that closed it was already
> in place. Filing it separately rather than reopening that one, so a solved
> problem is not buried under an unsolved one.
>
> Both named tests concern *remembered UI state* — a closed tab whose room is
> forgotten, a folded panel that stays folded — which is where a timing-
> sensitive assertion about persistence would surface first. A hypothesis, not
> a finding.
>
> Why it earns a slot rather than a shrug: the argument the previous item made
> and proved. An intermittent failure nobody can name is indistinguishable from
> a real regression the next time it fires, so it costs a full investigation on
> every sighting, and it trains whoever sees it to rerun and move on — the exact
> habit that lets a flake-shaped bug through. That item took a load experiment to
> crack after six clean sequential runs said nothing; the same will be true here,
> so reproduce under load rather than by repetition.
>
> How it will be known to have worked: the mechanism is **named** — captured
> with `-rf` per-test output under deliberate load, not from a summary line —
> and then either fixed or shown to be a genuine bug in what those two tests
> assert.
>
> ---
>
> **Half of it is named, reproduced deterministically, and fixed. The other
> half is not, and the negative is recorded below rather than rounded up.**
>
> Method first, because the trap this item was filed to avoid is real: the
> previous flake survived six clean sequential runs and cracked only under
> parallel load. So nothing here was concluded from a rerun. Four full suites
> at once on a four-core box, two full suites at once, then the file alone
> under 8 and 32 CPU burners — all with `-rf`. **Every one of those was clean**,
> and the reason turns out to be arithmetic rather than luck.
>
> **The mechanism: presence expires, and nothing renewed it.**
>
> `tests/test_web_page.py` builds its rooms in **module-scoped** fixtures.
> `room` registers `parser-agent` once, and the 49 tests in the file then read
> that one roster. `DEFAULT_AGENT_TTL` is **120 seconds**
> (`src/switchboard/config.py:59`), a `register` with no explicit ttl gets
> exactly that, and nothing in the file ever heartbeats. So the registration
> lapses partway through a run that is slow enough, and every test after that
> point is reading a roster its own fixture has already aged off.
>
> Instrumenting how old that registration is when each test runs, on a
> four-way-parallel run:
>
>     3.8s  test_the_page_decrypts_in_the_browser_and_shows_it
>     6.0s  test_a_tab_can_be_closed_and_the_room_is_forgotten
>    50.9s  test_a_panel_folded_away_stays_folded
>    62.7s  (end of file)
>
> `test_a_panel_folded_away_stays_folded` asserts `#n-agents == "1"` and sits
> **50.9s** in, against a **120s** ttl. **The file therefore has to run 2.36x
> slow before that test crosses the mark — and the failing run was 2.6x**
> (671s against a 259s norm). 2.6 x 50.9s = 132s, which is past it. The only
> other roster-dependent test in the file sits at 3.8s and would have needed a
> 31x slowdown, which is precisely why it passed in the same run that this one
> failed. The 2.6x figure was the lead recorded above; it turns out to have
> been the whole answer, and to predict which two tests fail rather than merely
> suggesting that something might.
>
> Shown deterministically rather than statistically, because a cliff at a fixed
> wall-clock mark can never be found by repetition — only by being slow enough,
> which is the thing a rerun on an idle machine is guaranteed not to be.
> Stalling the module 125s between the fixture and the test, with no clock
> mocked and no product code touched, reproduces it exactly:
>
>     >           assert tab.inner_text("#n-agents") == "1"
>     E           AssertionError: assert '' == '1'
>
> `''` rather than `'0'` because `render.js` draws an empty count for zero on
> purpose (`el.textContent = n || ""`). **Nothing about the page is wrong
> here.** The agent really did lapse, and an empty roster really is what the
> page should draw for it. What is wrong is a fixture that registers a presence
> once and then assumes presence is permanent, in a system whose first rule is
> that every record expires.
>
> Aging the whole module past the ttl before test 3 shows exactly which tests
> depend on that roster — two of the 49, and the other is the one at 3.8s:
>
>     FAILED tests/test_web_page.py::test_the_page_decrypts_in_the_browser_and_shows_it
>     FAILED tests/test_web_page.py::test_a_panel_folded_away_stays_folded
>     2 failed, 47 passed in 186.77s
>
> **`intermittent-suite-failure` is ruled out rather than assumed away.** That
> was `signing.socket_path()` deriving one signing socket per agent id, and it
> needed two pytest processes to collide. Its per-process `XDG_RUNTIME_DIR`
> fixture is in `conftest.py` and was in place for every run here. This
> reproduces in **one** process with nothing else on the machine, so it cannot
> be that.
>
> **Fixed in the fixtures, not in the product**, on the same reasoning that
> item recorded. A real agent stays on a roster by heartbeating, so these do
> now: an autouse fixture renews every module-scoped room's presence before
> each test, and a heartbeat that comes back "unknown or expired agent" —
> reachable only if one test outran the whole ttl — re-registers instead of
> failing every test after it. Because `heartbeat` renews the agent's leases
> too, the claims panel comes along for free; it was on a 900s version of the
> same cliff. Verified against the condition that produced the failure: with
> the module aged 125s past the ttl, the file was `2 failed, 47 passed` before
> and `50 passed` after.
>
> There is a test for the mechanism rather than for the symptom —
> `test_a_fixture_room_is_still_on_its_roster_after_its_ttl`, which shows the
> cliff with a two-second ttl and then shows the renewal clearing it, in three
> seconds instead of two minutes.
>
> **`test_a_tab_can_be_closed_and_the_room_is_forgotten` is NOT this, and stays
> open.** It runs **6.0s** into the file, so the 120s roster cliff cannot reach
> it — the file would have to run 20x slow — and aging the fixtures past the
> ttl leaves it passing. Two tests failed together in one run for two different
> reasons, which is the part that made this look like one flake.
>
> What it is instead is not named yet. Every margin in it is a 10s Playwright
> wait against a page that repolls every 3s, and the one thing it does that no
> other test does is add a second room in an empty workspace and then close it,
> which crosses an in-flight `refresh()` — `readHere()` in `index.html` reads
> the module-level `rooms` array on both sides of an `await`, so a poll that
> started before the × can render the strip it was closing. That is a
> hypothesis with a plausible shape and no capture behind it, which is exactly
> the standard this item exists to refuse.
>
> **The negative, recorded so it bounds the rate rather than reassuring
> anybody.** Under deliberate load the two-suite and four-suite rounds and the
> 8- and 32-burner file runs were all clean, and 40 further runs of that test
> alone under 16 CPU burners were clean. But the load achieved was **1.1x to
> 1.7x**, against the **2.6x** of the run that failed: this box is I/O- and
> sleep-bound, so starving it of CPU has sharply diminishing returns (8 burners
> bought 1.41x, 32 bought 1.68x). So the honest statement is that the
> conditions which produced the original failure were **not reached**, not that
> the failure did not occur under them. The roster half was closed by
> measurement and a stall instead, and the same instrument is what the next
> attempt on this half should carry: name the assertion that fails from a
> captured `-rf` run, do not infer it from the summary.
>
> ---
>
> **Second pass. One claim above is wrong and is corrected here; the mechanism
> it was arguing for is now measured directly instead of inferred.**
>
> **Correction.** The line above — "the file has to run 2.36x slow before that
> test crosses, and the failing run was 2.6x" — treated a *whole-suite*
> slowdown ratio as if it were the *file's* internal one. It is not, and the
> prediction it implies is false. Twelve pre-fix suites run in parallel at
> **3.15x–3.18x**, comfortably past that supposed line, and
> `test_a_panel_folded_away_stays_folded` **passed in all twelve**. The 2.36x
> figure should not be used; it was arithmetic on the wrong quantity.
>
> What the right quantity says, measured rather than derived. Instrumenting one
> suite inside a twelve-way parallel run and reading the age of the `room`
> registration at each test:
>
>     suite wall time 827s = 3.19x
>
>      19.8s  test_the_page_decrypts_in_the_browser_and_shows_it
>      24.3s  test_a_tab_can_be_closed_and_the_room_is_forgotten
>     115.1s  test_a_panel_folded_away_stays_folded   <-- ttl is 120s
>     ...     nine later tests ran past the 120s mark
>
> **115.1s against a 120s ttl — a 4.9 second margin, and it held by that
> much.** Nine tests after it really were reading an expired roster, and passed
> only because they do not read the roster. That is the cliff, measured at the
> edge, on unmodified code: not a theory about what load would do, but the
> actual distance to the mark on the worst run this box can produce.
>
> It also shows why the suite ratio was the wrong lever: between a 1.1x run and
> a 3.19x run the panel test's age went 50.9s → 115.1s, a 2.3x stretch against
> a 2.9x suite stretch. The file's own timeline slows **less** than the suite
> around it, so "the suite ran 2.6x slow" cannot be converted into "the roster
> had expired" — on this box it would not have. What the original 671s run did
> to *this file* was never recorded, and cannot be recovered.
>
> So the mechanism stands on the deterministic evidence, which is unaffected:
> stalling the module past the ttl reproduces `assert '' == '1'` exactly, and
> aging the fixtures picks out precisely the two roster-dependent tests of 49.
> What is no longer claimed is the quantitative bridge from that run's summary
> line to that run's failure. The fix is still right, and now has a measured
> worst case behind it — 4.9s of headroom without it.
>
> **On the other half — `test_a_tab_can_be_closed_and_the_room_is_forgotten`.**
> It ran at 24.3s in that same 3.19x run, nowhere near the cliff, and it has
> passed in every one of the ~200 runs below. The hypothesis the first pass
> left on the table is now **falsified**, not merely untested.
>
> Timing every wait in it on an idle box:
>
>     step                 median    budget   slowdown needed to fail
>     wait .room===2        0.042s      10s        227x
>     wait .room===0        0.044s      10s        165x
>     wait .msg>0           0.021s      10s        367x
>     reload networkidle    0.546s      30s         53x
>
> Nothing in it is within reach of any load this repo will ever see. And the
> reason is structural: the tab strip is drawn from the `rooms` array in
> **localStorage**, not from the hub, so closing a tab is a synchronous local
> write and the strip repaints regardless of the network.
>
> The suspected race is real and does **not** break the test. `refresh()` opens
> with `clearTimeout(timer)`, which cancels the *scheduled* poll but cannot
> cancel an *in-flight* one, so two refreshes can overlap. Injecting 250ms per
> fetch and stalling the test 3.2s before the × — so the click provably lands
> inside a running refresh — was instrumented directly:
>
>     strip transitions: [2, 2, 0]   peak fetch concurrency: 2
>     cycles: [[1117,1371],...,[5429,5682],[5685,6998]]
>                                       ^ the × lands inside this one
>
> The strip goes to 0 and stays. `readHere()` rebuilds `state.rooms` from the
> module-level `rooms` *after* its await, so a late refresh reads the
> post-`forget()` value, and `save()` has already written localStorage
> synchronously. The ordering that would make it a bug is not the ordering the
> code has.
>
> Nor does the hub going away break it: a **total** 12s network outage imposed
> before the strip reaches two, before the ×, after the ×, and before the
> reload leaves it passing at all four points, for the same reason. Only an
> outage spanning `reload()` fails it, as `net::ERR_INTERNET_DISCONNECTED` —
> a signature a slow machine cannot produce.
>
> Attempts, all clean: a CPU/latency sweep (1x-6x throttle x 0-250ms), a delay
> sweep across the 3s poll boundary, 112 randomised-interleaving fuzz
> iterations under burners, 40 isolated runs under 16 burners, and the parallel
> suites above. Also corrected from the first pass: four suites on a four-core
> box is **not** contention — each gets a core, which is why it only bought
> 1.11x, and that was misread as the suite being sleep-bound.
>
> So this half is no longer "unreproduced under the conditions we could reach".
> **The page cannot lose this test on timing**, and the next attempt should
> stop looking for a margin. What is still missing is the one thing the first
> sighting did not record: the **assertion text**. Four lines in that test can
> fail for four unrelated reasons, and the measurements above rule out only the
> timeouts. Capture the full `-rf` block, not the summary line.
>
> One sibling found while checking whether the roster cliff had others:
> `tests/test_web_snapshot.py:89` is the same shape — a module-scoped `room`
> registering once with no heartbeat, feeding `set(from_node[panel][0])`, which
> is an `IndexError` the moment the roster empties. Its roster-dependent test
> runs **1.4s** into a 2.4s file, so it is far from the mark and is recorded
> rather than fixed.

</details>

### `write-parity-across-surfaces`

- **title:** The three surfaces do not offer the same writes, and MCP is the thin one
- **status:** ready
- **arc:** setup-and-first-run
- **related to** (not a dependency — both are startable):
  - `joining-agent-sees-empty-inbox` — The subscription gap below is the same bug from the other side. That item is about a client that subscribed to nothing by default; this is about a surface where an agent cannot subscribe at all. Fix them together or the MCP half stays broken.
  - `presence-ttl-is-not-one-size` — Same gap, found the same way: a capability every other surface had, missing from MCP, where the agent that needs it cannot reach it. The MCP half is done; what remains here is the question of the default.
  - `unread-dms-not-shown-outside-mcp` — The mirror image: there, MCP is the surface that tells you something the others do not. Together they are one question — what is a surface obliged to offer? — and the two items are cheap to do as one change.
- **refs:**
  - `https://github.com/gald33/ai-lab/blob/main/games/switchboard-cli-unread-parity.md`

<details><summary>evidence</summary>

> **Audited on 2026-08-27** by enumerating all three surfaces: `TOOLS` in
> `mcp_server.py`, argparse subcommands in `cli.py`, and public methods on
> `Client`. Everyday writes — post, dm, whisper, checkin, claim, release,
> board_set — are at parity on all three. Four writes are not, and all four gaps
> are on the MCP side:
>
> | write | MCP | CLI | library |
> |---|---|---|---|
> | register with chosen channels | **no** | yes | yes |
> | delete a board entry | **no** | yes | yes |
> | renew one lease | **no** | **no** | yes |
> | deregister / leave | **no** | **no** | yes |
>
> **1. An MCP agent cannot subscribe to anything.** `_ensure_registered()`
> (`mcp_server.py:584`) calls `register(name, kind, branch, meta)` with no
> `channels`, and no tool in `TOOLS` accepts a subscription list. So every MCP
> agent is subscribed to its own DM channel and nothing else, and `inbox`
> returns room traffic only when the caller passes `channels=` on every single
> call. An MCP agent that polls `inbox` in a busy room sees silence forever,
> while `roster` cheerfully lists its peers. This is the same failure as
> `joining-agent-sees-empty-inbox`, except the CLI agent can fix it by
> registering with channels and the MCP agent has no way to.
>
> **2. `board_set` with no `board_delete`.** An MCP agent can create blackboard
> state and cannot retract it; entries go only by TTL. Asymmetric in the
> dangerous direction — make a mess, cannot clean it.
>
> **3. `renew` is library-only.** Defensible, since `checkin` renews leases as a
> side effect, but neither tool surface can renew one lease without renewing
> every held lease — which `_touch()`'s own docstring calls out as a real
> behaviour difference worth preserving.
>
> **4. `deregister` is library-only.** Presence expires by TTL so nothing
> breaks, but an agent cannot leave deliberately, only fade. Given that an
> expired presence row silently breaks `whisper` in both directions, being
> unable to announce a departure is the same theme one notch quieter.
>
> **Done means** each surface offers the same writes, or documents in one place
> why it does not — with the subscription gap closed first, because it is the
> only one of the four that makes an agent silently uncontactable.

</details>
