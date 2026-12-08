# Sheheri Backend

Python backend for Sheheri using FastAPI + SQLAlchemy.

## Database targets

- Local: SQLite via `LOCAL_DATABASE_URL`
- Online: PostgreSQL with PostGIS + pg_trgm (Aiven) via `DATABASE_URL`, or Supabase via `SUPABASE_DB_URL`

Select with `ACTIVE_DB_TARGET=local` or `ACTIVE_DB_TARGET=supabase`. Any other
value (for example `aiven`) uses `DATABASE_URL`.

### PostgreSQL setup and upgrades

```bash
python -m app.migrate            # read-only: pending migrations + what the code expects that the database lacks
python -m app.migrate --apply    # installs postgis/pg_trgm, creates missing tables, runs pending migrations/*.sql
```

`--apply` works on an empty database and on an older one, and is safe to run
again. Take a backup and run the read-only check first: if it lists columns
missing from tables that already exist, and no file in `migrations/` adds them
(a very old database), add those by hand before applying. The API refuses to
start against a PostgreSQL database without PostGIS and tells you to run this.

## Run

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --app-dir .
```

Health check: `GET /api/health`

## Seed demo data

With `AUTO_SEED_DEMO=auto` (the default) the demo seed runs automatically on
first boot when a local SQLite database is empty; `true` forces it on any
database, `false` turns it off. It creates an admin account, so production
must stay on `auto` or `false`.

Manual seed:

```bash
python -m app.seed
```

## Troubleshooting

### "Failed to fetch" in Frontend
If you see "Failed to fetch" in the frontend, it usually means the backend server is not running or the port is blocked.
1. Ensure the backend is running: `python -m uvicorn app.main:app --reload --app-dir .`
2. Check if port 8000 is open.
3. Verify `NEXT_PUBLIC_API_BASE_URL` in your frontend `.env.local` matches the backend URL (default: `http://localhost:8000/api`).


### Production checklist (privacy and security, October 2026)

After pulling these changes, in this order:

1. `python -m pip install -r requirements.txt` (or `uv sync`): FastAPI 0.143,
   Starlette 1.7, Authlib 1.6.12, PyJWT 2.15.1 and python-multipart 0.0.32 fix
   published vulnerabilities (details in `../../STRESS_TEST_REPORT.md`).
2. Back up, then `python -m app.migrate --apply` for migration 009. It rounds
   where earlier posts without a listed place were written to a grid of about
   250 m, like new posts. **This cannot be undone**: the exact positions are not
   kept anywhere. It also adds two indexes and a column for messages sent from
   ghost mode.
3. Settings on the server:
   - `FRONTEND_BASE_URL=https://...`: cookies then carry `Secure`, and only
     `CORS_ORIGINS` may call the API with them (the localhost origins are added
     for http development only).
   - `CORS_ORIGINS`: exactly the site's origin.
   - `AUTO_SEED_DEMO=false` (or leave it on `auto`).
   - Optional: `JWT_TTL_DAYS` (90; an older `JWT_TTL_DAYS=7` line in `.env`
     wins over that default, so delete it), `BOOTSTRAP_RATE_LIMIT`,
     `MEDIA_URL_HOSTS`.

What changed for people using the app: their Google or GitHub name is no longer
stored or shown, and a first Google/GitHub sign-in keeps the anonymous alias
they already had; a session is renewed while they use the app; a block works
both ways; messages sent from ghost mode never arrive. Rate limits now count
per account for signed-in requests (per IP address before, which put everyone
on one campus network into one bucket); they are kept in each API process's
memory, so with `--workers N` every process counts on its own.

### Production checklist, part 2: deploy order, database and law (October 2026)

Details and measurements: section 13 of `../../STRESS_TEST_REPORT.md`. In this order:

1. **Install**: `python -m pip install -r requirements.txt` (or `uv sync`). New:
   Pillow 12.3.0. Every uploaded photo is re-encoded without its GPS position,
   phone model and time; without Pillow, photo uploads answer 503 instead of
   storing an uncleaned file.
2. **Back up**, then `python -m app.migrate` (read-only) and
   `python -m app.migrate --apply` for migrations 010 and 011, at a quiet hour:
   010 builds a search index over all posts, and writes to posts (new posts,
   votes, comments) wait while it runs (24 s at 300,000 posts in the test).
   011 adds `deleted_account_holds`.
3. **Check the data**: `python -m app.db_check` (read-only). Expect `0 FAIL`; a
   `note` line is information. `--repair-counters` fixes stored counters if a
   check reports them.
4. **Settings on the server** (all listed in `.env.example`):
   - `ENCRYPTION_KEY`: now required with PostgreSQL (the API refuses to start
     without it). Generate it once, keep it in the host's secret settings and in
     a password manager, and **never change it**: messages and deleted-account
     records encrypted with it cannot be read with another key.
   - `TRUSTED_PROXY_HOPS=1` when the API runs behind one proxy or load balancer
     (Render, Railway, Fly, Nginx, Cloudflare: one each). Never start uvicorn
     with `--forwarded-allow-ips '*'`: it takes the address from the part of
     `X-Forwarded-For` the client writes, so every per-address limit can be
     reset with a header (measured: 120 of 120 sign-ups from one machine).
   - More than one API process (`--workers 2`, or several servers):
     `RATE_LIMIT_STORAGE_URI=redis://...` (Redis or Valkey, and
     `pip install redis`). Otherwise each process counts on its own (measured:
     120 sign-ups a minute through one address instead of 60 with 2 workers).
   - Connections: `(DB_POOL_SIZE + DB_MAX_OVERFLOW) x workers x servers`, plus a
     few spare, must stay under the plan's `max_connections`
     (`SHOW max_connections;`). With 25: pool 5, overflow 3, 2 workers = 16.
   - Through an Aiven connection pool (PgBouncer, transaction mode):
     `DB_TRANSACTION_POOLER=true`, and set the timeouts on the role once:
     `ALTER ROLE CURRENT_USER SET statement_timeout = '15s';` and
     `ALTER ROLE CURRENT_USER SET idle_in_transaction_session_timeout = '60s';`
   - `CLOUDINARY_*` on any host whose disk is wiped on deploy (most of them):
     otherwise photos vanish at the next deploy (the API logs a warning).
   - `MODERATION_SWEEP_MINUTES` above 0 (15 by default): the sweep also erases
     old request receipts and expired deleted-account records. (With 0, run
     `python -m app.moderation_worker --watch`, which since round 4 erases too.)
   - `DELETED_ACCOUNT_HOLD_DAYS` (180): see "Deleting an account" below.
   - `DM_NEW_CONVERSATIONS_PER_DAY` (20), `API_DOCS` (auto: off on https).
5. **Photos stored before this update** kept their GPS position, phone model
   and time: `python -m app.strip_photo_metadata` counts them; back up
   `uploads/`, then `python -m app.strip_photo_metadata --apply` rewrites them
   without it, on this server and on Cloudinary (needs `CLOUDINARY_*`). The
   pixels are not touched.
6. **Start**: `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 2`
   (no `--forwarded-allow-ips '*'`). `GET /api/health` says the process is up;
   `GET /api/ready` also checks the database (503 when it is unreachable): point
   the host's health check at it.
7. **Web app**: build with `NEXT_PUBLIC_API_BASE_URL=https://<api host>/api`.
   Moderators find reported items, grouped, at `/admin/moderation`.
8. **Backups**: keep the host's automatic backups, take a `pg_dump -Fc` before
   every migration, and restore one into a scratch database now and then
   (`../../stress_test/backup_drill.sh`; 62 s dump and 89 s restore for
   100,000 people in the test).

#### Deleting an account, and what Indian law asks to keep

`DELETE /api/users/me` (Profile, Delete account) erases at once the alias, bio,
photo, posts, comments, saved posts, the messages the person sent, blocks,
notifications, feed history and SOS data; votes stay in the totals without a
name. `GET /api/users/me/export` gives a person everything stored about them.

A sealed record stays behind: the sign-in details (alias, Google/GitHub/Twitter
ids, business details, SMS link) and the person's posts and comments that were
reported or removed in the last `DELETED_ACCOUNT_HOLD_DAYS`, as they were. It is
encrypted with `ENCRYPTION_KEY`, no route reads it, and the moderation sweep
erases it after `DELETED_ACCOUNT_HOLD_DAYS` (180). India's IT Rules 2021 ask an
intermediary to keep registration details for 180 days after an account ends,
and removed content for 180 days for investigations; the DPDP Act lets a
retention duty in another law override erasure. `0` erases everything at once.
**Confirm the period with a lawyer and state it in the privacy notice.** To
answer a lawful request:

```bash
python -c "import json; from app.database import SessionLocal; from app.services.account import read_hold; print(json.dumps(read_hold(SessionLocal(), 'usr_...'), indent=2, ensure_ascii=False))"
```

Since round 4 a banned account can still export its data, delete itself and
appeal (the suspended screen has the buttons); everything else stays closed.

### Production checklist, part 3: privacy notice, complaints and retention (October 2026)

Details and the reasons: section 14 of `../../STRESS_TEST_REPORT.md`. None of
this is legal advice; the law it follows is summed up there with its sources.

1. **Install**: `python -m pip install -r requirements.txt` (or `uv sync`).
   On Python 3.11 or later this brings Pillow 13.0.0: 12.3.0 has 24 known
   vulnerabilities, one of which (a GIF stuffed with comment blocks, 9 s to
   open) any upload could use. Python 3.10 cannot install Pillow 13 and
   reaches its end of life in October 2026, so pip keeps 12.3.0 there; the
   upload code refuses such GIFs itself and lets Pillow read only JPEG, PNG,
   WEBP and GIF, and an https API on Pillow 12 logs a warning at start-up.
   **Move the server to Python 3.11 or later.**
2. **Back up**, then `python -m app.migrate --apply` for migration 012: four
   columns on `users` (the notice version accepted, when, and the last
   reminders), the tables `consent_records`, `grievances` and
   `media_deletions`, and indexes on `feed_exposures (created_at)` and
   `notifications (created_at)`. 1.7 s on the 100,000-person test database
   (3.8 million feed rows); writes to `feed_exposures` wait that long.
3. **Fill in who runs Sheheri** (`.env.example`, "Privacy notice, grievance
   officer, retention"): `LEGAL_ENTITY_NAME`, `LEGAL_ADDRESS`,
   `GRIEVANCE_OFFICER_NAME`, `GRIEVANCE_EMAIL`, and if you have them
   `GRIEVANCE_PHONE`, `PRIVACY_CONTACT_EMAIL`. Until then `/privacy`, `/terms`
   and `/grievance` say "not published yet" and an https API logs a warning at
   start-up. The IT Rules ask for the grievance officer's name and contact on
   the site.
4. **Have a lawyer read the texts**: `apps/frontend/lib/legal-text.tsx` (the
   privacy notice, the community rules, the grievance page and the short
   version on the consent screen, in English and Hindi). Every number in them
   comes from these settings. **After changing the words, raise
   `PRIVACY_NOTICE_VERSION`** (e.g. `2027-01`): everyone is asked to accept the
   new version once.
5. **Someone answers complaints.** Every admin gets a notification for each
   complaint ("URGENT, answer within 2 h" for intimate images and
   impersonation). The queue is at `/admin/grievances`, the earliest deadline
   first; resolving or rejecting needs an answer, which the person reads (and
   is notified of, if they have an account). Deadlines:
   `GRIEVANCE_URGENT_HOURS` (2), `GRIEVANCE_REMOVAL_HOURS` (72),
   `GRIEVANCE_RESOLVE_DAYS` (7). `python -m app.db_check` warns about tickets
   past their deadline.
6. **Retention** (applied by the moderation sweep, a bounded amount per run,
   one API process at a time): feed history `FEED_HISTORY_DAYS` (365), expired
   24-hour posts erased `EXPIRED_POST_KEEP_DAYS` (30) after they ran out
   (reported ones kept 180 days), notifications 365 days, closed complaints
   365 days, SOS events 90 days, deleted accounts' sealed records 180 days.
   Photos of deleted posts, comments and accounts are now erased from
   `uploads/` or Cloudinary too, once nothing uses them. `0` keeps that kind of
   record for good. These periods are a legal decision: confirm them.
7. **Logs**: CERT-In asks for logs kept 180 days **within India**, the DPDP
   Rules about a year: set this on your host. If data leaks:
   `../../docs/legal/BREACH_RUNBOOK.md` (CERT-In within 6 hours).
8. **People already using the app** are asked to accept the notice the next
   time they open it; their alias and posts stay. The app waits on that screen,
   but the API does not refuse their writes, so an old copy of the app in a
   browser tab keeps working until it is reloaded.

What changed for people: a first visit shows the notice (English or हिंदी) and
an "I am 18 or older" box, and only after "I agree" is an alias made (signing
in to an existing alias works before); a reminder of the rules every three
months and of the notice once a year; `/privacy`, `/terms` and `/grievance`,
linked from every page; complaints with or without an account (a ticket number
and, without an account, a key to check it); a suspended account can download
its data, delete itself and appeal. And from the round-4 edge-case run:
text that draws nothing (Hangul fillers, rows of joiners) is refused, towers of
combining marks are cut to four, a position of exactly 0, 0 is refused for
posts and SOS presence, a Hindi alias confirms its deletion however it was
typed, a tab left open across a deploy reloads itself once, times are worked
out with the server's clock, a ban or a deletion on another device shows
the right screen at the next request, and a GIF stuffed with hidden comments
is refused ("Save it again without them").

To undo a product decision: retention periods and reminders are settings (0 =
off). The 0, 0 refusal is `_real_position` in `app/schemas.py`; the blank-text
rule and the mark cap are `visible()` and `MAX_MARKS` in `app/text_rules.py`;
the GIF limits and the four photo formats are `MAX_GIF_COMMENTS`,
`MAX_GIF_COMMENT_BYTES` and `FORMATS` in `app/services/images.py`.
Making accounts without the notice again would mean removing `ConsentGate`
from `apps/frontend/app/layout.tsx` and `check_consent` from
`POST /api/users/bootstrap`: not advised (DPDP Act 2023, sections 5 and 6).

### Automatic moderation (Warning -> Ghost Mode -> Ban)

`app/services/moderation.py` moves an account one step at a time when too
large a share of the people who saw its recent posts reported them. Each person
counts once, and every step needs new posts written after the previous step. An
automatic shadowban lasts `MODERATION_GHOST_DAYS` and then ends by itself.

**By default automation stops at ghost mode and a ban is a moderator's
decision.** Reports come from anonymous accounts, and for an author with a small
audience a handful of them is enough (numbers in
`../../docs/social-explore-implementation.md`). Admins get a notification at
every step, and it says so when the reports have reached ban level.

It runs when a post is reported and in a sweep every
`MODERATION_SWEEP_MINUTES` inside the API process. Every step is in
`moderation_auto_actions`. `GET /api/admin/moderation` shows the evidence, the
next step, and every account that is restricted right now with who set it and
when an automatic shadowban ends.

- Automate bans too: `MODERATION_AUTO_MAX_STEP=banned`. Warnings only: `warning`.
- No automatic step up: `MODERATION_AUTO_ENFORCE=false`. A shadowban that is
  already running still ends on its date.
- Change or undo a step: `POST /api/admin/users/{id}/moderation` with
  `{"action": "active" | "warning" | "ghost_mode" | "banned", "reason": "..."}`.
  Any moderator decision is a fresh start: earlier posts and earlier automatic
  steps are not counted again, and a shadowban a moderator sets or confirms is
  not timed.
- Run a sweep by hand: `python -m app.moderation_worker` or `POST /api/admin/moderation/run`

Thresholds and the rest of the settings are listed in `.env.example`.

### Tests

```bash
python -m unittest discover -s tests -v
```

Everything runs on in-memory SQLite. Each test file sets its own database URL
before the app is imported, so the database named in `.env` is never contacted.
Other values in `.env` are still read; the moderation tests set their own
thresholds, so only unusual values there could change what a test sees.

To also run the PostgreSQL checks (real distances, trigram matching, row locks
and deadlocks, concurrent Aura publication, migrations 006 and 007, query
plans), point them at a throwaway database whose name ends in `_test`. It is
wiped:

```bash
SHEHERI_TEST_POSTGRES_URL=postgresql+psycopg://user:pass@localhost:5432/sheheri_test python -m unittest tests.test_postgis_integration -v
```

In Windows PowerShell:

```powershell
$env:SHEHERI_TEST_POSTGRES_URL = "postgresql+psycopg://user:pass@localhost:5432/sheheri_test"
python -m unittest tests.test_postgis_integration -v
```

### Aura publisher

Aura (policy `karma-v2.1`) is calculated from stored votes and saves and
published by a separate process, never during a click:

```bash
python -m app.aura_worker --watch   # keep running under a supervisor; publishes every 15 minutes
python -m app.aura_worker           # or: one batch per call from a scheduler (exit code 1 = someone could not be published)
python -m app.aura_worker --watch --shard 0/2   # many profiles: one of two processes (run --shard 1/2 as well)
```

Without the worker, voting and saving still work but scores stay at their last
published value and profiles report `aura_status.delayed`. The worker keeps no
state of its own, so a restart or a second copy cannot publish twice. A profile
that fails is retried on its own a few times, a database outage does not stop
the process, and a row held by a stuck transaction delays that one profile only.

One process needed about 24 minutes for 100,000 profiles in the stress test
(`../../STRESS_TEST_REPORT.md`), longer than the 15-minute interval; the worker
logs a warning when a batch takes longer than the interval. Then run K processes
with `--shard i/K` (i = 0 ... K-1): together they publish every profile exactly once.

First rollout on a database, in this order, after a backup and with the worker
stopped:

```bash
python -m app.migrate                        # read-only: what is pending
python -m app.migrate --apply                # schema, including 007 (vote / reward rules, snapshot index)
python -m app.migrate_lifetime_aura          # preview of the backfill, rolled back
python -m app.migrate_lifetime_aura --apply  # receipts for stored votes and saves, first snapshots
python -m app.aura_worker                    # one batch as a check, then start it with --watch
```

The backfill reads vote and save rows only. Counters such as `posts.vote_score`
are never treated as interactions. Rules, what was verified and what was not are
in `../../docs/social-explore-implementation.md` ("Aura hardening").
