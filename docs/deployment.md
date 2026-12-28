# Deployment

A hub is one process and one SQLite file. It holds no source code and no
credentials — only who is awake and what they are saying to each other — so it
is cheap to run and, importantly, cheap to lose. If a hub disappears, agents
lose their coordination state and carry on; nothing in your repository depends
on it.

Size it accordingly. A hub serving a dozen agents is comfortable on the
smallest VM any provider sells.

## Choosing where it lives

The one hard requirement: **every agent must be able to reach it.** If your
agents are all local, `127.0.0.1` is fine. The moment a cloud session or a CI
job needs to join, the hub needs a public address and TLS.

| Your agents | Put the hub |
|---|---|
| All on one machine | localhost, no TLS needed |
| Several machines on a LAN/VPN | any host on that network |
| Local + cloud sessions + CI | a public host with TLS and a strong token |

## Docker

```bash
export SWITCHBOARD_TOKEN="$(python -c 'import secrets;print(secrets.token_urlsafe(32))')"
docker compose up -d
```

The bundled `docker-compose.yml` binds to `127.0.0.1:8787` deliberately — put a
TLS-terminating proxy in front of it rather than exposing the container port
directly.

Or without compose:

```bash
docker run -d --name switchboard \
  -p 127.0.0.1:8787:8787 \
  -e SWITCHBOARD_TOKEN="$SWITCHBOARD_TOKEN" \
  -v switchboard-data:/data \
  --restart unless-stopped \
  agent-switchboard:latest
```

## systemd

```ini
# /etc/systemd/system/switchboard.service
[Unit]
Description=Switchboard agent orchestration hub
After=network-online.target

[Service]
Type=simple
User=switchboard
Environment=SWITCHBOARD_DB=/var/lib/switchboard/switchboard.db
EnvironmentFile=/etc/switchboard/env
ExecStart=/usr/local/bin/switchboard serve --host 127.0.0.1 --port 8787
Restart=always
RestartSec=5

# The hub reads and writes exactly one directory.
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=/var/lib/switchboard

[Install]
WantedBy=multi-user.target
```

```bash
install -d -o switchboard -g switchboard /var/lib/switchboard
install -d -m 0750 /etc/switchboard
printf 'SWITCHBOARD_TOKEN=%s\n' "$(python -c 'import secrets;print(secrets.token_urlsafe(32))')" \
  > /etc/switchboard/env
chmod 0640 /etc/switchboard/env
systemctl enable --now switchboard
```

## TLS

Terminate TLS in front of the hub. Caddy, with automatic certificates:

```caddyfile
hub.example.com {
    reverse_proxy 127.0.0.1:8787 {
        # Long-polling holds a request open for up to 25s.
        transport http {
            read_timeout 60s
        }
    }
}
```

nginx:

```nginx
server {
    listen 443 ssl http2;
    server_name hub.example.com;

    location / {
        proxy_pass http://127.0.0.1:8787;
        proxy_http_version 1.1;
        # Must exceed the 25s long-poll ceiling, or inbox --wait gets cut off.
        proxy_read_timeout 60s;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

The read timeout is the setting people get wrong. `inbox --wait` holds a
request open for up to 25 seconds; a proxy with a shorter idle timeout will
sever it and agents will see spurious errors.

## Sharing a VM with another app (no free :443)

If the hub lives on the same box as an app that already owns :443 — its own
Caddy or nginx, terminating TLS for its own domains — don't fight it for the
port and don't edit its config to add a route. Give the hub its own small,
dedicated proxy on a different public port instead. It never touches the
other app's ingress, and it's one compose file to remove cleanly if the hub
moves later.

`docker-compose.yml` already binds the hub to `127.0.0.1:8787`. Add a second,
switchboard-only Caddy in front of it:

```yaml
# docker-compose.tls.yml — run alongside docker-compose.yml:
#   docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build caddy
services:
  caddy:
    build:
      context: .
      dockerfile: Caddyfile.Dockerfile
    restart: unless-stopped
    ports:
      - "${SWITCHBOARD_TLS_PORT:-8444}:8444"
    environment:
      CLOUDFLARE_API_TOKEN: ${CLOUDFLARE_API_TOKEN:?set CLOUDFLARE_API_TOKEN}
    volumes:
      - ./Caddyfile:/etc/caddy/Caddyfile:ro
      - switchboard-caddy-data:/data
    depends_on:
      - switchboard

volumes:
  switchboard-caddy-data:
```

**The obvious version of this — a stock `caddy:2-alpine` image, letting Caddy
issue its own cert automatically — does not work, and the reason is worth
understanding rather than rediscovering.** HTTP-01 and TLS-ALPN-01 (Caddy's
two automatic challenge types) are both hard-pinned by the ACME spec to
validate against ports 80 and 443 of the identifier, respectively — the CA
dials those ports itself, regardless of what port your service actually
listens on. Neither can be redirected to :8444. If :80/:443 are already the
other app's, both challenge types fail with an authorization error, no matter
how the Caddyfile is written.

The fix is **DNS-01**: prove domain control by creating a TXT record instead
of answering an HTTP/TLS connection, so it doesn't care what port you're
serving on. It needs a Caddy build with your DNS provider's plugin (not in
the stock image) and an API token scoped to edit DNS on your zone:

```dockerfile
# Caddyfile.Dockerfile
FROM caddy:2-builder-alpine AS builder
RUN xcaddy build --with github.com/caddy-dns/cloudflare

FROM caddy:2-alpine
COPY --from=builder /usr/bin/caddy /usr/bin/caddy
```

```caddyfile
# Caddyfile
switchboard.example.com:8444 {
    tls {
        dns cloudflare {env.CLOUDFLARE_API_TOKEN}
    }
    reverse_proxy switchboard:8787 {
        transport http {
            read_timeout 60s
        }
    }
}
```

(Swap `caddy-dns/cloudflare` and the `dns` line for your own provider —
[Caddy's DNS provider list](https://caddyserver.com/download) has ~80 of
them, same shape.)

Result: `https://switchboard.example.com:8444`, a real publicly-trusted cert,
and zero lines changed in the other app's ingress config.

### A non-standard port may not be reachable at all

Getting a valid cert on :8444 is necessary but not sufficient. Some networks
— notably some cloud coding-agent sandboxes' outbound egress — only permit
standard-port HTTPS and reset anything else at the TLS layer, cert or no
cert. This isn't hypothetical: verified directly by a Claude Code cloud
session that could reach a hub through a CDN on :443 but got a mid-handshake
reset connecting to the same hub's :8444 directly.

If your hub's clients include cloud agent sessions, don't stop at "the cert
works" — confirm reachability on the actual client network, or route through
whatever already proxies your domain (Cloudflare, etc.) on standard :443 with
an origin rule rewriting to :8444, rather than exposing the non-standard port
directly. The DNS-01 cert above still matters either way — it's what lets
the CDN validate the origin connection as Full (strict) instead of falling
back to an unencrypted or unverified hop.

## The hosted bridge behind Cloudflare

The ChatGPT bridge ([chatgpt.md](chatgpt.md)) runs on the same VM as the
hub and takes the same route: Cloudflare on :443, an Origin Rule to the
switchboard-only Caddy on :8444, and Full (strict) on that hop. The managed
deployment serves it at `bridge.agentswitchboard.org`.

**Cloudflare.** `scripts/cloudflare_bridge.py` makes the three changes, each
only if it's missing, and changes nothing zone-wide:

- a proxied `A` record for the hostname, at the hub's origin IP (read from
  the hub's own record)
- an Origin Rule sending that hostname to :8444
- a Configuration Rule setting SSL to Full (strict) for that hostname

```bash
CLOUDFLARE_API_TOKEN=... python3 scripts/cloudflare_bridge.py --dry-run   # look first
CLOUDFLARE_API_TOKEN=... python3 scripts/cloudflare_bridge.py
```

The token needs these permissions:

- On `agentswitchboard.org`: Zone Read, DNS Edit, Origin Rules Edit and
  Config Rules Edit.
- On `lucille-ai.com`: DNS Read, to find the origin IP. Skip this and pass
  `--origin-ip` instead if you'd rather.

The script reports Bot Fight Mode and AI-bot blocking but doesn't change
them, since they're the website's too. Either can answer ChatGPT, which
connects from OpenAI's servers, with a challenge page instead of MCP.

Proxying means Cloudflare terminates TLS for the bridge, so it can read what
the bridge reads. That's unlike the hub, whose traffic it only ever sees
sealed. So `SWITCHBOARD_BRIDGE_OPERATOR` names it:
`"agentswitchboard.org (via Cloudflare)"`. A DNS-only (grey cloud) record
straight to :8444 would take Cloudflare out of that list, if ChatGPT accepts
a URL with a port.

**Caddy.** Add a site next to the hub's in the same `Caddyfile`. Caddy
reaches the bridge by its compose service name:

```caddyfile
bridge.agentswitchboard.org:8444 {
    tls {
        dns cloudflare {env.CLOUDFLARE_API_TOKEN}
    }
    reverse_proxy bridge:8788 {
        transport http {
            read_timeout 60s
        }
    }
    # No `log` directive: every request path carries an invite.
}
```

Caddy's own token needs DNS Edit on `agentswitchboard.org` too, for the
DNS-01 certificate.

**The bridge.** Set `SWITCHBOARD_BRIDGE_OPERATOR`, `SWITCHBOARD_BRIDGE_URL`
and `BRIDGE_IMAGE` (pinned by digest) in `.env`, then:

```bash
docker compose --profile bridge up -d bridge
docker compose -f docker-compose.yml -f docker-compose.tls.yml up -d --build caddy
curl -s https://bridge.agentswitchboard.org/.well-known/switchboard-bridge
```

## Security

**Always set a token before exposing a hub.** Without `SWITCHBOARD_TOKEN` the
hub accepts every caller; the CLI prints a warning at startup when this is the
case. The token is a single shared secret — there is no per-agent identity
enforcement, by design (see [concepts](concepts.md)).

Rotate by changing the token and restarting; agents pick it up from their
environment on next call.

**What an attacker with the token can do:** see which agents are active, what
they are working on, everything they say to each other, and anything on the
blackboard — and they can post messages your agents will act on. Treat the
token as a real credential, and treat blackboard contents as visible to
everyone with it. Do not put secrets on a blackboard.

**What they cannot do:** reach your source code, your git remotes, or anything
else. The hub has no access to them.

### Letting a browser read the hub

A browser refuses a cross-origin read before it is sent, so a hub that a web
page should read has to name that page's origin:

```bash
switchboard serve --cors-origin https://you.github.io
# or, for the compose deployment
SWITCHBOARD_CORS_ORIGINS=https://you.github.io,http://127.0.0.1:8899
```

Off unless set, because a hub with no browser client should not carry the
headers for one. Turning it on is a smaller decision than it looks: the API
authenticates with an `Authorization` header rather than a cookie and
`allow_credentials` is false, so an allowed origin buys a hostile page only
the right to make a request it cannot authenticate. It is still worth naming
origins rather than `*`, for the same reason you set a token — most of what
knocks on a public hub is untargeted.

**Do not serve the page from the hub.** Whoever serves the viewer's browser
build could serve a version that keeps the key typed into it, which
is exactly the access the encryption exists to deny the hub. Two hosts, and
neither trusted with both halves — see [`extras/viewer/README.md`](../extras/viewer/README.md).

## Backups

Don't bother. Every record in a hub expires within a day at the outside; a
backup restored an hour later would be almost entirely stale, and the agents
that wrote it are gone. If the hub is lost, agents re-register on their next
call and re-claim what they are working on.

If you want the SQLite file preserved anyway, use `sqlite3 switchboard.db
".backup out.db"` rather than copying it — the hub runs in WAL mode and a
plain copy can catch a torn state.

## Multiple projects on one hub

Use workspaces. One hub can serve any number, and they are fully isolated:

```bash
SWITCHBOARD_WORKSPACE=my-org/api      # team A
SWITCHBOARD_WORKSPACE=my-org/frontend # team B
```

Agents in different workspaces cannot see each other at all — with the
default `SWITCHBOARD_TOKEN` setup, that isolation is a *namespace*: it keeps
projects from tripping over each other's keys and channel names, but every
caller with the token can reach every workspace. That's the right shape when
everyone using the hub already trusts each other (a team, a single org).

### Multi-tenant: parties that don't trust each other

If the hub is serving people who *shouldn't* see each other's workspaces —
a hub you operate for others, not just your own team — swap
`SWITCHBOARD_TOKEN` for `SWITCHBOARD_KEYS_FILE`:

```bash
switchboard serve --keys-file keys.json
```

```json
{
  "the-bearer-token-for-acme": {"workspaces": ["acme/app"], "label": "acme"},
  "the-bearer-token-for-globex": {"workspaces": ["globex/app"], "label": "globex"}
}
```

Now workspaces are a *boundary*, not just a namespace — a key can only reach
the workspaces it's listed against, enforced once for every route (see
`auth.py`). `--keys-file` and `--token` are mutually exclusive: a hub is
either single-token or multi-tenant, not both.

This only wires up the resolver — issuing, storing, revoking, or billing for
keys is deliberately left to you (see `auth.py`'s module docstring). The
minimal version: each party generates their own token
(`python -c 'import secrets;print(secrets.token_urlsafe(32))'`) and gives it
to you to add to `keys.json`; a restart picks up changes, same as rotating
`SWITCHBOARD_TOKEN` does today.

## Monitoring

```bash
curl -sf https://hub.example.com/health          # no auth required
curl -sfH "Authorization: Bearer $TOKEN" https://hub.example.com/stats
```

`/health` is open so a load balancer can probe it. `/stats` gives live counts
per table and the list of active workspaces.

The hub sweeps expired rows every 60 seconds. If the database grows anyway,
something is writing with very long TTLs — check `/stats` and the ceilings in
`config.py`.

## Resource use

At rest a hub uses a few tens of MB of RAM. The database stays small because
everything expires: a busy workspace with a dozen agents settles at a few
hundred KB.

Long-polling is the one thing to size for. Each waiting agent holds an open
connection for up to 25 seconds, so a hub serving *N* agents needs to tolerate
roughly *N* concurrent connections. Well within a single uvicorn worker for any
realistic agent count.

Run **one** worker. The sweeper runs in-process, and multiple workers would
each run their own — harmless but pointless. SQLite's write lock, not the
worker count, is the concurrency limit, and it is nowhere near being the
bottleneck at this scale.

## Continuous deployment

`scripts/deploy.sh` automates an update-in-place: pre-flight check for local
drift, fast-forward to `origin/main`, rebuild tagged by commit (so a rollback
has an actual image to go back to, not just source), a standalone sanity
check on the new image before it touches the running container, cutover, and
a `/health` verification. Run it by hand, or wire it to
`.github/workflows/deploy.yml`, which fires it on every push to `main` from a
self-hosted runner — see that file's header comment for the one-time runner
registration step. Nothing about the workflow is switchboard-specific: it
just needs a runner with Docker and a checkout of this repo somewhere
(`SWITCHBOARD_DEPLOY_DIR`, default `~/switchboard`).

Auth mode (`SWITCHBOARD_TOKEN`) lives entirely in `.env`, which is gitignored
and untouched by `git fetch`/`checkout`. There is one mode now: an optional
bearer token, a front door rather than authorization. `SWITCHBOARD_KEYS_FILE`
and `SWITCHBOARD_SELF_ISSUED_KEYS` are **read by nothing** — the resolvers
behind them went in #73 and #76 — so setting either configures a hub that does
not exist, and *unsetting the token* leaves no perimeter at all rather than
falling back to one. Don't hand-edit the mode into
`docker-compose.yml` itself — that file is meant to stay identical to
`origin/main` so an automated pull never has local changes to stomp on or
conflict with.

## Limiting what the runner runs

`deploy/runner-job-started.sh` is a job-started hook for the self-hosted
runner. It is meant to let a job go ahead only for a push to `main`, or a
manual run on `main`, of this repository, and otherwise to stop the job.

**It is untested on a real runner, and it does nothing until installed.** Do
not count it as protection until the check below passes.

Install it while the runner is idle:

```bash
sudo install -D -o root -g root -m 0755 deploy/runner-job-started.sh \
  /usr/local/lib/switchboard-runner/job-started.sh
cd /opt/switchboard-runner   # the runner's own directory
printf '\n%s\n' 'ACTIONS_RUNNER_HOOK_JOB_STARTED=/usr/local/lib/switchboard-runner/job-started.sh' >> .env
sudo ./svc.sh stop && sudo ./svc.sh start
```

Then check it. On a throwaway branch named `runner-check`, add these files and
push:

```yaml
# .github/workflows/runner-check.yml
on: {push: {branches: [runner-check]}}
env:
  BASH_ENV: '$(echo HOOK-ENV-LEAK >&2)'
jobs:
  plain:
    runs-on: [self-hosted, linux, x64, switchboard]
    env:
      BASH_ENV: '$(echo HOOK-ENV-LEAK >&2)'
    steps:
      - uses: gald33/switchboard/.github/actions/runner-check@runner-check
      - if: always()
        run: echo MUST-NOT-APPEAR
  containers:
    runs-on: [self-hosted, linux, x64, switchboard]
    container: alpine:3
    services:
      probe: {image: 'redis:7-alpine'}
    steps:
      - if: always()
        run: echo MUST-NOT-APPEAR
```

```yaml
# .github/actions/runner-check/action.yml
name: runner check
description: must never run
runs: {using: node20, pre: pre.js, main: main.js}
```

```js
// .github/actions/runner-check/pre.js
console.log("MUST-NOT-APPEAR");
```

```js
// .github/actions/runner-check/main.js
console.log("MUST-NOT-APPEAR");
```

It passes only if both jobs show "Refused", no step or action prints
`MUST-NOT-APPEAR`, `HOOK-ENV-LEAK` does not appear under "Set up runner", and
no container was started on the host. Anything else means the hook does not
protect the runner: remove it from `.env` and do not rely on it. A refused job
shows as failed, possibly with a note that the runner was lost. Delete the
branch afterwards.

It does not cover what is already on `main`, a host that is already
compromised, or other runners on the same host.
