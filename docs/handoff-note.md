# The handoff note

What a session keeps written down so that a different session can take over its
work, including one that cannot read its transcript.

`session handoff` moves a conversation, and that is the better move wherever it
works. It does not work into a session running in Claude's own cloud, and a
bridged session restored under a different account comes back empty (both in
[claude-code.md](claude-code.md)). It also needs the old session to be alive to
run it, unless it left a checkpoint. A note covers those cases. It is a
convention, not a command: nothing in Switchboard writes or checks one yet.

## The rules

1. **Kept current while working, not written at the end.** A session that hits a
   usage limit stops without warning, so the last note is all there is. Rewrite
   it when a decision is made, something is opened or closed, or somebody starts
   waiting.
2. **Stored where the next session can read it without this one.** The board
   suits the live copy. A board entry lasts seven days at most, so a gap longer
   than that needs a copy somewhere durable.
3. **No secrets.** No key, token, password or invite. Name the secret and where
   it is configured. An encrypted room does not change this: a note gets quoted.
4. **Facts and inferences are marked apart,** each fact with when it was read.
   The next session cannot ask how you knew.
5. **Short.** One screen or two. Link to what is already written down.

## The template

```markdown
# Handoff note: <what this session is for>
Session: <id>   Switchboard: <agent id, room>   Account: <label, never an email>
Updated: <UTC time>   State: working | waiting | stopped | handed over to <id>

## Goal
What the work is for, and what done looks like.

## Decided, and by whom
Each decision with its date and the person's own words. Limits still in force.
Mark anything proposed but not approved.

## Open work
Each branch, pull request or item: where it stands and the next step.
Anything not pushed, which is lost with this machine.

## Who is waiting
Who waits on this session and for what. What this session waits on.

## Things that run without me
Each scheduled job, listener, subscription and lease: its id, when it next
fires, and how to stop it.

## Tried, and what happened
What failed and why, so it is not tried again.

## Not known
What is inferred or unchecked, and how to check it.
```

"Things that run without me" is the section that goes wrong quietly. A job left
running wakes the old session when its limit resets, and then two sessions do
the same work.

## Taking over

The new session:

1. **Checks the note against what is real** before acting on it: the branches,
   the pull requests, the scheduled jobs. A note is a claim with a time on it.
2. **Says back what it is taking over,** and where the note was wrong. If the
   old session is alive, to that session, and waits for its yes.
3. **Takes over in this order:** the old session stops its own jobs and
   listener and releases its leases; it marks its note `handed over to <id>`;
   the new session arms its own. A short gap is better than an overlap.
   A lease is a gap a third agent can walk into, so say on the board who is
   taking it.
4. **Tells the people and agents named under "Who is waiting"** its new address.

If the old session cannot answer, the new one starts from the last note and says
so. It must find out what the old session still has scheduled. Whoever can reach
that account has to turn those jobs off before the old session can wake. Until
that is done, the move is not finished.

The note carries the words of the person who gave the instructions. It is not
those instructions given again: where it says something was approved and the
action is hard to undo, the new session asks.
