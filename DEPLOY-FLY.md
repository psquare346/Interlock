# DEPLOY-FLY — standing the prototype up on Fly.io

The config is [fly.toml](fly.toml); this file is the runbook. Target: a
demo-able deployment a prospect's Basis team can actually wire SAP into.

Render (`render.yaml`) stays as the one-click throwaway demo. Fly is the
pilot-grade path, because three things the free tier could not do are what
make a demo survive contact with a customer:

| Problem on Render free | What Fly does |
|---|---|
| Service sleeps; first request takes ~30s | `auto_stop_machines = 'off'`, `min_machines_running = 1` — never sleeps |
| Ephemeral disk: uploaded catalogs and audit reports vanish on redeploy | A volume mounted at `/app/data` |
| Free Postgres, no backups | Managed Postgres with automated backups + point-in-time restore (closes [GO-LIVE](GO-LIVE.md) item 12) |
| `OPERATOR_KEY` only lands on a Blueprint sync, not a push | `fly secrets set` applies immediately |

`*.fly.dev` also carries a **valid public-CA certificate out of the box**. That
matters more than it sounds: a self-signed cert costs you two days in the
customer's `STRUST` (SAP-CONNECT §3). On `.fly.dev` there is nothing to import.

---

## One-time setup

Prerequisite: `flyctl` installed and `fly auth whoami` shows you.

### 1. Create the app (do not deploy yet)

```
fly apps create interlock
```

`fly launch` would work too, but it rewrites `fly.toml`; the one in this repo
is already correct, so create the app and keep it.

If the name is taken, pick another and change `app = ` in `fly.toml` to match.

### 2. Create the volume and the database

```
fly volumes create interlock_data --region iad --size 1 --app interlock
```

Scheduled snapshots are on by default (5-day retention). Those snapshot the
*uploaded files*, not the database — see the caveat at the bottom.

Now pick a database. **Option A is free and is the right default for a
prototype**; Option B is the paid answer once a real customer's data lands.

#### Option A — Neon free tier (recommended to start, $0)

Real Postgres, so Alembic migrations, the tenant model, and the eventual
row-level-security work all behave exactly as they will in production. Sign up
at [neon.com](https://neon.com), create a project in a US-East region (same
coast as `iad`), and copy the connection string:

```
fly secrets set --app interlock   DATABASE_URL="postgresql://<user>:<pass>@<host>.neon.tech/<db>?sslmode=require"
```

`config.py` rewrites `postgresql://` to `postgresql+psycopg://` on the way in,
so paste Neon's string verbatim.

Free tier, as of August 2026: **0.5 GB storage, 100 compute-hours/month, 5 GB
egress, one project, 6-hour history window.** Blowing a monthly allowance
suspends the compute until the next billing month — it does not delete
anything. Half a gigabyte is a lot of catalog rows; you will hit compute-hours
before storage.

The one behaviour to know: **Neon suspends the compute after ~5 minutes idle**
and takes ~300-500 ms to wake. That is a database cold start, not an app one —
nothing like Render's 30-second wake. `db.py` sets `pool_pre_ping` precisely so
the first request after an idle spell reconnects instead of failing on a dead
pooled socket. Before a live demo, load any page once to warm it.

#### Option B — Fly Managed Postgres (only when a customer's data is real)

**Check the price before you run this.** The cheapest MPG plan is **Basic at
$38/month** (shared-2x, 1 GB) plus $0.28/provisioned-GB — roughly $41/month
with 10 GB. That is not a prototype budget, and it is about seven times what
the app machine itself costs. Reach for it when losing a customer's data would
be a real problem, not before.

```
fly mpg create --name interlock-db --region iad --org personal --volume-size 10
```

`--plan` takes `Basic`, `Starter`, `Launch`, `Scale`, or `Performance`; omit it
and the command prompts with current plans and prices, which is the honest way
to pick since these change. Take the smallest one.

Attaching needs the cluster **ID**, positional, not a flag:

```
fly mpg list                            # copy the cluster id
fly mpg attach <CLUSTER_ID> --app interlock
```

This is what closes [GO-LIVE](GO-LIVE.md) item 12 — every plan includes high
availability, backups, and connection pooling, which no free tier gives you.
Switching later is one `fly secrets set` plus a `pg_dump | psql`; nothing in
the app changes. That reversibility is the reason to start on option A.

#### Either way, confirm it landed

If `DATABASE_URL` is not set, the app silently falls back to SQLite on the
machine's disk and you lose everything on the next deploy:

```
fly secrets list --app interlock        # DATABASE_URL must be listed
```

### 3. Set the remaining secrets

```
fly secrets set --app interlock \
  ENCRYPTION_KEY="$(python -c 'import secrets,base64; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())')" \
  OPERATOR_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
```

- `ENCRYPTION_KEY` — `cryptography` is already in `requirements.txt`, so setting
  this auto-upgrades `services/secrets.py` from the dev obfuscation cipher to
  real Fernet ([GO-LIVE](GO-LIVE.md) item 2). **Never reuse it across
  environments, and never lose it** — losing it means re-credentialing every
  supplier.
- `OPERATOR_KEY` — gates `/api/ops/*` and the `/ops` console. This is your
  master onboarding credential; keep it out of the repo and out of email.

Read them back once, into your password manager:

```
fly ssh console --app interlock -C "printenv OPERATOR_KEY"
```

Optional, only if you want AI-assisted ingestion rather than rule-only mode:

```
fly secrets set --app interlock ANTHROPIC_API_KEY=sk-ant-...
```

### 4. Deploy

```
fly deploy --app interlock
```

The deploy runs `python -m alembic upgrade head` as its **release command**:
once, in its own machine, before any new code serves traffic. A failed
migration aborts the rollout rather than leaving the schema half-applied.

### 5. Verify — three checks, in this order

```
curl https://interlock.fly.dev/api/health/db
```

Must return `{"status":"ok","database":"postgresql"}`. **If `database` says
`sqlite`, stop** — the database attach did not take (step 2), and everything
you do next will be thrown away on the next deploy.

Note the path: `/api/health` is liveness and deliberately does not touch the
database, because Fly polls it every 30s and that timer would keep a
serverless database awake forever (see below). `/api/health/db` is the one a
human calls. Do not put it on a cron.

```
fly status --app interlock      # one machine, health check passing
fly logs --app interlock
```

---

## What this actually costs

Fly removed its free allowances, so the app itself is billed. Rates as of
August 2026:

| Piece | Rate | Monthly |
|---|---|---|
| Machine, `shared-cpu-1x` @ 1 GB (as configured) | $5.70/mo | $5.70 |
| Volume, 1 GB provisioned | $0.15/GB/mo | $0.15 |
| Database — **option A, Neon free** | — | **$0.00** |
| Database — option B, MPG Basic + 10 GB | $38 + $2.80 | $40.80 |

So the demo-able configuration is about **$5.85/month**, and the database is
what decides whether that stays true. Managed Postgres is a 7x multiplier on
the whole deployment.

Dropping the machine to 512 MB costs $3.19 instead of $5.70, but 512 MB is
tight once `openpyxl` parses a real catalog upload — the saving is not worth an
OOM in front of a prospect.

---

## Staying on the free tier

Neon free is 0.5 GB of storage and **100 compute-hours a month**, and the
second number is the one that bites. Neon bills compute *time*, not queries:
anything that touches the database on a timer keeps the compute awake, and an
always-awake database burns 100 CU-hours in roughly a fortnight. It then
suspends until the next billing month — the app goes dark mid-month.

Two things in this app used to do exactly that, and both are fixed:

- **The job worker** polled `select(Job)` every second, forever. It now backs
  off to one poll an hour when the queue is empty (`JOB_MAX_IDLE_SECONDS` in
  `fly.toml`), and `enqueue()` signals it directly so real work still starts
  instantly. A `FAILED` job still retries on the one-second base interval,
  because work resets the backoff.
- **The Fly health check** hit the database every 30 seconds. `/api/health` is
  now liveness only. On a single-machine deployment a database-aware check
  bought nothing anyway — there is no second machine to fail over to, so it
  only swapped a 500 for a 502.

Between them, an idle deployment now leaves the database alone and Neon
suspends it after ~5 minutes. If you add anything on a timer — a cron, an
uptime monitor pointed at `/api/health/db`, a dashboard that polls — check it
against this before you turn it on.

---

## Provision the first customer

Same as [PLAYBOOK](PLAYBOOK.md) phase 2, pointed at the Fly host. Either the
`/ops` console at `https://interlock.fly.dev/ops` (unlock with `OPERATOR_KEY`),
or the CLI:

```
python backend/scripts/provision_tenant.py \
    --base https://interlock.fly.dev \
    --operator-key <OPERATOR_KEY> \
    --tenant acme --name "Acme Corp" --admin-email admin@acme.com
```

Then hand Basis `https://interlock.fly.dev/api/punchout/oci/start` as the
gateway URL, plus the punchout secret as the `PASSWORD` fixed parameter.

---

## Day-two operations

| Task | Command |
|---|---|
| Tail logs | `fly logs --app interlock` |
| Shell in | `fly ssh console --app interlock` |
| Rotate a secret | `fly secrets set --app interlock OPERATOR_KEY=...` (restarts the app) |
| List database backups | `fly mpg backup list <CLUSTER_ID>` (add `--all`; default is last 24h) |
| Point-in-time restore | `fly mpg restore <CLUSTER_ID> --pitr-time 2026-09-01T12:00:00Z` — restores into a **new** cluster, billed separately; the source is left alone, so you then re-attach |
| psql prompt | `fly mpg connect <CLUSTER_ID>` |
| Find the cluster id | `fly mpg list` |
| Pull a file off the volume | `fly sftp get /app/data/<key> --app interlock` |

### A custom domain (optional)

`.fly.dev` is enough for a pilot. If a customer wants your domain on the SPRO
entry:

```
fly certs add catalog.yourdomain.com --app interlock
fly certs show catalog.yourdomain.com --app interlock   # shows the DNS records to add
```

Fly issues a Let's Encrypt cert, so it stays public-CA and `STRUST` stays a
non-event. Update the SPRO URL and re-run the SAP-CONNECT browser sanity test.

---

## What this deployment still is not

Name these honestly rather than letting a prospect assume them:

- **One machine.** `RUN_WORKER=true` runs the ingestion worker in-process, and
  the volume is attached to that single machine. Scaling past one machine needs
  real workers (SCALE.md D5) and the S3/Tigris storage backend behind
  `services/storage.py` (SCALE.md D6) first. Do not `fly scale count 2` before
  those land — you would get two workers racing the same jobs and half your
  uploads on the wrong disk.
- **No Postgres row-level security yet.** Tenant isolation is enforced in the
  app layer and covered by `test_tenant_isolation.py`. The database-level second
  wall is [GO-LIVE](GO-LIVE.md) item 3 — do it before customer #2.
- **On the free tier there is no real database backup.** Neon's free plan gives
  a 6-hour history window, not backups, and Render's free Postgres is worse —
  it **expires 30 days after creation**, then a 14-day grace period, then Render
  deletes it and the data. [GO-LIVE](GO-LIVE.md) item 12 stays open until you
  move to Managed Postgres (option B). Do that before any customer data that
  would hurt to lose.
- **Volume snapshots are not the database backup.** Fly snapshots the volume
  (uploaded files) on a 5-day retention; the database is a separate concern.
- **`/api/punchout/*` is credentialed but not IP-restricted.** The per-tenant
  punchout secret is the real gate ([GO-LIVE](GO-LIVE.md) item 8); adding SAP
  egress IPs at the edge is defense-in-depth still to come.
- **No password reset flow.** A locked-out tenant admin is recovered by
  re-inviting them from `/ops`.
