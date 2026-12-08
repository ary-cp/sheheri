# Sheheri: stress test at 100,000 users, security and privacy, India and production

12–13 October 2026. Code tested: `apps/backend` as it was on your machine on 12 October (including the business offers feature and migration 008), then the same code with the fixes below. Every number comes from the scripts in [`stress_test/`](stress_test/); the raw results are in [`stress_test/results_2026-10-12/`](stress_test/results_2026-10-12/).

**Round 2 (13 October)** looked for everything else: a security and privacy audit of the backend, the web app tested in a real browser (32 checks: 6 passed before, 32 after), and the dependencies. It found and fixed, among others, a way for anyone to locate where an anonymous post was written to within metres, the Google names of signed-in accounts in every public payload, bans undone by a reload, and anonymous identities lost after 7 days. See [section 12](#12-round-2-13-october-security-privacy-and-the-web-app); the results are in [`stress_test/results_2026-10-13/`](stress_test/results_2026-10-13/).

**Round 3 (14 October)** tested Indian conditions (IST, Hindi and Hinglish, 3G and lost signal, Android-sized screens, Safari's engine), attacks and abuse, the database under failure (PostgreSQL killed mid-load, connection caps, PgBouncer, backup and restore) and production readiness, and built what was missing (deleting your post, comment or account, downloading your data, a moderators' screen). It found and fixed, among others, the GPS position of where every phone photo was taken stored in the photo for anyone to read, per-address limits that a header could reset, search that read every post, aliases that could pose as staff or as someone else, a database outage that looked like "no internet", and an account deletion that erased what Indian law asks to keep. See [section 13](#13-round-3-14-october-india-attacks-the-database-production); the results are in [`stress_test/results_2026-10-14/`](stress_test/results_2026-10-14/).

**Round 4 (21–22 October)** built what Indian law asks of the app before launch (a privacy notice and consent before any account exists, adults only, a grievance officer with a complaint form and a queue, reminders of the rules, and automatic erasing of old data) and then tried to break it the way real people do: 44 edge cases, of which 34 passed before the fixes. It found and fixed, among others, posts and aliases made of invisible characters, text that draws over the posts around it, phones without a GPS fix posting into the Atlantic, Hindi aliases that could never confirm their own deletion, tabs that broke after a deploy, a suspended account that could not download its data, delete itself or appeal, and a photo library with 24 known vulnerabilities, one of which any upload could use. See [section 14](#14-round-4-2122-october-the-law-in-the-app-and-how-real-people-break-it); the results are in [`stress_test/results_2026-10-21/`](stress_test/results_2026-10-21/).

## In short

- **Data stayed correct under every race.** Up to 1,000 upvotes on one post in the same second, double clicks, flip storms, mutual votes, votes during Aura publication: every answered vote was stored exactly once, `vote_score` always equalled the vote rows and the Aura receipts, PostgreSQL recorded 0 deadlocks, and the Aura the worker published matched an independent recomputation of the rules for every profile: 100,000 of 100,000 after the first batch and 101,332 of 101,332 after all the test traffic (0 differences).
- **Availability did not.** Above roughly 150 simultaneous requests the API deadlocked against itself until the 30-second database pool timeout: half of 300 same-second upvotes answered HTTP 500 after up to 2 minutes. Fixed at the root; **1,000 same-second upvotes now all succeed (27.7 s)**, and 400 simultaneous simulated people (16× what the test machine can serve) got slow answers but **no error and no deadlock**.
- **PostGIS: the spatial index is used every time** (862 feed queries checked under `EXPLAIN ANALYZE`, 0 table scans of `posts` after the fixes). Feed time depended on how many posts fall inside the circle (up to 93,000 in 50 km of Mumbai). Four fixes made a dense 10–50 km fresh feed **5–6× faster** (median 344–681 ms → 70–110 ms; worst 5.3 s → 0.24 s), and a search 13.4 s → 0.1 s.
- **Two counters lost updates** under concurrency (comments: 22 counted for 164; poll options), and **sign-up would hang forever at about 100,000 accounts** (the alias space was 98,900). Fixed.
- **Under realistic mixed traffic** two endpoints took 30 % of all request time: trending (4.1 s, and `?hours=168` could load a week of posts per call) and opening a post (N+1 queries). Fixed: same traffic now runs at 24–29 requests/s instead of 18, with the median request 2–3× faster.
- **The Aura worker cannot publish 100,000 profiles in its 15-minute interval with one process** (24 minutes here). It can now be split over several processes (`--shard i/K`); 2 processes took 11.5 minutes.
- **Fuzzing** every route with generated valid and invalid requests: about 24,000 generated requests found one bug, a NUL character in any text answered 500; fixed, and a second run of about 23,800 requests found no server error.

All fixes come with tests (25 new; the key ones were run on the old code and fail there), the full suite passes on SQLite and on PostgreSQL + PostGIS (291 tests), and **nothing needs to change in the database**: no migration, no new setting, no new dependency. The one change in what the API returns: the feed's `stats.total_posts` stops counting at 1,000, with `stats.total_posts_capped: true` (your current frontend does not show it).

| Headline | Before | After |
|---|---|---|
| 300 upvotes on one post in the same second | 138 OK, 162 × HTTP 500, 92 s | 300 OK, 8.5 s |
| 1,000 upvotes on one post in the same second | not attempted | 1,000 OK, 27.7 s |
| 200 comments on one post at once | `comment_count` 22 (142 lost), 36 × 500 | 200, no error |
| Fresh feed, 50 km, dense city (median / worst) | 681 ms / 5.3 s | 110 ms / 0.24 s |
| Feed search, 20 km, Delhi | 13.4 s | 80–120 ms |
| Trending under load (median) | 4.1 s | 40 ms |
| Open a post under load (median / p95) | 342 / 1,672 ms | 105 / 361 ms |
| Mixed traffic, 25 people at once (median / p95) | 237 / 1,555 ms | 86 / 477 ms |
| Max throughput on the 2-core test machine | ~18 req/s | ~25–29 req/s |
| Aura batch, 100,000 profiles | 24 min (1 process) | 11.5 min (2 shards) |
| Feature + permission checks | 239 / 241 (shadowban revealed to merchants) | 241 / 241 |

## 0. How it was tested

**Data.** A fresh PostgreSQL 16 + PostGIS 3.4 database, built with your migrations 001–008 and filled with a deterministic seed (`stress_test/seed.py`, seed 42):

| Table | Rows |
|---|---:|
| users | 100,000 |
| posts | 300,000 (5,991 with polls) |
| comments | 386,390 |
| votes | 1,676,854 |
| feed exposures (views) | 3,768,926 |
| places | 30,000 (20,000 approved) |
| bookmarks / reports / notifications | 148,998 / 16,629 / 243,632 |
| blocks / conversations / messages | 10,000 / 5,000 / 19,827 |
| verified businesses / offers | 504 / 1,200 |

People and posts are spread over five cities by weight: Delhi 30 %, Mumbai 25 %, Bengaluru 20 %, Patna 15 %, Jodhpur 10 %, clustered around each centre, so a 10 km circle in central Mumbai holds about 71,000 posts and one in Jodhpur about 20,000. The database is 3 GB.

**API.** Your code, run exactly as in production except for one thing: SOS Web Push delivery is replaced by a recorder, so no real push is ever sent. `uvicorn` with 2 worker processes, `--proxy-headers` so every simulated person comes from their own IP address (the per-IP rate limits then apply per person), a pool of 10 + 10 connections per process, and the moderation sweep every minute. Requests carry the same signed session cookie the API issues.

**Machine.** A cloud sandbox with 2 vCPUs and 7 GB of memory, with PostgreSQL, the API and the load generator all on it. These are not capacity numbers for production (Aiven adds network latency per query and has its own CPU), they are before/after comparisons on the same box. Nothing touched your `.env`, your local databases or Aiven.

**Scripts** (all in `stress_test/`, how to run them at the end):

| Script | What it does |
|---|---|
| `seed.py` | Builds the 100k-user database from your migrations. |
| `checks.py` | 25 SQL invariants (counters equal their rows, receipts for every vote and save, no self-votes, rewards once, offers ≤ 5, status/flag agreement, …) and an independent re-implementation of the Aura rules (karma-v2.1) that recomputes every profile and compares it with what the worker published. |
| `feed_explain.py` | Builds the feed for 6 places × 6 radii × 4 sorts × signed in / anonymous × page 1 / page 3, and runs every SQL statement again under `EXPLAIN (ANALYZE, BUFFERS)`: which index, how many rows read, how long. |
| `race_aura.py` | The vote races (section 2), through the real HTTP API and the real Aura worker. |
| `storms.py` | Ten other concurrency storms (section 3). |
| `features.py` | Every route as every kind of account (permission matrix) and 241 feature checks. |
| `loadgen.py` | Randomized traffic from simulated people drawn from the 100,000 (section 5). |
| `fuzz.sh` | Schemathesis: generated valid and invalid requests against every route in the OpenAPI schema. |
| `rehearsal.py`, `measure_backfill_batch.py`, `full_batch.py`, `bulk_receipts.sql` | Deployment rehearsal at 100k users: migrations, Aura backfill, first and sharded Aura batches. |

## 1. PostGIS feed: index or table scan, and how fast

### 1.1 Is the spatial index used?

Yes, every time. `feed_explain.py` captured 862 feed queries (6 places × 6 radii from 1 to 50 km × 4 sorts × signed in or not × first and third page, plus searches and the no-location feed) and ran each under `EXPLAIN ANALYZE`:

| | Before fixes | After fixes |
|---|---:|---:|
| Plans with a radius that use the GiST index `ix_posts_location_gist` | 850 of 850 | 860 of 860 |
| Sequential scans of `posts` | 1 (the count of the no-location feed: all 300,000 posts, 316 ms) | **0** |
| The no-location feed page | `ix_posts_created_id` keyset index, 1.5 ms | same, 1.1 ms |

So the slowness was never a table scan. It was this: the index finds every post inside the circle, and every one of those posts was then joined to its author, filtered, counted and sorted to keep 18. The cost grows with the number of posts in the circle, and a dense city has a lot of them at 300,000 posts:

| Posts inside the circle | 1 km | 5 km | 10 km | 20 km | 50 km |
|---|---:|---:|---:|---:|---:|
| Mumbai centre | 858 | 19,471 | 71,217 | 92,834 | 93,283 |
| Delhi centre | 889 | 18,439 | 50,580 | 72,480 | 72,862 |
| Jodhpur centre | 388 | 7,924 | 19,635 | 25,280 | 25,399 |

### 1.2 What made it slow, and the fixes

1. **JIT compilation.** PostgreSQL compiles a query to machine code when the planner's cost estimate passes a threshold, and a dense-city feed crosses it. Compiling took longer than running: 50 km of Mumbai sorted by trending took **3.4 s with JIT and 0.64 s without**, 50 km fresh 1.49 s against 0.46 s. JIT helps long analytic queries, never a feed. Fix: every connection of the app runs `SET jit = off` (`database.py`, `tune_postgres_session`). Aiven allows this per session; nothing to configure there.
2. **Search joined every poll to every post.** With a search term the planner joined the polls table to each post in the circle before the LIMIT: **13.4 s** for a 20 km search in Delhi. Polls are now read for the 18 posts of the page in one extra query: **80–120 ms**.
3. **Newest-first read the whole circle.** The fresh feed sorted all 50,000–90,000 posts of a dense circle to return 18. It now asks for the last day first, then the last week, and only then everything; a window that holds more than a page gives exactly the same page (everything outside it is older). Page query 3–5× faster (Delhi 20 km 507 → 115 ms, Mumbai 10 km 387 → 69 ms); pages are identical, which two new tests check against the unbounded query, ties included.
4. **Every first page counted the whole circle.** `stats.total_posts` counted every post in the circle on each first page (the frontend in `apps/frontend` does not show it; the old `frontend_backup` did). It now stops counting at 1,000 and says so in a new field, `stats.total_posts_capped: true`. This is the one change to what the API returns. Counting to the cap now costs 13–20 ms in any circle; the full count was 240–300 ms (median) for a dense 10–50 km circle and up to 1 s.

**Latency of one feed request** (`build_feed`, one request at a time, median / slowest over the 6 places, page 1 and 3, signed in and not):

| Radius | Fresh, before | Fresh, after | Trending / Aura / controversial, before | after |
|---|---:|---:|---:|---:|
| 1 km | 27 / 152 ms | 30 / 148 ms | 26 / 89 ms | 24 / 106 ms |
| 2 km | 50 / 142 ms | 31 / 51 ms | 44 / 156 ms | 39 / 78 ms |
| 5 km | 160 / 632 ms | 47 / 64 ms | 131 / 633 ms | 99 / 271 ms |
| 10 km | 344 / 1,211 ms | 70 / 128 ms | 324 / 1,185 ms | 193 / 838 ms |
| 20 km | 537 / 1,374 ms | 87 / 130 ms | 462 / 1,345 ms | 292 / 801 ms |
| 50 km | 681 / 5,280 ms | 110 / 235 ms | 582 / 2,917 ms | 275 / 604 ms |
| Search "chai", 20 km, Delhi | 13,458 ms | 80 ms | | |

### 1.3 What is left

- **Trending, Aura and controversial sorts still read every post in the circle** (the order depends on counters, so no index can give the top 18 directly): 0.3–0.6 s at 20–50 km in Mumbai or Delhi on this machine, growing with the number of posts. Options, in order of effort: limit these sorts to recent posts (for example the last 7 days, which is what "trending" usually means); keep a precomputed score per post with an index on it; or cap the radius for ranked sorts.
- **PostgreSQL badly underestimates how many posts fall in a circle**: it planned for 11 rows where there were 50,000 (the spatial condition's selectivity seems to be applied twice, once as the index condition and once as the filter). That pushes it to nested-loop joins and bitmap combinations that are fine for small circles and slow for big ones, and it is why the count needed the hint above. Nothing to change in your code; worth knowing if you ever add `EXPLAIN` checks.
- The approved-places check (`place_id IN (SELECT id FROM places WHERE status = 'approved')`) reads the 20,000 approved places once per query (about 5 ms). Fine now; a `places_approved` flag on posts would remove it if places grow by 10×.

## 2. Aura vote races: many upvotes in the same second

`race_aura.py` fires the requests through the real HTTP API, at the same instant, from different people (different accounts and IP addresses), then checks the post's `vote_score`, the vote rows, the Aura receipts (`lifetime_interactions`) and PostgreSQL's deadlock counter, and finally lets the real Aura worker publish the author and compares the published score with the rules recomputed independently (`checks.aura_reference`, written from the karma-v2.1 rules, including your recent change, found in the code on 12 October, that gives ghost-mode voters weight 0).

| Scenario | Before fixes | After fixes |
|---|---|---|
| A50: 50 people upvote one post in the same second | 50/50 OK in 1.3 s | 50/50 OK in 2.2 s |
| A100 | 100/100 OK in 2.3 s | 100/100 OK in 2.7 s |
| A200 | **104 OK, 96 × HTTP 500**, 62 s | 200/200 OK in 4.3 s |
| A300 | **138 OK, 162 × HTTP 500**, 92 s (median answer 61 s) | 300/300 OK in 8.5 s |
| A600 | not run | 600/600 OK in 19.4 s |
| A1000 | not run | 1,000/1,000 OK in 27.7 s |
| B: 50 people double-click 5 times each (250 requests) | **73 OK, 177 × 500**; 30 votes stored | 250/250 OK, 50 votes, every answer says "upvoted" |
| C: 100 people each flip up / down / clear 6 times in a row | not run | 600/600 OK, score = sum of the stored votes |
| C2: the same 6 requests per person fired at once | not run | 600/600 OK, score = sum of the stored votes |
| D: 100 pairs vote on and save each other's posts at once | not run | 400/400 OK, 0 deadlocks, every score right |
| E: 120 votes while the author's Aura is published 19 times | not run | 120/120 OK, 0 publication failures, one snapshot per interval |
| F: voters aged 23 h, 25 h, 6 days and 8 days, one burst | not run | 16/16 OK, published = reference (age weights right) |
| G: one person upvotes 10 posts of one author in a second | not run | only 5 count (daily cap), published = reference |

In every run, before and after, **every vote that was answered 200 was stored exactly once**: `vote_score` = number of vote rows = number of receipts, no duplicates, no lost votes, 0 deadlocks, and the published Aura equal to the independent recomputation. The races were never a data problem. They were an availability problem, and a serious one: past roughly 150 simultaneous requests the API stopped answering anybody for 30 seconds at a time.

**Why.** FastAPI runs every sync endpoint and sync dependency on one thread pool (40 threads per process), and it also checks a sync endpoint's return value on that pool, before it runs the dependency teardown that closes the database session. The connection pool is smaller than the thread pool. So under a burst:

1. 40 threads are taken by requests waiting for a database connection;
2. the connections are held by requests that have finished their work but still hold their session, because they are queuing for a thread to check their answer (and, in the original code, to close the session);
3. nobody can move until the 30-second pool timeout fails the first group with a 500, and the cycle starts again.

`py-spy` stack dumps of the running workers showed exactly this: every thread inside `QueuePool.get`, the event loop idle, and PostgreSQL showing 20 sessions "idle in transaction" whose last statement was the poll lookup at the end of the vote endpoint. A double tap made it worse: a vote that changed nothing kept the post's and the author's row locks until the request ended.

**Fix** (no request may hold a pooled connection while it waits for a thread):

- `ReleaseSessionRoute`, the route class of every router (`database.py`): a sync endpoint closes its session on its own thread the moment it returns.
- `get_db` is async and closes a still-open session on a few threads of its own.
- `get_current_user` / `get_optional_user` end their read before returning (`release_connection`).
- A vote, save or report that changes nothing rolls back at once, releasing its row locks.
- The SOS SMS webhook (an `async` endpoint) ran its database work on the event loop, which froze every request of that process while it waited; it now runs on threads of its own.

A new test reproduces the burst in miniature (4 threads, 3 connections, 24 simultaneous votes through the real session dependency): it fails on the old route class after 26 s of pool timeouts and passes well inside one pool timeout on the new one.

**Under overload now:** with 400 simultaneous simulated people (about 16 times what this 2-core machine can serve) the API answered every request, slowly (median 22 s), with no error and no deadlock (section 5).

## 3. Other races and storms

`storms.py`, everything through the HTTP API at the same instant:

| Storm | Before fixes | After fixes |
|---|---|---|
| 200 people comment on one post | 164 OK, 36 × 500; **`comment_count` = 22 for 164 comments** (142 lost) | 200/200 OK, count = 200 |
| 200 poll votes + 5 double taps | all 200, but **option counts 16–24 below the real votes** | all 200, counts exact |
| 30 people tap "block" 3 times at once | 80 OK, **10 × 500** (two inserts into the unique key) | 90/90 OK, one row per pair |
| 50 pairs open the same conversation from both sides at once | 145 OK, **5 × 500** | 150/150 OK, one conversation per pair |
| 300 new visitors sign up at once (at 100k users) | 298 OK, **2 × 500**, median 2.8 s | 300/300 OK, median 1.3 s |
| 20 people take the same new alias at once | 1 × 200, 19 × 409 | same (the 409 path was already right; a race between the check and the write now also answers 409, see the test) |
| 12 offers at once from one business (limit 5) | 5 × 201, 7 × 409 | same |
| 150 people report one post at once | 150/150, one automatic step ("warning") | same |
| 40 people flip a save 5 times each | 143 OK, **57 × 500** | 200/200 OK, count = rows |
| 50 new posts while someone scrolls 16 pages | no duplicates, no gaps | same |

**Causes and fixes:**

- **Lost counter updates.** `comment_count` and poll option counts were read in Python and written back plus one; two requests at once overwrote each other. They are now updated in the database (`SET comment_count = comment_count + 1`), and a poll's votes take turns on a row lock of the poll.
- **Check-then-insert races** (block, conversation, alias) hit a unique key and answered 500. A double tap on block now takes turns on the person's row and flips twice; two people opening the same conversation get the same one (savepoint + re-read); an alias taken between the check and the write answers 409.
- **Alias space.** New aliases were `adjective_noun_NNN` with NNN from 11 to 999: 98,900 possible aliases. The generator's loop gets slower with every sign-up, and once all 98,900 are taken (around 100,000 accounts, since most people keep the alias they were given) it can never end: sign-up hangs forever, holding a database connection. Numbers now go to 99,999 (about 10 million aliases), at most 6 lookups, then a random 8-character suffix; and two sign-ups drawing the same free alias at the same instant retry instead of failing.
- The 500s on saves were the burst deadlock of section 2.

## 4. Every feature, as every kind of account

`features.py` reads the required sign-in level of each of the 68 routes from the application itself (47 need a sign-in), and calls every one as nobody, as a deleted account, as a banned account, as an ordinary person and, for admin routes, as an admin: a signed-in route must answer 401 to nobody and to a deleted account and 403 to a banned one; an admin route 403 to a person. Then one flow per feature, with the result checked in the response **and in the database**: posting, own-vote refusal, votes and repeated votes, comments, saves, views counted once, polls, reports, notifications (and not marking somebody else's), blocks, direct messages (stored encrypted, returned decrypted, not readable or writable by a third person, refused after a block), profiles (private parts private), aliases, rankings, trending, bootstrap, shadowban secrecy end to end, pending-place privacy, place check → submit → approve (+100 once) → edit → credit, business registration → verification → offers → nearby → end, SOS presence, push subscriptions (unknown host refused), the signed SMS fallback (and an unsigned one refused), admin protection, every admin page, image upload (a non-image refused), per-IP rate limits, CORS, the OAuth routes when switched off, a forged feed cursor.

**Result: 241 of 241 checks pass** (157 permission-matrix calls). On the code as it was, 2 failed, both the same bug:

- **A shadowbanned merchant was told.** `POST /api/business/register` and `POST /api/business/offers` answered 403 "Account cannot publish business offers" to an account in ghost mode, which tells it that it is shadowbanned (everything else in ghost mode is carefully silent). It now gets the normal answer, and its business and offers stay out of every public listing as before. A banned account is still refused (a ban is not secret).

## 5. Randomized traffic from the 100,000

`loadgen.py` keeps N simulated people busy at once. Each one is a real account from the 100,000 (or, 1 % of the time, a brand-new visitor who signs up), signed in with the API's own cookie, from their own IP address, and acts around where they live: reads the feed (radius 1–50 km, fresh 70 % / trending / aura / controversial, sometimes a search or category), scrolls, opens posts, votes on posts and comments, saves, comments and replies, writes posts (some with polls, some at approved places), votes in polls, reports, reads and clears notifications, messages people, blocks, looks at profiles, rankings, trending, the map and local offers, checks places, sets SOS presence and edits their profile. Admins review places, reports and businesses; verified merchants publish and end offers; an SMS gateway sends the odd signed SOS from verified phones. About one second of thinking between actions; after a dozen actions the person leaves and another arrives, so hundreds of different accounts take part in every stage. 70 different request types in all.

### 5.1 The ramp, on the code as it was (all concurrency fixes in, before the fixes of 5.2)

| People at once | Requests | Req/s | Median | p95 | p99 | 5xx | Deadlocks | CPU |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 25 | 2,275 | 18.2 | 237 ms | 1.6 s | 4.0 s | 0 | 0 | 89 % |
| 50 | 2,154 | 16.9 | 1.6 s | 4.7 s | 9.3 s | 0 (1 client timeout: the admin moderation page, 60 s) | 0 | 97 % |
| 100 | 3,625 | 18.9 | 3.0 s | 11.3 s | 16.4 s | 0 | 0 | 99 % |
| 200 | 3,523 | 18.1 | 9.4 s | 20.3 s | 26.2 s | 0 | 0 | 99 % |
| 400 | 3,188 | 15.9 | 22.5 s | 44.4 s | 52.9 s | 0 | 0 | 96 % |

The machine is full at about 18 requests per second. Past that, requests wait in line: slower and slower, but **every one was answered, with no server error and no deadlock, up to 400 people at once** (16 times what the box can serve). Before the burst fix of section 2 the same traffic would have hit the 30-second pool-timeout cycle.

With the Aura worker publishing in the background during 5 minutes of 100 people: 5,511 requests, 0 server errors, 0 deadlocks, at most one request waiting on a row lock at any moment; the worker kept publishing (1,857 changed profiles in those 5 minutes at low priority on a saturated machine).

### 5.2 Where the time went, and the fixes

With 25 people, two endpoints took 30 % of all request time although they were 14 % of the requests:

- **`GET /api/trending`: 4.1 s median.** It loaded every post of the last 24 hours as a full object to add up scores in Python: 40,852 posts at this size, 6.8 s of loading on a busy machine, and `?hours=168` (allowed, public, no sign-in) would load a week. Fixes: it reads only the six columns it adds up (1.2 s instead of 6.8 s for the same posts), and the answer is kept for one minute per API process, because it is the same for everybody except an account in ghost mode, which still gets its own live answer (so the shadowban stays invisible to it).
- **`GET /api/posts/{id}`: 342 ms median, 9.7 s worst.** Every comment cost up to four more queries (its author, the comment it replies to and that comment's author, the viewer's vote on it): a post with 200 comments took about 600 queries. Authors, replied-to comments and the viewer's votes are now read for all the comments at once; a new test checks that a post with 12 comments opens in exactly as many queries as one with 2.
- **The feed count** (section 1.2, fix 4): with the cap, PostgreSQL still built a bitmap of every post in the circle before counting the first 1,001 (50–70 ms in a dense 5–50 km circle). For that one statement the app now turns bitmap scans off, so the index is read in order and stops at the cap: 13–20 ms whatever the circle. A test checks the plan and that the page query is planned as before.

**Same traffic after these fixes:**

| People at once | Req/s before → after | Median before → after | p95 before → after | 5xx |
|---:|---:|---:|---:|---:|
| 25 | 18.2 → 23.7 | 237 → 86 ms | 1,555 → 477 ms | 0 |
| 50 | 16.9 → 24.3 | 1,585 → 846 ms | 4,703 → 2,537 ms | 0 |
| 100 | 18.9 → 24.6 | 3,046 → 2,248 ms | 11,254 → 7,975 ms | 0 |

At 25 people the machine is no longer full (75 % CPU); the ceiling went from about 18 to about 25 requests per second. Per request type, with 25 people (median / p95):

| Request | Before | After |
|---|---:|---:|
| Open a post | 342 / 1,672 ms | 105 / 361 ms |
| Trending | 4,146 / 5,880 ms | 40 / 1,426 ms (the p95 is the once-a-minute recomputation) |
| Feed, fresh, 10 km | 725 / 2,125 ms | 254 / 1,238 ms |
| Feed, next page | 255 / 1,098 ms | 111 / 344 ms |
| Upvote | 202 / 967 ms | 69 / 241 ms |
| Comment | 134 / 1,234 ms | 76 / 299 ms |
| Write a post | 127 / 842 ms | 65 / 221 ms |
| Own profile | 373 / 1,992 ms | 66 / 171 ms |

**Connection pool.** Your default is 2 + 1 connections per API process. With it (2 processes, 6 connections in all), the fixed code served 28.7 requests per second at 50 people and 27.4 at 100, with no error and no pool timeout: more than with 10 + 10. On a machine where PostgreSQL shares the CPU, fewer queries at once is faster. On Aiven the database has its own CPUs, so a few more connections may help there; do not raise the pool far beyond the database's CPU count, and remember the pool is per process (processes × (pool + overflow) must stay under Aiven's connection limit).

### 5.3 Measured but not changed

These are slow at 100,000 users but each needs a product decision or a migration, so they are reported, not changed:

| Endpoint | Measured | Why | Suggested fix |
|---|---|---|---|
| `GET /api/admin/moderation` | **5.8 s** with nothing else running; 44–60 s under load (one timed out) | Returns every author with a report in the last 7 days (4,143 here) and works out the ladder's next step for each with enough reporters (196 here, ~4 queries each); it also counts every feed exposure of the last 7 days for all authors. | Show the top 100 by unique reporters, paginate, and count exposures only for the listed authors; or let the moderation sweep store the numbers. Admin-only, so it hurts only when an admin keeps the page open. |
| `GET /api/users/rankings` | 0.85 s median with 25 people on the box | No index on `users.aura`: every call sorts all 100,000 accounts; then counts posts of the top 50 through the visibility filters. | `CREATE INDEX ix_users_aura ON users (aura DESC)`, and cache it for a minute like trending (it is public and the same for everyone but a shadowbanned account). |
| `GET /api/notifications`, `/count` | 80–100 ms median at 25 people | Index on `user_id` only; the list is sorted by time per call. | `CREATE INDEX ix_notifications_user_created ON notifications (user_id, created_at DESC)`. |
| `GET /api/users/{id}/profile` (own) | fine for a typical account (66 ms median after the fixes) | Loads all of a person's posts and saves, about 4 queries each: an account with 1,000 posts would need about 4,000 queries. | Page the lists and read per-post state in bulk, as the feed does. |
| Ranked feed sorts in dense, wide circles | 0.3–0.6 s | See 1.3. | Recent-posts window for trending, or a stored score. |
| `feed_exposures` | 3.8 million rows at 100,000 people, one row per person per post seen | Grows with every scroll; the moderation evidence reads it. | A retention job (the ladder only uses the last 7 days) or monthly partitions. |
| OAuth callbacks (`/api/auth/*/callback`) | not load-tested (OAuth was off) | `async` endpoints that use the synchronous database session, so their queries run on the event loop and pause the whole process while they wait. | Make them plain `def`, or run the database part with `run_in_threadpool` (as now done for the SMS webhook). |
| Pool timeout under extreme overload | 30 s, then HTTP 500 | Only reached far past capacity now (not at 400 simultaneous people). | Answer 503 with `Retry-After` for `sqlalchemy.exc.TimeoutError`, so clients and monitoring can tell overload from bugs. |

## 6. Fuzzing

`fuzz.sh` runs [Schemathesis](https://schemathesis.readthedocs.io) against the API's own OpenAPI schema: for each of the 64 testable operations (the 4 OAuth redirects are left out) it generates valid and deliberately invalid requests (wrong types, huge numbers, odd Unicode, control characters, missing fields), for 5 minutes as an ordinary person and 5 minutes as an admin, and fails on any 5xx answer.

**On the code as it was: about 24,000 generated requests, 2 server errors, both the same bug:** a NUL character (`\u0000`) in any text field (here a profile edit and a new post) reaches PostgreSQL, which cannot store NUL in text, and the API answered 500. The same happens with `%00` in a search. This was already listed as an open item after the October 7 pass.

**Fix:** input that the database refuses as data (a NUL character, a value too long for its column, a number out of range) is answered **422** with a clear message instead of 500, and still logged as a warning (`refuse_unstorable_input`, registered in `main.py`). A new test sends NUL in a profile edit, a search and a post; nothing is stored. **After the fix, the same 10 minutes of fuzzing: 12,888 requests as a person and 10,897 as an admin, 0 server errors.** (Most generated requests are rejected early, by validation, sign-in or missing ids, as they should be; Schemathesis lists those as warnings in the raw output in `results_2026-10-12/`.)

## 7. Deployment at 100,000 users: migrations, backfill, Aura worker

Rehearsed on the seeded database (`rehearsal.py`, `measure_backfill_batch.py`, `full_batch.py`):

| Step | Measured | What it means |
|---|---|---|
| Migrations 001–008 on an empty database, twice | OK, second run changes nothing | as before |
| Aura backfill (`python -m app.migrate_lifetime_aura --apply`) | 51 ms and 51 statements per profile: **about 86 minutes** for 100,000 | One-time. Acceptable if run off-peak; the receipts part alone done as one SQL statement took 70 s (`stress_test/bulk_receipts.sql`, kept as a reference, not used by the app). |
| One Aura batch, one process | 14.4 ms per profile: **about 24 minutes** for 100,000 | **Longer than the 15-minute interval.** With one worker process every profile would be published late, and later every interval. |
| One Aura batch, 2 processes (`--shard 0/2`, `--shard 1/2`) | **11.5 minutes** (691 s), 0 failures | Fits the interval. |
| Every profile's published Aura vs the independent recomputation | **100,000 of 100,000 equal** after the first batch; **101,332 of 101,332 equal** after all the test traffic | The worker computes what the rules say, also after races, storms, load and fuzzing. |
| Final batch after all the traffic, 2 shards | 101,332 profiles in 12.8 minutes, 0 failures | |

**Fix: the worker can now be sharded.** `python -m app.aura_worker --watch --shard i/K` publishes only the profiles whose id falls in share `i` of `K` (a CRC32 of the id, the same on every host); run K processes, `i = 0 … K-1`, and together they cover everybody exactly once. A batch that takes longer than the interval now logs a warning saying so and suggesting more shards. Two new tests check that the shards cover every profile exactly once and that the warning appears. On Aiven each statement also pays the network round trip, so measure one batch there (`python -m app.aura_worker` prints its duration now) and pick K so a batch takes well under 15 minutes. Longer term, publishing only profiles that received new receipts since the last interval would make a batch proportional to activity instead of to the number of accounts.

**Order to deploy this round:** nothing in the database changes (no new migration). Deploy the code, restart the API, and start the Aura worker with as many `--shard` processes as a batch needs (2 at 100,000 profiles on this machine).

**Optional: recount counters that may have drifted before this fix.** After everything, all 25 SQL invariants held on the test database except four counters damaged by the "before" storms on the old code (one post's `comment_count`: 22 for 164 comments; three poll options short by 16–24). The fixed code does not repair old drift. If your production database ever saw simultaneous comments or poll votes, this finds and fixes it (read the first query's output before running the second; your call, not run by me):

```sql
-- read-only: how many counters are off
SELECT (SELECT count(*) FROM posts p WHERE p.comment_count <> (SELECT count(*) FROM comments c WHERE c.post_id = p.id)) AS posts_off,
       (SELECT count(*) FROM poll_options o WHERE o.vote_count <> (SELECT count(*) FROM poll_votes v WHERE v.option_id = o.id)) AS poll_options_off;
-- fix
UPDATE posts p SET comment_count = (SELECT count(*) FROM comments c WHERE c.post_id = p.id)
 WHERE p.comment_count <> (SELECT count(*) FROM comments c WHERE c.post_id = p.id);
UPDATE poll_options o SET vote_count = (SELECT count(*) FROM poll_votes v WHERE v.option_id = o.id)
 WHERE o.vote_count <> (SELECT count(*) FROM poll_votes v WHERE v.option_id = o.id);
```

## 8. Every bottleneck and bug found, and what was done

| # | Area | Found | Severity | Fix | Verified by |
|---:|---|---|---|---|---|
| 1 | All write endpoints | Bursts of ~150+ simultaneous requests deadlocked threads against connections until the 30 s pool timeout; half of 300 same-second upvotes answered 500 | **High** | `ReleaseSessionRoute` on every router, async `get_db`, `release_connection` in sign-in, no-op paths roll back | race A200–A1000, B, C2, D; storms; new burst test (fails on old code) |
| 2 | Votes, saves, reports | A request that changed nothing kept the post's and author's row locks until it ended | High (part of 1) | Roll back at once | new NOWAIT lock test (fails on old code) |
| 3 | Comments | `comment_count` lost updates (22 counted for 164 comments) | **High** (data) | Counted in SQL | storm; new 16-thread test (fails on old code: 2 of 16) |
| 4 | Polls | Option counts drifted below the real votes; double tap could hit the unique key | **High** (data) | Poll row lock, counts in SQL | storm; new test |
| 5 | Blocks | Double tap → 500 | Medium | Per-person row lock | storm; new test |
| 6 | Conversations | Both people opening at once → 500 | Medium | Savepoint + re-read | storm; new test |
| 7 | Sign-up | Alias space of 98,900: slower with every account and an endless loop once full (around 100k accounts) | **High** at your target size | 5-digit numbers, ≤ 6 lookups, random fallback; retry on a same-instant collision | signup storm; new tests |
| 8 | Profile alias change | Taken between check and write → 500 | Low | 409 | new test |
| 9 | Business (ghost mode) | Registering/publishing answered 403 to a shadowbanned merchant, revealing the shadowban | Medium (privacy) | Owner told nothing; listings still hide it | features.py; new test |
| 10 | SOS SMS webhook | Database work on the event loop: paused the whole API process while waiting | Medium (safety path) | Runs on its own threads | new test |
| 11 | Any text input | A NUL character (`\u0000`, or `%00` in a search) → 500 (found by fuzzing; listed as open on 7 October) | Medium | Answered 422, logged | fuzz rerun; new test |
| 12 | Feed | JIT compilation: 3.4 s instead of 0.64 s for a wide dense feed | **High** (latency) | `SET jit = off` per connection | feed_knobs measurement; new test |
| 13 | Feed search | Poll join before the LIMIT: 13.4 s for a 20 km search | **High** | Polls read for the page only | feed_explain (80–120 ms) |
| 14 | Fresh feed | Sorted every post in the circle | Medium | Day / week windows, same pages | feed_explain; 2 new equivalence tests |
| 15 | Feed count | Counted every post in the circle on each first page; no-location count was a sequential scan of all posts | Medium | Capped at 1,000 with `total_posts_capped`; index scan that stops at the cap | feed_explain (0 sequential scans); new tests |
| 16 | Trending | 4.1 s; loaded a day (or a week, `?hours=168`) of posts as objects | **High** | Columns only + 1-minute cache (not for ghost mode) | load test (40 ms median); new test |
| 17 | Post detail | N+1: ~3 queries per comment | **High** | Batch loading | load test (105 ms median); new test |
| 18 | Aura worker | 24 min per batch at 100k > 15 min interval | **High** at your target size | `--shard i/K`, warning when late | full batch with 2 shards (11.5 min); 2 new tests |
| 19 | Admin moderation page | 5.8 s idle, up to 60 s under load | Low (admin only) | Reported (section 5.3) | |
| 20 | Rankings, notifications, own profile | Missing indexes / unbounded lists | Low–Medium | Reported (section 5.3) | |
| 21 | Ranked feed sorts | 0.3–0.6 s for dense wide circles | Medium | Reported (section 1.3) | |
| 22 | Aura backfill | ~86 min at 100k (one time) | Low | Reported (section 7) | |

## 9. Code changes

All in `apps/backend`. No new migration, no new dependency, no setting to change. The scoring rules (karma-v2.1) are untouched.

| File | Change |
|---|---|
| `app/database.py` | `tune_postgres_session` (JIT off on every PostgreSQL connection); async `get_db` that closes a still-open session on its own small thread pool; `ReleaseSessionRoute`; `private_limiter`; `refuse_unstorable_input` (422 for data PostgreSQL cannot store) |
| `app/main.py` | Registers `refuse_unstorable_input` for `sqlalchemy.exc.DataError` |
| `app/dependencies.py` | `release_connection`: the sign-in dependencies end their read before returning |
| `app/routers/*.py` (13 files) | `route_class=ReleaseSessionRoute` on every router |
| `app/routers/posts.py` | `comment_count` incremented in SQL |
| `app/routers/users.py` | Alias taken at the same instant → 409 instead of 500 |
| `app/routers/business.py` | `can_trade_as_owner`: ghost mode is not refused (and so not revealed) to the merchant |
| `app/routers/sos.py` | SMS webhook's database work on its own threads |
| `app/routers/trending.py` | One-minute cache per process, except for an account in ghost mode |
| `app/services/feed.py` | JIT-free plans; polls loaded per page; fresh windows; count capped at 1,000 (`stats.total_posts_capped`) through an index scan |
| `app/services/social.py` | Alias generator; sign-up retry; no-op vote/save/report roll back; block, poll and conversation races; trending columns only; post detail batch loading |
| `app/aura_worker.py` | `--shard i/K`; batch duration logged, warning when longer than the interval |
| `tests/test_spec_backend.py`, `tests/test_postgis_integration.py`, `tests/test_business.py`, `tests/test_aura_hardening.py` | 25 new tests (each written against a bug above; the key ones were run on the old code to see them fail) and one fix: the migration test expected 007 to be the last migration, which stopped being true with your 008 |

**Tests:** 291 tests (266 before). On SQLite: 223 pass, 68 skipped (they need PostgreSQL). With `SHEHERI_TEST_POSTGRES_URL` set to a local PostgreSQL 16 + PostGIS 3.4: all 291 pass. No new lint warnings (pyflakes).

**One visible API change:** the feed's `stats.total_posts` now stops at 1,000 (`stats.total_posts_capped` is `true` when there are more). The current frontend does not display it. If you ever want the exact number back, set `COUNT_CAP` in `services/feed.py` to a large number.

## 10. How to run it yourself

Everything runs against a **local throwaway database whose name must end in `_test`** (the scripts refuse anything else) and a local API process. Nothing reads `.env` or talks to Aiven. Linux, macOS or WSL (the two shell scripts are bash; on Windows run them in WSL).

```bash
# 1. PostgreSQL 16 with PostGIS 3 (and shared_preload_libraries = 'pg_stat_statements'
#    for the load test's slow-query list); an empty database for the test
createdb sheheri_load_test          # user/password sheheri/sheheri by default, or set STRESS_DB_DSN

# 2. Python: the backend's own dependencies plus httpx, PyJWT and cryptography
cd stress_test
python3 -m pip install -r ../apps/backend/requirements.txt httpx pyjwt cryptography

# 3. Data: 100,000 people, 300,000 posts (about 5 minutes, 3 GB); --scale 0.01 for a 2-minute trial
python3 seed.py --scale 1.0
psql postgresql://sheheri:sheheri@127.0.0.1:5432/sheheri_load_test -f bulk_receipts.sql   # Aura receipts for the seeded votes
python3 checks.py --label seeded                  # 25 invariants on the fresh data: expect "violations: none"

# 4. The API (2 processes, pool 10+10 each, moderation sweep every minute)
bash server.sh start 2 10 10 1

# 5. The tests
python3 feed_explain.py --label feed_plans        # every feed query under EXPLAIN ANALYZE
python3 race_aura.py run A50 A100 A200 A300 A600 A1000 B C C2 D E F G
STORM_LABEL=run python3 storms.py
python3 features.py run
python3 loadgen.py --stages 25:120,50:120,100:180,200:180,400:180 --think 1.0 --label ramp
SCHEMATHESIS=schemathesis bash fuzz.sh 300       # pip install schemathesis first
AT=$(python3 full_batch.py 2 | tail -1)           # one Aura batch of everybody at a fixed time, 2 shards
python3 checks.py --aura-at "$AT" --label after    # invariants + every profile's Aura vs the rules

bash server.sh stop
```

Results go to `stress_test/results/` (git-ignored, as are the throwaway session secret and DM key the scripts create on first use). This packaged copy was itself run once from the repository layout on a small database (seed, checks, all 241 feature checks, two races, two storms, a short load) before delivery. The numbers in this report are in `stress_test/results_2026-10-12/`.

## 11. Limits of this test

- **Not Aiven.** One 2-vCPU machine ran PostgreSQL, the API and the load generator together. On Aiven every query also pays the network round trip, the CPU is separate from the API's, and a connection pooler (if you use one) changes connection behaviour. Throughput numbers here are for before/after comparison, not capacity planning. Run `feed_explain.py` and one Aura batch against a copy of production before trusting a number.
- **Simulated people.** The traffic mix (about 70 % reading: feeds, posts, profiles, notifications, the map; 30 % writing) is a guess. Real usage will differ, especially how often people search, open trending and use wide radii.
- **Seeded data.** Distributions are made up (five cities, clustered, recent posts denser). A real city with a few very popular places may have hotter spots.
- **Not covered:** real Web Push delivery (replaced by a recorder), OAuth sign-in against Google/GitHub (switched off), media storage at volume, the frontend (round 2 tested it: section 12), and protection against coordinated fake-account rings (the caps limit what such a ring earns; they do not stop it).
- **Fuzzing** checks that no generated request causes a server error; it does not judge whether an answer is the right one (the feature checks do that for the flows they cover).

## 12. Round 2 (13 October): security, privacy and the web app

The first round tested load. This one looked for everything else, in three parts:

1. **A security and privacy audit of the backend**, every file read, and every finding reproduced against the real application before it was counted.
2. **The web app (`apps/frontend`) tested end to end in a real browser**: Chromium driven by Playwright, two and three people at once in separate browser sessions, against the API and the 100,000-person database. `stress_test/e2e_browser.py` has 32 checks; each states what a person should get and records what the page did, with the console errors, uncaught exceptions and failed API calls seen on the way.
3. **Dependency audits**: `pip-audit` for the backend, `npm audit` for the web app.

Everything found was fixed, with tests. The product-level changes are listed with how to undo each in 12.4.

### 12.1 In short

| | Before | After |
|---|---|---|
| Browser checks (`e2e_browser.py`, 32) | 6 pass | 32 pass |
| Where an anonymous post was written, from 3 public feed requests | found to **5.5 m** in the browser test (0.02 m through the API) | about **190 m** off: only a ~250 m grid point is stored |
| The Google name (or GitHub login) of a signed-in account | in the JSON of every post, comment and message, for anybody | never stored, never sent |
| A banned account reloads the page | gets a brand-new account | sees "This account is suspended" |
| An anonymous identity | ended silently 7 days after the first visit, for good | renewed while it is used; 90 days of absence; a notice if it ends |
| "Sign out" on an anonymous account | destroyed it, one click, no warning | only offered to accounts that can sign back in |
| First Google/GitHub sign-in | created a new, empty account; the old alias was lost | linked to the alias in use |
| Block | one way: the blocked person could still comment, vote, save and notify | both ways, refused, no notifications |
| Rate limits behind one network address (a campus) | one bucket for everybody: 10 posts a minute for the whole campus | per account |
| New anonymous accounts | unlimited | 60 a minute, 1,000 an hour per address (setting) |
| Backend dependencies with published vulnerabilities | 40 advisories (PyJWT 16, Authlib 10, python-multipart 7, Starlette 6, python-dotenv 1) | none (`pip-audit`) |
| Web app dependencies (`npm audit`, production) | 7 (axios, form-data, follow-redirects, nanoid, source-map-js, Next's PostCSS) | 2, both Next 15's bundled PostCSS (build time; needs Next 16) |
| Backend tests | 291 | 315 |

### 12.2 What was found

Ranked by harm. "Browser" means seen in the browser test, "API" through the HTTP API, "code" by reading and confirmed with a test.

**Critical**

1. **Anyone could find where an anonymous post was written, often a home** (API, browser). A post without a listed place stored the exact GPS fix the composer sent (the feed area, which is the raw "Use my location" fix and stays in the browser for good). The coordinates themselves were hidden, but the feed returned `distance_m` to 0.1 m from any point a stranger chose, without signing in. Three requests from three points and a little geometry: 0.02 m through the API, 5.5 m in the browser test; with the radius filter alone (never reading `distance_m`) 48 requests found it to 0.38 m. *Fix:* the composer rounds the area to a grid of 0.0025° (about 280 m by 250 m) before sending; the server stores only that grid point for any post without a listed place (whatever a client sends), migration 009 rounds the 271,521 such posts already stored (20 s at 100,000 people), and the distance to such a post is given in 50 m steps, shown as "~450 m". Posts at a listed place keep exact positions: those places are public. Result: the same three requests now land about 190 m from the author, on the grid point (`e2e_browser` C05/C06, two backend tests and two PostGIS tests).
2. **The real name of every Google-linked account was public** (API). OAuth sign-in wrote the Google display name (or the GitHub login) into `users.username`, and every post, comment, notification and message sent `username` and `age` to anybody. The app never displayed them, but any client could read them. *Fix:* those fields are only in the account's own record now (`/users/me`, `/auth/me`, the own profile), and sign-in no longer stores the provider's name. Names stored before stay in the database but are no longer sent anywhere (to delete them: `UPDATE users SET username = NULL WHERE google_sid IS NOT NULL OR github_sid IS NOT NULL;`).

**High**

3. **A ban lasted until the next reload** (browser). `/users/me` answered 403, the app treated any error as a first visit and called sign-up, and sign-up (which ignored a banned cookie) issued a fresh account. *Fix:* sign-up answers 403 to a banned account's cookie; the app tells 401 (no session) from 403 (suspended) and shows a suspended screen.
4. **Anonymous identities were lost in three ways** (browser). The session expired 7 days after the first visit however active the person was, and the app then created a new account without a word (alias, posts, Aura and messages gone, with no way back for an account without Google/GitHub). "Sign out", shown to everyone, did the same in one click. And a first Google sign-in created a second, empty account instead of keeping the one in use. *Fix:* sessions are renewed once a day while used and last 90 days (`JWT_TTL_DAYS`); if one does run out the app says so and names the old alias; "Sign out" is only offered to accounts with Google or GitHub linked; a first sign-in is linked to the account in use. Cancelling Google's consent screen used to end on an API error page; it now returns to the login page with a message.
5. **Accounts could be created without limit** (API: 200 in a row from one address). That made ban evasion free and report brigading cheap: for an author with a small audience, reports from 5 accounts older than 24 hours are enough for the automatic moderation ladder to step up. *Fix:* 60 a minute and 1,000 an hour per address (`BOOTSTRAP_RATE_LIMIT`), generous for a campus behind one address. **This slows a script down; it does not stop a determined person with many addresses** (12.6).
6. **Everyone behind one network address shared one rate-limit bucket** (code). Limits were counted per IP address, and a campus, an office or a mobile carrier puts many people behind one: on such a network 10 posts, 20 comments and 30 votes a minute were the limit for all of them together. *Fix:* signed-in requests count per account; requests without a session (sign-up, OAuth) per address. Saves, blocks, post views, notification reads, SOS presence and push registration had no limit at all and now have one.
7. **Dependencies with published vulnerabilities** (pip-audit, npm audit): Authlib 1.3.2 (OIDC ID-token validation, JWS and CSRF issues), PyJWT 2.9.0, python-multipart 0.0.9 (several request-parsing denial-of-service bugs, reachable through image upload), Starlette 0.47.3 (a `Range` header that costs quadratic CPU on `/uploads/`, Host header handling), axios (unused, 35 advisories). *Fix:* FastAPI 0.116.1 → 0.143.0 with Starlette 1.7.0, Authlib 1.6.12, PyJWT 2.15.1, python-multipart 0.0.32, python-dotenv 1.2.4; axios removed; `npm audit fix` for the rest that has a compatible fix. **The FastAPI upgrade silently undid round 1's main fix**: version 0.14x builds a separate copy of each route when a router is included, so `ReleaseSessionRoute` stopped releasing sessions and the burst deadlock of section 2 would have come back. The test written for it in round 1 caught this; the route class now works with both versions (the whole suite passes on both, and the 1,000-vote race passes on the new one).

**Medium**

8. **A post could make every reader's browser call a stranger's server** (API, browser). `image_url`, `media_url` and `profile_image` accepted any text (`https://tracker.example/pixel.gif?u=…`, `javascript:…`, 4,000 characters), and the app showed it as an image or a link: a tracking pixel that tells its owner who read which post, from which address, when. *Fix:* only this API's `/uploads/…`, the configured Cloudinary account, and hosts listed in `MEDIA_URL_HOSTS`; the app shows only those (plus the demo's Unsplash photos).
9. **Unsafe defaults for production** (code): cookies without `Secure`, `localhost:3000` always trusted by CORS with credentials, demo data and a demo **admin** account seeded into any empty database. *Fix:* `COOKIE_SECURE=auto` (on for an https `FRONTEND_BASE_URL`), the localhost origins only for http development, `AUTO_SEED_DEMO=auto` (SQLite only).
10. **A block worked one way** (API, browser): blocked people still read the blocker's posts, commented, voted, saved, and each of those reached the blocker as a notification; nothing in the app could undo a block. *Fix:* a block hides both people from each other and refuses those actions (and replies to the blocker's comments, and messages in both directions); the profile lists blocked people with an Unblock button.
11. **No security headers on the web app** (browser): no Content Security Policy, no protection against framing (Block, votes and Sign out are one tap: clickjacking), no `nosniff`, `X-Powered-By: Next.js`. *Fix:* in `next.config.ts`; the browser test checks the headers, that no page logs a policy violation, and that the map still runs under the policy.
12. **Messages from a shadowbanned account arrived** (API): only their notification was hidden. *Fix:* they are kept for the sender (who sees them as sent) and never shown to the recipient.
13. **A poll vote did nothing visible, and reactions spammed notifications** (browser): no page wired the poll's update, and the answer did not say which option was chosen, so the vote only showed after a reload; every tap of a poll option, every save after an unsave and every upvote after taking one back sent the author another notification (5 taps on save: 3 "saved your story"). *Fix:* the poll card keeps its own state and shows errors; the answer carries the choice; one notification per person per item.

**Low, all fixed**

14. Reply and comment-vote notifications opened "Post not found" (they linked to `/post/<comment id>`); place and Aura notifications went to the home page.
15. Pages of free-text places showed `E2E%20Chowk` as their title and no posts.
16. Enter twice in a chat sent the message twice (also Enter while a Hindi keyboard was composing a word); a message over 1,200 characters, or a blocked recipient, failed with nothing on screen; a wrong chat link showed an empty, usable chat; the input and the send button had no accessible names.
17. A failed load looked like an empty inbox, an empty notification list or an empty stats page.
18. With site storage blocked (some privacy settings), the theme switch threw, the error page contained the same switch, and the app crashed in a loop ("Maximum update depth exceeded").
19. "Try again" after an expired feed cursor (24 h) resent the same cursor forever.
20. A failed photo upload kept its preview, and the post was published without the photo.
21. Text limits differed from the server's (reply 1,800 against 1,200; place and poll options none), so people saw raw validation errors; error messages now read like sentences.
22. Three untranslated keys on `/search`; `/search` asked for the location as soon as it opened; blocking someone there did not refresh the results.
23. On a 375 px phone the rankings cut off Aura and Posts, and a long alias was cut off on public profiles.
24. The duplicate-place warning could be skipped by submitting within half a second; the form now uses the duplicate-checked endpoint.
25. If the browser does not keep the session cookie (API on another site, strict tracking protection), every write failed and every visit made a new account; the app now says so. `NEXT_PUBLIC_API_BASE_URL` with a trailing slash broke every call.
26. Uploads to Cloudinary ran on the event loop (every other request of that process waited); an upload was read whole into memory before its size was checked; the OAuth callbacks ran their database work on the event loop.
27. Poll options over 120 characters came back as "cannot be stored (NUL character)" on PostgreSQL; tags had no length limit.

**Performance, from 5.3's "measured but not changed"**

| Endpoint (100,000 people) | Before | After | What changed |
|---|---|---|---|
| `GET /api/users/rankings` | 484 ms median (25 people at once) | 48–50 ms median (25 people at once) | index on `users.aura`, one-minute cache like trending |
| Own profile, account with 44,427 posts | about 4 queries per post | 0.8–0.9 s | state read in bulk; newest 100 posts and saves listed, full counts shown |
| Own profile, typical account (1–40 posts) | 22–28 ms to build (median of 150) | 23–25 ms | |
| `GET /api/notifications` (account with 34,945) | sorted per call | 76–80 ms | index `(user_id, created_at)`; one `UPDATE` for "mark all read" |
| `GET /api/admin/moderation` | 5.8 s, all 4,143 reported authors | 2–3 s for a page of 25 | paged, most reporters first, views counted for the page only |
| Pool exhausted | 500 after 30 s | 503 with `Retry-After` | |

The admin page is still slow for the seeded worst cases (one seeded account had 140,000 views in a week); the ladder's audience count per author is the cost. Storing those numbers during the moderation sweep would remove it.

### 12.3 Verified

| | Result |
|---|---|
| Backend tests | 315 (291 + 24 new), on SQLite with FastAPI 0.116.1 and with 0.143.0. 23 of the 24 new ones fail on the round-1 code; the other one guards a choice made here (a block must not silence a moderator's notice). Also run on your computer after delivery (Python 3.10, FastAPI 0.116.1, your `.env`): 315 OK, 70 skipped |
| PostgreSQL + PostGIS suite | 58 of 58 (FastAPI 0.143.0), including migration 009 run twice and the location rounding through PostGIS |
| Browser checks | 32 of 32 (6 of 32 on the code as it was; table below) |
| Feature and permission checks (`features.py`) | 242 of 242 (round 1's 241 and one more step for the place edit) |
| Same-second upvote races (section 2) | all of A300, A1000, B, C, C2, D, E, F, G correct: 300 upvotes in 6.9 s, 1,000 in 28–30 s, 0 deadlocks, published Aura equal to the independent recomputation |
| Storms (section 3) | all 10 correct, no server error |
| Mixed traffic (section 5) | 25 people: 22.8–24.9 requests/s, median 94–109 ms, p95 468–532 ms, no error (round 1: 23.7, 86, 477 ms; FastAPI 0.116 on the same code: 24.6, 90, 464 ms). 100 people: 26.1 requests/s, no error (round 1: 24.6). No slowdown beyond this machine's run-to-run noise |
| Fuzzing, every route | 9,572 generated requests as a person and as an admin on the final code (and 11,451 before the dependency upgrade): 0 server errors |
| Migration 009 at 100,000 people | 20.3 s: 271,521 posts rounded (all on the grid afterwards, every `location` equal to its rounded coordinates), two indexes built |

**Browser checks, one by one** (`stress_test/results_2026-10-13/e2e_browser_*.md` has what each page showed):

| | Check | Before | After |
|---|---|---|---|
| C01 | First visit creates an alias that survives a reload | pass | pass |
| C02 | An active person's session is renewed (sliding expiry) | fail | pass |
| C03 | After an expired session the person is told they got a new alias | fail | pass |
| C04 | Composer publishes a post with a poll | pass | pass |
| C05 | The composer does not send the exact GPS fix of an unlisted place | fail | pass |
| C06 | Three strangers cannot pin down where an anonymous post was written | fail | pass |
| C07 | Public post payload does not carry the account's real name | fail | pass |
| C08 | A neighbour sees the post in the nearby feed | pass | pass |
| C09 | Upvote and comment from another person | pass | pass |
| C10 | Voting in a poll shows the choice and the results at once | fail | pass |
| C11 | Tapping the same poll option twice notifies the author once | fail | pass |
| C12 | Saving and unsaving repeatedly does not spam the author | fail | pass |
| C13 | Reply and comment-vote notifications open the post | fail | pass |
| C14 | Tapping a free-text place opens its posts | fail | pass |
| C15 | Pressing Enter twice sends one message | fail | pass |
| C16 | A message over 1,200 characters is stopped with a clear message | fail | pass |
| C17 | Message box and send button have accessible names | fail | pass |
| C18 | A wrong conversation link shows an error, not an empty chat | fail | pass |
| C19 | Someone you blocked cannot reach you with comments, votes or notifications | fail | pass |
| C20 | The profile page lists blocked people and can unblock them | fail | pass |
| C21 | Sign out does not silently destroy an anonymous identity | fail | pass |
| C22 | A banned account is told so and does not get a fresh account on reload | fail | pass |
| C23 | Web pages send basic security headers | fail | pass |
| C24 | Rankings and a long alias fit a 375 px phone screen | fail | pass |
| C25 | No untranslated string keys on /search | fail | pass |
| C26 | The app works when the browser blocks site storage | fail | pass |
| C27 | A failed load shows an error with retry, not an empty list | fail | pass |
| C28 | 'Try again' after an expired feed cursor reloads the feed | fail | pass |
| C29 | A failed photo upload removes its preview | fail | pass |
| C30 | Text limits in the app match the server's | fail | pass |
| C31 | Every page loads without a script error or a server error | pass | pass |
| C32 | The map runs under the page's security policy | pass | pass |

Timings vary on this 2-core machine from run to run; the first run after a restart was up to a third slower (A300 in 24 s cold, 7.3 s warm), so each was run at least twice. Round 1's caveat stands: these are before/after comparisons on one small machine, not production capacity.

### 12.4 Product-level changes, and how to undo each

| Change | Why | To undo |
|---|---|---|
| Posts without a listed place are stored on a ~250 m grid; their distance is shown in 50 m steps ("~450 m"); the composer rounds before sending | 1 | New posts: `coarse_point` in `routers/posts.py`, `coarseLocation` in `app/post/new/page.tsx`, `coarse_distance` in `services/feed.py`. A coarser grid: `LOCATION_GRID_DEGREES` (and the same in migration 009 / `lib/api.ts`). **Rows rounded by migration 009 cannot be restored.** |
| `username` and `age` only in the account's own record; OAuth stores no name | 2 | `serialize_user(..., private=True)` in `services/social.py` |
| First Google/GitHub sign-in keeps the anonymous account in use | 4 | `_signed_in` in `routers/auth.py` |
| Sessions renewed daily, 90 days | 4 | `JWT_TTL_DAYS=7`; remove `renew_session_if_due` calls in `routers/users.py` |
| "Sign out" only for Google/GitHub-linked accounts | 4 | `canSignOut` in `components/app-shell.tsx` |
| Blocks work both ways | 10 | `get_blocked_ids` in `services/social.py` (one query, both directions) |
| Messages sent from ghost mode are not delivered | 12 | `hidden` in `send_direct_message` |
| Rate limits per account; sign-up limited per address | 5, 6 | `key_func` in `rate_limit.py`; `BOOTSTRAP_RATE_LIMIT` |
| Images only from uploads, Cloudinary and `MEDIA_URL_HOSTS` | 8 | add hosts to `MEDIA_URL_HOSTS` and `NEXT_PUBLIC_MEDIA_HOSTS` |
| One notification per person per item for saves and upvotes; a poll vote notifies once | 13 | `already_notified` in `services/social.py` |
| Own profile lists the newest 100 posts and saves | performance | `PROFILE_LIST_LIMIT` |
| Admin moderation evidence in pages of 25 (`?limit=`, `?offset=`, `candidates_total`, `next_offset`) | performance | `?limit=200` |
| Rankings cached for a minute | performance | `RANKINGS_CACHE_SECONDS` in `routers/users.py` |
| `COOKIE_SECURE=auto`, `AUTO_SEED_DEMO=auto`, localhost CORS origins only for http | 9 | set the variables explicitly |
| Security headers and Content Security Policy | 11 | `headers()` in `next.config.ts` (add a host there when you add an outside service) |
| `/search` uses the chosen feed area instead of asking for the location on open | 22 | `app/search/page.tsx` |
| The web app's default API address is `http://localhost:8000/api` (was `127.0.0.1`, which does not share cookies with `localhost:3000`) | 25 | `.env.local` |

### 12.5 How to deploy round 2

Backend first: the new web app relies on fields the new API adds (with the old API, linked accounts would not see "Sign out").

1. Back up the Aiven database.
2. `cd apps/backend && python -m pip install -r requirements.txt` (or `uv sync`; `pyproject.toml` now lists the same packages as `requirements.txt`, it used to miss half of them).
3. `python -m app.migrate`, read it, then `python -m app.migrate --apply` (009; irreversible rounding, 20 s for 300,000 posts here).
4. Server settings: `FRONTEND_BASE_URL=https://…`, `CORS_ORIGINS` = exactly the site, `AUTO_SEED_DEMO=false` (or unset). The new ones (`JWT_TTL_DAYS`, `COOKIE_SECURE`, `BOOTSTRAP_RATE_LIMIT`, `MEDIA_URL_HOSTS`) have safe defaults; see `.env.example`. **Your local `.env` sets `JWT_TTL_DAYS=7`**, and a value there wins over the new default of 90: delete that line (and on the server too, if it is set there), otherwise an anonymous identity still ends after a week away. Sessions are renewed every day they are used either way.
5. Web app: `npm install` (axios removed, lock file updated), `NEXT_PUBLIC_API_BASE_URL` set to the https API **on the same site** as the app (`sheheri.app` + `api.sheheri.app`; two different hosting domains cannot share the session cookie), build, deploy.
6. After deploying, by hand: sign in with Google once (OAuth was only tested with a stand-in provider here), open Explore (the map was tested with a stand-in style: the sandbox has no internet) and post a photo (Cloudinary was not configured here).

Existing sessions keep working and are renewed on the next visit.

### 12.6 Not fixed, for you to decide

- **Fake-account rings.** The sign-up limit slows one machine down. Five accounts aged 24 hours can still, over a few days, move an author with a small audience up the ladder to ghost mode, and anyone with many addresses can make accounts. Real protection needs a cost per account: phone OTP, a captcha such as Cloudflare Turnstile, or device attestation; or require a moderator for any step against a small audience (`MODERATION_AUTO_MAX_STEP=warning`).
- **SOS has no screen in the app.** Nothing registers SOS presence or push, so an SMS alert is accepted and reaches nobody. Do not advertise SOS until that is built.
- **No admin screen for reports and moderation** (API only; the app has screens for places and businesses).
- **Next.js 16**: the two remaining `npm audit` findings are in the PostCSS bundled with Next 15, used at build time on your own CSS; the fix is a major upgrade. The lint tool's findings (`eslint-config-next`) are development-only.
- **Rate-limit counters live in each process's memory**: with several workers or instances a limit applies per process. With more than one instance, give slowapi a Redis store.
- **The location grid is fixed**: someone who always posts from home reveals the ~250 m cell of their home. That is the chosen trade-off between privacy and a useful 500 m radius; 0.005° (~500 m) would hide more and make the smallest radius less precise.
- **Not covered by tests here:** real Google/GitHub sign-in, the real map tiles under the new security policy, Cloudinary uploads, Safari (only Chromium was driven). Check them once after deploying.
- Smaller: `feed_exposures` still grows without a retention job (3.8 million rows at 100,000 people); Explore's defaults still point at IIT Jodhpur; six dependencies the web app never imports (swr, zustand, leaflet, react-leaflet, @types/leaflet, @googlemaps/js-api-loader) could be removed; on a first visit the feed sends one request with a cursor made before the new account existed and gets a 400 (harmless, the feed reloads).

### 12.7 Changed files

Backend (`apps/backend`): `app/config.py`, `app/database.py`, `app/dependencies.py`, `app/main.py`, `app/models.py`, `app/rate_limit.py`, `app/schemas.py`, `app/spatial.py`, `app/routers/{auth,media,messages,moderation,notifications,posts,sos,users}.py`, `app/services/{feed,media_service,social}.py`, `migrations/009_privacy_and_indexes.sql` (new), `tests/test_privacy_and_safety.py` (new), `tests/test_postgis_integration.py`, `tests/test_social_explore.py`, `requirements.txt`, `pyproject.toml`, `uv.lock`, `.env.example`, `README.md`.

Web app (`apps/frontend`): `lib/{api,use-feed,use-viewer,viewer-context,strings}.ts(x)`, `components/{app-shell,comment-thread,place-autocomplete,place-form,poll-card,post-card,theme-toggle}.tsx`, `app/page.tsx`, `app/globals.css`, `app/login/page.tsx`, `app/messages/page.tsx`, `app/messages/[conversationId]/ConversationClient.tsx`, `app/notifications/page.tsx`, `app/place/[placeId]/PlaceDetailClient.tsx`, `app/post/new/page.tsx`, `app/post/[postId]/PostDetailClient.tsx`, `app/profile/page.tsx`, `app/profile/[userId]/ProfileClient.tsx`, `app/rankings/page.tsx`, `app/search/page.tsx`, `app/stats/page.tsx`, `next.config.ts`, `package.json`, `package-lock.json`, `.env.example`, `README.md`.

Test harness (`stress_test`): `e2e_browser.py` (new), `features.py` (finds its place edit even when the review queue is long). Results in `stress_test/results_2026-10-13/`.

To run the browser test: start the API (`bash server.sh start`) and the web app built with `NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api` (`npm run build && npm start`), then `pip install playwright && playwright install chromium` and `python3 e2e_browser.py --label mine`. It bans one throwaway account in the test database (C22).

## 13. Round 3 (14 October): India, attacks, the database, production

You asked for four things in this round: Indian real-world conditions, attack and abuse testing, production readiness (deployment, database limits, logs, backups, account deletion, the DPDP Act), and the features that were missing; and a stress test of the database itself, to see whether it stays right. Same method as before: the 100,000-person database, the real API and web app, every finding reproduced before it was counted, every fix with a test, and a "before" run on the code as it was wherever that was possible.

New scripts in `stress_test/`: `db_chaos.py` (PostgreSQL killed in the middle of the load), `attack_probe.py` (14 attacks), `e2e_india.py` (17 browser checks of Indian conditions), `e2e_webkit.py` (Safari's engine), `rate_limit_workers.py`, `backup_drill.sh`. Results in `stress_test/results_2026-10-14/`. As before, the timings come from a 2-core test machine: compare before with after, do not read them as production capacity.

### 13.1 In short

| | Before | After |
|---|---|---|
| A phone photo's GPS position, phone model and time | kept in the stored file: anyone opening a post's photo could read where it was taken | removed; every photo is re-encoded, and shrunk in the browser first (7.7 MB → 730 KB) |
| PostgreSQL killed in the middle of 64 writers | no acknowledged write lost, but 1,668 plain-text 500s (the web app reads them as "offline") and 1,029 broken connections | no write lost; 924 × 503 with `Retry-After` while it was down and no other error; writes again 0.03 s after it was back |
| Sign-up limit with `X-Forwarded-For` written by the client (`--forwarded-allow-ips '*'`) | 120 of 120 accepted from one machine | `TRUSTED_PROXY_HOPS=1`: 60 accepted, 60 refused |
| Sign-up limit with 2 API processes, a new connection each time | 120 of 150 accepted (limit 60) | `RATE_LIMIT_STORAGE_URI=redis://…`: 60 of 150; Redis stopped half way: no error |
| Search for a rare word / a Hindi word (300,000 posts) | 1.5 s / 1.5 s, every post read | 0.06 s / 0.06 s (trigram index) |
| Search for 2 letters / for `%` | 2.4 s / matched every post | a hint to type 3 letters / `%` is a plain character |
| Aliases "admin", "Sheheri_Official", a Cyrillic copy of an existing alias, one with a zero-width space, a right-to-left override | all accepted | refused |
| A 30 MB request body | read and parsed (0.4 s of server time each) | 413 before it is read |
| Attack probes (`attack_probe.py`) | 5 of 14 safe | 14 of 14 |
| India browser checks (`e2e_india.py`) | 8 of 15 (the other 2 features did not exist) | 17 of 17 |
| WebKit, Safari's engine (`e2e_webkit.py`) | 6 of 6 | 6 of 6 |
| 100 people, connection cap of 25 (Aiven's smallest plans) | default pools (10 + 10 per process, 2 processes): 373 of 2,049 requests refused | pools within the cap (5 + 3, 2 processes): 1 of 1,922 (one statement over 15 s on this machine) |
| Through an Aiven connection pool (PgBouncer, transaction mode) | 26 of 1,456 requests failed ("prepared statement does not exist") | `DB_TRANSACTION_POOLER=true`: 0 of 1,525 |
| Delete your own post or comment, delete your account, download your data, a screen for reports | none (reports by API only) | built |
| Backend tests (all of them with PostgreSQL) / PostGIS suite | 315 / 58 | 353 / 65, on both FastAPI versions |
| Dependency audits | pip-audit 0; npm audit 2 (Next's bundled PostCSS) | pip-audit 0 (52 packages, Pillow 12.3.0 included); npm audit 0 |

### 13.2 What was found

Ranked by harm. "Browser" = seen in the browser tests, "API" = through HTTP, "DB" = in the database tests, "code" = by reading, then confirmed with a test.

**Critical**

1. **Every phone photo said where it was taken** (API, browser). Uploads were stored byte for byte, and a phone photo carries EXIF data: the GPS position (often a home, to a few metres), the phone's make and model, and the time. Anyone who opened a post's photo could read them; on Cloudinary the original file keeps them too (only transformed copies drop them). *Fix:* `services/images.py` re-encodes every upload with Pillow: the orientation is applied, everything else dropped, at most 2,048 px, JPEG quality 85; animations up to 120 frames; images over 40 megapixels (a "decompression bomb") refused; a file that is not really an image, such as a GIF that is also a script, refused (415). The web app shrinks a photo to 1,600 px before sending it: a 7.7 MB phone photo now uploads as 730 KB in 24 s on 3G, where it timed out after 4 minutes. **Photos stored before this update still carry their position**: `python -m app.strip_photo_metadata` counts them and `--apply` removes the metadata without touching the pixels, on the server and on Cloudinary (13.7).

**High**

2. **Per-address limits could be reset with a header** (API). With uvicorn's `--forwarded-allow-ips '*'`, a common recipe for running behind a proxy, the address comes from the first entry of `X-Forwarded-For`, which the client writes itself: 120 of 120 sign-ups from one machine. Without proxy headers behind a proxy the opposite happens: everyone shares the proxy's address, and one script uses up the sign-up limit for the whole country. *Fix:* `TRUSTED_PROXY_HOPS`, the address the outermost trusted proxy saw.
3. **Each API process counted the limits on its own** (API). With `--workers 2` a script that opens a new connection per request got 120 sign-ups a minute through instead of 60; more processes or servers, more. *Fix:* `RATE_LIMIT_STORAGE_URI=redis://…` (Redis or Valkey) shares the counters. If Redis goes away the limits fall back to each process instead of failing requests: Redis stopped in the middle of 80 requests, 80 answered, and the counters were shared again once it was back (60 of the next 100 from one address).
4. **A database outage looked like "no internet"** (DB, browser). While PostgreSQL was down or restarting, or when a statement ran too long, the API answered a plain-text 500 without CORS headers, which a browser reports as a network failure, and closed the connection after each one: 1,668 × 500, 1,014 `ReadError` and 15 `RemoteProtocolError` in the crash test. *Fix:* JSON 503 with `Retry-After: 5` and the CORS headers; the web app says to try again. `GET /api/ready` checks the database, for the host's health check.
5. **A slow query could hold a connection for good** (code, DB). There was no statement timeout; with your `.env`'s pool of 2 + 1 connections, three stuck requests stop the API. *Fix:* `statement_timeout` 15 s and `idle_in_transaction_session_timeout` 60 s on every connection (`DB_STATEMENT_TIMEOUT_MS`, `DB_IDLE_TRANSACTION_TIMEOUT_MS`); migrations lift the limit for themselves.
6. **Messages became unreadable without `ENCRYPTION_KEY`** (code, API). Without the setting each API process made up its own key: with 2 workers half of all direct messages could not be read, and after a restart none. It was only a warning. *Fix:* the API refuses to start on PostgreSQL without it.
7. **Search could keep the database busy at will** (API). `%` and `_` worked as wildcards (searching `%` matched every post), a 7,000-character search was accepted, and a rare word or two letters read all 300,000 posts (1.5–2.4 s each): a few people typing could load the database. *Fix:* those characters are plain text, at most 100 characters, at least 3 letters or digits in a row (the web app shows a hint before that), a trigram index (migration 010), and the feed's post count no longer switches that index off (it did for every search, found in the final run: 0.4 s of every search was a count reading all posts). A rare word or a Hindi word now takes 0.06 s for the whole request.
8. **Aliases could pose as staff or as someone else** (API). "admin", "Sheheri_Official", "Moderator", a case variant of an existing alias, a copy with one Cyrillic letter, a copy with a zero-width space, a right-to-left override and control characters were all accepted. *Fix:* `text_rules.py`: staff words refused, one script per alias, invisible characters refused, and an alias that equals an existing one once case and separators are ignored counts as taken (409).
9. **Deleting an account erased what Indian law asks to keep** (code). As first built in this round (13.4), deleting an account erased everything at once, including the sign-in details and the text of posts a moderator had just removed. India's IT Rules 2021 ask an intermediary to keep a user's registration details for 180 days after the account ends, and removed content for 180 days for investigations. *Fix:* a sealed record (13.6).
10. **A post was stored twice on a weak signal** (browser). When the answer to "Publish" was lost, tapping again published a second copy. *Fix:* the web app sends an `Idempotency-Key` with each post, comment and message; the API keeps it for 7 days (`request_receipts`) and answers a repeat with what it stored the first time.

**Medium**

11. **A Hindi word was not found when typed on another keyboard** (browser). The same word can arrive in two Unicode forms (a nukta letter such as ज़ as one character or as two). *Fix:* all text is stored in one form (NFC); migration 010 converts what is already stored.
12. **Huge request bodies were read in full** (API): a 30 MB JSON body was parsed before validation refused it. *Fix:* 1 MB for JSON, 9 MB for uploads, refused with 413 before reading.
13. **Invisible and direction-changing characters were stored** (API): a right-to-left override makes "txt.exe" display as "exe.txt"; terminal escape codes went into posts. *Fix:* removed from all text (the joiners Indian scripts need for conjuncts are kept).
14. **No security headers on API answers, and uploads served as whatever their name said** (API). *Fix:* `nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` and a Content Security Policy that allows nothing on API answers; a sandbox policy on `/uploads/`.
15. **Strangers could be messaged in bulk** (API). The limit of 10 new conversations a minute allowed 14,400 a day, and messages to deleted and banned accounts were accepted. *Fix:* 20 new conversations a day with people who never wrote to the account (4 for an account less than a day old; `DM_NEW_CONVERSATIONS_PER_DAY`); a deleted or banned recipient answers 404.
16. **The unique keys behind the race fixes were never checked** (code). Rounds 1 and 2 made votes, saves, blocks, poll votes and conversations race-proof with unique keys, some of which no migration creates (they come from `create_all`), and `app.migrate` compared only tables and columns: a database created by older code could lack them without anyone knowing. *Fix:* `python -m app.db_check` checks the 14 keys and 31 data rules; `app.migrate` lists missing keys.
17. **Phones** (browser): on an iPhone, tapping the home search (14 px text) zoomed the page; a half-written post was lost on reload; a photo upload on 3G timed out. *Fix:* 16 px fields on phones, drafts kept in the browser, photos shrunk before upload.
18. **Deleting an account timed out** (DB): removing the person's feed history read all 3.8 million rows of `feed_exposures`, past the 15 s limit. *Fix:* an index (migration 010; 5 s to build).
19. **"3 comments" over two** (DB): removed comments stayed in the count. *Fix:* the count is of visible comments; migration 010 recounts.
20. **Aliases only in English letters or Devanagari** (code), from the first version of fix 8 in this same round: a Tamil, Bengali or Telugu speaker could not write their own script. *Fix:* nine scripts (Devanagari, Bengali, Gurmukhi, Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam), one per alias; a script's own digits count as that script (a Bengali ৪ looks like an 8). The web app's alias field now stops at 30 characters, like the server.
21. **Two checks had been checking nothing** (code). FastAPI 0.143 (round 2's upgrade) keeps each included router in `app.routes` and resolves it lazily, so the backend test that every route releases its database session, and `features.py`'s permission matrix, found no routes and passed (85 checks instead of 258). *Fix:* both walk the routers on both FastAPI versions and fail when they find fewer than 60 routes; tried by adding a plain router, which they now catch.

**Low**

22. Access logs stored search words and coordinates (query strings): now redacted.
23. `/docs` and `/openapi.json` public in production: off when the site is https (`API_DOCS`).
24. A host that wipes its disk on deploy loses uploaded photos: the API warns at start when Cloudinary is not configured.
25. Times in API answers carry no time zone (`2026-10-14T10:00:00`, UTC). The web app reads them as UTC and shows IST correctly (checked in a browser set to India, I01); any other client must know it. Not changed.
26. The two `npm audit` findings (Next 15's bundled PostCSS, build time only): an `overrides` entry in `package.json` gives Next the fixed PostCSS already used by Tailwind, without the major Next 16 upgrade; `npm audit` finds nothing.

### 13.3 The database: does it stay right?

- **Integrity of the 100,000-person database after rounds 1 and 2** (`app.db_check`): everything it found came from the deliberate "before" runs on the old code: 1 comment count, 3 poll option counts, 6 unlisted posts off the grid, 1 poll with an empty and a duplicate option. Repaired with `--repair-counters`. Since then it found one more thing: 4 posts off the location grid, written straight into the database by the test harness's own fixture (`features.py`), not through the API; the fixture was fixed and the rows rounded. 0 failed at the end, after every test.
- **Crash test** (`db_chaos.py`): 64 workers posting, commenting, voting, saving, messaging and voting in polls for 240 s; PostgreSQL killed at 90 s without a checkpoint, as in a power cut, and started again about 10 s later. Before the fixes: of 15,216 requests, no acknowledged write lost (506 posts, 1,444 comments, 1,268 messages, 731 poll votes, 1,193 saves), every counter exact, 0 deadlocks; but 1,668 × 500 and 1,029 broken connections. After: of 15,877 requests, no write lost (591, 1,763, 1,525, 812, 1,380), counters exact, 924 × 503 during the outage and no other error, writes again 0.03 s after the database was back, recovery 0.2 s.
- **Connection caps.** Aiven plans have a fixed `max_connections`, and Aiven keeps a few for itself. Each API process opens up to `DB_POOL_SIZE + DB_MAX_OVERFLOW`. With a cap of 25 and the test's pools (10 + 10, 2 processes, 40 > 25), 25 people got 3 errors and 100 people 373 refusals ("too many clients"). Within the cap (5 + 3, 2 processes, 16): 1 error at 100 people.
- **Through PgBouncer** (Aiven's connection pools, transaction mode): psycopg prepares statements it sees often on the server, and through a transaction pooler the next transaction may land on another server connection: 26 of 1,456 requests failed. `DB_TRANSACTION_POOLER=true` stops server-side preparing: 0 of 1,525. A `SET` made when a connection opens (timeouts, `jit`) does not reliably apply through such a pooler: set them on the role (13.7).
- **Backup and restore** (`backup_drill.sh`), twice, the second time on the final schema: `pg_dump -Fc` 58–62 s (511 MB from a 4.4 GB database), `pg_restore -j 2` into a new database 81–89 s; every table's row count equal (in the first run the live `users` had 2 more, made by a test during the dump), all 130 indexes, `db_check` clean on the copy (31 checks) and `app.migrate` says the copy matches the code.
- **Migration 010** on the 100,000-person database: 24 s, plus 5 s for the viewer index; the search index takes 66 MB.

### 13.4 Built

- **Delete your own post or comment** (`DELETE /api/posts/{id}`, `DELETE /api/comments/{id}`; a Delete button on your own posts and comments). The post disappears for everyone at once; its location and photo are cleared, its text kept, hidden, for moderation.
- **Delete your account** (`DELETE /api/users/me`; Profile, Delete account, confirmed by typing the alias). What goes and what stays: 13.6.
- **Download your data** (`GET /api/users/me/export`; Profile, Download my data): the account, posts, comments, messages (readable), saves, votes, poll votes, reports filed, places suggested, notifications, blocks and Aura history in one JSON file.
- **A moderators' screen** (`/admin/moderation`, admins only): one card per reported item with its text, every reason and the number of reports; one decision (dismiss, warn, remove, ban) closes all its open reports. Before, the API listed one entry per report (a post reported by 150 people was 150 entries), and there was no screen.
- **For running it**: `python -m app.db_check`, `python -m app.strip_photo_metadata`, `GET /api/ready`, `RATE_LIMIT_STORAGE_URI`, `DB_TRANSACTION_POOLER`, the timeouts, `DELETED_ACCOUNT_HOLD_DAYS`.

### 13.5 Verified, on the final code

| | Result |
|---|---|
| Backend tests | 353 of 353 with FastAPI 0.143.0 and with 0.116.1 (your computer's version), each time with the 77 PostgreSQL + PostGIS tests included (on SQLite alone they are skipped). 38 more than after round 2; each names what a person could do, or lose, before its fix |
| PostgreSQL + PostGIS suite | 65 of 65 (58 after round 2), including migrations 010 and 011, the deleted-account record, the trigram search plan and the statement timeouts |
| Browser checks, round 2's 32 | 32 of 32 |
| India browser checks (`e2e_india.py`) | 17 of 17 (before: 8 of 15, and 2 features that did not exist) |
| WebKit, Safari's engine (`e2e_webkit.py`) | 6 of 6 (6 of 6 before too: no engine-specific bug found) |
| Feature and permission checks (`features.py`) | 258 of 258: 74 routes, the 52 that need a sign-in each called as nobody, a deleted, a banned and (admin routes) an ordinary account: 173 refusals |
| Same-second races (section 2) | A300 (300 upvotes, 10.9 s), A1000 (1,000 in 31.4 s), B, C, C2, D, E, F, G all correct; 0 deadlocks; published Aura equal to the independent recomputation |
| Storms (section 3) | all 10 correct, before and after the alias change |
| Mixed traffic (section 5) | 25 people: 24.9 requests/s, median 94 ms, p95 484 ms. 100 people: 29.6 requests/s, median 1.8 s (both cores at 100 %). 3 requests answered 503: the new 15 s statement timeout, on a dense 20–50 km fresh feed while the machine was saturated (before, such a request kept its connection as long as it took) |
| Fuzzing, every route | 9,393 generated requests in the first part of the final run and 4,421 after the alias change, as a person and as an admin: 0 server errors |
| Attack probes (`attack_probe.py`) | 14 of 14 (5 of 14 before) |
| `db_check` on the 100,000-person database after all of it | 0 failed: 31 checks and 14 unique keys |
| Crash test, connection caps, PgBouncer, backup drill | 13.3 |
| Rate limits, 2 API processes (`rate_limit_workers.py`) | memory: 120 of 150 sign-ups from one address; Redis: 60 of 150; Redis stopped half way: 80 of 80 answered |
| Dependency audits | `pip-audit`: 52 packages, no known vulnerability. `npm audit` (production): none; 5 remain in development-only lint tooling (`eslint-config-next`), as in round 2 |

Three problems in the tests themselves were found and fixed on the way: the two checks that had been checking nothing (21); a PostGIS plan test that failed about one run in six once another bulk-data test ran before it (random test data made an index scan and a full scan of 3,000 rows cost about the same; the test data is now the same on every run); and, on your computer, this round's photo-upload test tried to send its test photo to the Cloudinary account named in your `.env` (the test machine had no network, so nothing was sent). The round-3 tests now switch Cloudinary off for themselves, and a run of all 353 tests with Cloudinary configured makes no upload attempt.

On your computer after delivery (Python 3.10, FastAPI 0.116.1, Pillow 12.3.0, your `.env`): 353 tests OK, 77 skipped (the PostgreSQL ones, which need a throwaway test database), no network call; every delivered file checked by its hash.

Same caveat as before: a 2-core test machine; compare before with after, do not read these as production capacity.

### 13.6 The law: DPDP Act 2023 and IT Rules 2021

**This is a summary of public sources to prepare a conversation with a lawyer, not legal advice.**

*Dates.* The DPDP Rules 2025 were notified on 13 November 2025 and apply in phases: the Data Protection Board at once, consent managers after a year (November 2026), and most duties after 18 months, from 13 May 2027: notice and consent, security safeguards, breach notification, children's data, retention and erasure, and the rights of the people whose data it is. The IT Rules 2021 (intermediaries) apply already.

*What the app does now.* A person can see everything stored about them (export) and erase it (account deletion), and remove a single post or comment. Direct messages are encrypted. Photos no longer carry their position, posts without a listed place keep only a ~250 m grid point (round 2), and the API's logs no longer record search words or coordinates.

*Account deletion and what is kept.* Deleting an account erases at once, from everything people can see, the alias, bio, photo, posts, comments, saved posts, the messages the person sent, blocks, notifications, feed history and SOS data; votes stay in totals without a name. A **sealed record** stays behind: the sign-in details (alias, Google/GitHub/Twitter ids, business details, SMS link) and the person's posts and comments that were reported or removed in the last 180 days, as they were. It is encrypted with `ENCRYPTION_KEY`, no route reads it, and the moderation sweep erases it after `DELETED_ACCOUNT_HOLD_DAYS` (180; `0` erases everything at once). The reasons: the IT Rules 2021 ask an intermediary to keep a user's registration details for 180 days after the account is cancelled, and to preserve content it removed for 180 days for investigations; the DPDP Act lets a retention duty in another law override erasure. The profile's Delete dialog says so in one sentence. To answer a court or police request: `read_hold` (backend README).

*Still missing, to decide with a lawyer before launch (most by 13 May 2027 at the latest):*

- **A privacy notice** in plain language, in English and, on request, in any of the 22 languages of the Constitution's Eighth Schedule: what is collected, why, for how long, the person's rights, the grievance contact, how to complain to the Board. The app creates an anonymous account on the first visit without showing any notice.
- **Children.** Processing the data of anyone under 18 needs verifiable consent from a parent, and tracking or targeted advertising aimed at children is not allowed. The app has an `age` field but asks nothing. Decide: an age declaration at sign-up and terms that exclude under-18s, or a parental consent flow.
- **A grievance officer** (IT Rules 2021): name and contact published in the app; complaints acknowledged within 24 hours and resolved within 15 days. At 50 lakh registered users in India the app becomes a "significant social media intermediary", with a Chief Compliance Officer, a nodal contact person and a resident grievance officer, all in India, and monthly compliance reports.
- **Breach response.** Under the DPDP Rules a breach is reported to the Board without delay, with a detailed report within 72 hours, and to every affected person. Write down now who does what, and keep the access logs that would show what happened.
- **Retention periods.** Feed history (`feed_exposures`, 3.8 million rows in the test) and expired 24-hour posts are kept for good today. DPDP Rules rule 8(3) asks a Data Fiduciary to keep personal data, traffic data and logs of processing for at least one year; the DPDP Act asks to erase data once its purpose is served. Which periods apply to which table is a legal decision; the code needs a purge job once it is made.
- **Banned accounts** cannot use delete or export (signed-in routes answer them 403): their requests go through the grievance contact.
- Penalties under the DPDP Act go up to ₹250 crore (security safeguards) and ₹200 crore (breach notification, children's data) per case.

Sources: [DPDP Rules 2025, Rule 8 (DPDP Wiki)](https://dpdp.myndsolution.com/wiki/rules/rule-8-time-period-for-specified-purpose-to-be-deemed-as-no-longer/), [DPDP Act Schedule of penalties (DPDP Wiki)](https://dpdp.myndsolution.com/wiki/act/schedule/index.md), [breach notification timeline (King Stubb & Kasiva)](https://ksandk.com/md/data-protection-and-data-privacy/dpdp-data-breach-notification-timeline/), [IT Rules 2021 summary (Trilegal)](https://trilegal.com/knowledge-repository/information-technology-rules-2021/), [IT Rules 2021 overview (King Stubb & Kasiva)](https://ksandk.com/information-technology/social-media-intermediary-guidelines/), [50 lakh threshold (Outlook)](https://www.outlookindia.com/business/business-news-it-rules-govt-sets-50-lakh-users-threshold-to-define-significant-social-media-intermediary-news-375581). The Gazette texts prevail over all of these.

### 13.7 How to deploy round 3

Backend first, then the web app. The full list, with every setting, is in `apps/backend/README.md` ("Production checklist, part 2").

1. Back up the Aiven database (`pg_dump -Fc`).
2. `pip install -r requirements.txt` (Pillow 12.3.0 is new; without it photo uploads answer 503).
3. `python -m app.migrate`, read it, then `python -m app.migrate --apply` (010 and 011) at a quiet hour: 010 builds the search index, and writes to posts wait while it runs (24 s for 300,000 posts here).
4. `python -m app.db_check`: expect 0 FAIL.
5. Settings: `ENCRYPTION_KEY` (now required; never change it), `TRUSTED_PROXY_HOPS=1` behind one proxy, `RATE_LIMIT_STORAGE_URI` with more than one process, pools within the plan's connections, `DB_TRANSACTION_POOLER=true` and the role timeouts through an Aiven pool, `CLOUDINARY_*`, `MODERATION_SWEEP_MINUTES` above 0, `DELETED_ACCOUNT_HOLD_DAYS` as your lawyer says. **Never start uvicorn with `--forwarded-allow-ips '*'`.**
6. Clean the photos stored before: `python -m app.strip_photo_metadata`, back up `uploads/`, then `--apply`.
7. Web app: `npm install` (the PostCSS override), build with the https API address, deploy. Point the host's health check at `/api/ready`.
8. By hand, once: upload a photo from a phone and check that its file has no location (any EXIF viewer), delete a test account, open `/admin/moderation` as an admin.

### 13.8 Product-level changes, and how to undo each

| Change | Why | To undo |
|---|---|---|
| Photos re-encoded: no metadata, at most 2,048 px (1,600 px from the web app), JPEG quality 85 | 1 | `MAX_SIDE`, `JPEG_QUALITY` in `services/images.py`; `MAX_SIDE` in `lib/image.ts` |
| Search needs 3 letters or digits in a row; `%` and `_` are plain characters; 100 characters at most | 7 | `search_term` in `services/feed.py`, `searchable` in `lib/api.ts` |
| Alias rules: staff words, one script, no look-alike of an existing alias, 9 Indian scripts | 8, 20 | `RESERVED_WORDS`, `INDIAN_SCRIPTS`, `check_alias` in `text_rules.py`. Aliases from before stay valid until changed |
| 20 new conversations a day with strangers (4 for new accounts) | 15 | `DM_NEW_CONVERSATIONS_PER_DAY` |
| Text stored in one Unicode form, invisible and direction characters removed | 11, 13 | `clean_text` in `text_rules.py`; migration 010 changed stored text (NFC; the same letters) |
| `comment_count` counts visible comments | 19 | `soft_delete_comment` in `services/social.py`; migration 010 recounted |
| An author's deleted post keeps its text hidden; location and photo cleared | 13.4 | `delete_own_post` in `routers/posts.py` |
| Account deletion with a sealed record kept 180 days | 9 | `DELETED_ACCOUNT_HOLD_DAYS=0` |
| Statement timeout 15 s, idle transaction 60 s | 5 | `DB_STATEMENT_TIMEOUT_MS=0`, `DB_IDLE_TRANSACTION_TIMEOUT_MS=0` |
| The API refuses to start on PostgreSQL without `ENCRYPTION_KEY` | 6 | `_check_deployment` in `config.py` |
| `/docs` off for https | 23 | `API_DOCS=true` |
| A retried post, comment or message is stored once | 10 | `Idempotency-Key` in `lib/api.ts`; `services/receipts.py` |
| One moderator decision closes all reports of an item | 13.4 | `close_all: false` in the request |
| Request bodies over 1 MB (9 MB for uploads) refused | 12 | `BodySizeLimit` in `http_guards.py` |
| Feed URLs carry the area rounded to 3 decimals (about 100 m) | logs | `lib/api.ts` |

### 13.9 Not fixed, for you to decide

- **Fake-account rings** (round 2, unchanged): the sign-up limit slows one machine; it does not stop someone with many addresses. A real cost per account (phone OTP, a captcha such as Cloudflare Turnstile) or a moderator for every step against a small audience (`MODERATION_AUTO_MAX_STEP=warning`).
- **Aura's daily caps count UTC days**, so they reset at 05:30 IST, not at midnight. Changing the day boundary changes everyone's caps once: a policy decision.
- **Urdu, Kashmiri and Sindhi aliases** (Arabic script), Ol Chiki and Meetei Mayek: not among the nine alias scripts. One line each in `INDIAN_SCRIPTS`; right-to-left aliases need a look in the web app first.
- **The privacy notice, age question, grievance officer and retention periods** (13.6).
- **SOS** still has no screen (round 2).
- **Browsers not covered**: Firefox (not installable in the test machine), and iOS Safari itself (WebKitGTK is the same engine family on Linux, not the iPhone build). Check once on a real iPhone.
- **Not tested against the real services**: Aiven itself (the caps and the pooler were reproduced with PostgreSQL 16 and PgBouncer 1.22), Cloudinary (the photo cleaner's Cloudinary path ran against a stand-in), Google sign-in.
- **Your local `.env` points at PostgreSQL** (very likely Aiven) with a pool of 2 + 1: a local `uvicorn --reload` works on live data. Use `ACTIVE_DB_TARGET=local` for development.

### 13.10 Changed files

Backend (`apps/backend`): `app/config.py`, `app/database.py`, `app/db_check.py` (new), `app/http_guards.py` (new), `app/main.py`, `app/migrate.py`, `app/models.py`, `app/rate_limit.py`, `app/schemas.py`, `app/strip_photo_metadata.py` (new), `app/text_rules.py` (new), `app/routers/{admin,media,messages,places,posts,users}.py`, `app/services/{account,images,receipts}.py` (new), `app/services/{feed,social}.py`, `migrations/010_receipts_search_and_aliases.sql`, `migrations/011_deleted_account_holds.sql` (new), `tests/test_round3_hardening.py` (new), `tests/test_postgis_integration.py`, `tests/test_spec_backend.py`, `requirements.txt`, `pyproject.toml`, `uv.lock`, `.env.example`, `README.md`.

Web app (`apps/frontend`): `app/admin/moderation/page.tsx` (new), `lib/image.ts` (new), `app/globals.css`, `app/page.tsx`, `app/search/page.tsx`, `app/post/new/page.tsx`, `app/post/[postId]/PostDetailClient.tsx`, `app/profile/page.tsx`, `app/profile/[userId]/ProfileClient.tsx`, `app/messages/[conversationId]/ConversationClient.tsx`, `components/{comment-thread,place-hub,post-card}.tsx`, `lib/{api,strings}.ts`, `package.json` (the PostCSS override), `package-lock.json`.

Docs: `docs/DATABASE.md` (section 0, where things stand), `docs/social-explore-implementation.md` (last section), this report.

Test harness (`stress_test`): `db_chaos.py`, `attack_probe.py`, `e2e_india.py`, `e2e_webkit.py`, `rate_limit_workers.py`, `backup_drill.sh` (new), `features.py` (walks lazily included routers; a valid test photo), `README.md`; results in `results_2026-10-14/`.

## 14. Round 4 (21–22 October): the law in the app, and how real people break it

You asked for two things in this round: the compliance pack (a privacy notice and consent on the first visit, an 18+ check, a grievance officer page, automatic erasing of old data such as feed history and expired 24-hour posts), and a round in which I think like the people who will use Sheheri: the ways they break an app without meaning to. Same method as before: the 100,000-person database, the real API and web app, every finding reproduced before it was counted, every fix with a test, and a "before" run on the code as it was.

New scripts in `stress_test/`: `edge_cases.py` and `edge_browser.py` (44 edge cases: 23 through the API, 21 in a real browser), four more attack probes (A15–A18), and `features.py` now walks the notice, the reminders and the complaints too. Results in `stress_test/results_2026-10-21/`. The timings come from the same 2-core test machine: compare before with after, do not read them as production capacity.

**None of the legal part is legal advice.** It is what the code does, and a summary of public sources to prepare a conversation with a lawyer (14.6).

### 14.1 In short

| | Before | After |
|---|---|---|
| A first visit | an account was made at once, silently: no notice, no question about age | the privacy notice (English or हिंदी), a box "I am 18 or older", "I agree"; only then an alias is made, and the acceptance is kept as proof (version, language, the age statement, the time) |
| A person under 18 | could not be told apart | refused at sign-up and on the profile (an age under 18 is refused); a server set to `MINIMUM_AGE` below 18 refuses to start |
| People who already use the app | | asked once to accept the notice; alias and posts stay |
| Rules and privacy reminders | none | the rules and what breaking them leads to every three months, the notice once a year (a banner; OK records it) |
| Privacy notice, rules, grievance officer | none | `/privacy`, `/terms`, `/grievance`, linked from every page, open before accepting and while suspended; their contacts, deadlines and retention periods come from the server's settings |
| Complaints | no way to reach anyone | a form with or without an account, a ticket number at once (and, without an account, a key to check it), deadlines by kind (2 h, 72 h, 7 days), the officer's queue at `/admin/grievances`, the answer shown to the person and notified |
| A suspended account | 403 everywhere: could not download its data, delete itself or appeal | all three, from the suspended screen |
| Old data | kept for good: feed history (3.8 million rows), expired 24-hour posts with their place and photo, notifications, closed complaints, SOS events | erased on schedule (365 / 30 / 365 / 365 / 90 days by default, `0` = keep); the first run on the test database erased 6,666 expired posts and kept 283 that had been reported |
| The photo of a deleted post, comment or account | stayed reachable at its address for good | erased from `uploads/` or Cloudinary once nothing uses it (reported ones after 180 days) |
| Edge cases (`edge_cases.py`, 44) | 34 of 44 | 44 of 44 |
| Photo library (Pillow) | 12.3.0: 24 known vulnerabilities; one GIF stuffed with comment blocks took 20.9 s to upload, and was accepted | 13.0.0 on Python 3.11+ (0 known); on every version that GIF is refused, in 92 ms |
| Backend tests, all with PostgreSQL + PostGIS | 353 | 387, on FastAPI 0.143.0 with Pillow 13.0.0 and on 0.116.1 with Pillow 12.3.0 |

### 14.2 What was found

"Browser" = seen in a real browser, "API" = through HTTP, "code" = by reading, then confirmed with a test.

**The compliance pack (built; what was missing)**

1. **No notice and no consent before an account existed** (code). The first visit made an anonymous account and set its cookie before the person saw anything. The DPDP Act 2023 asks for a notice before or when consent is asked (section 5), consent by a clear affirmative action, and proof of it kept by the service (section 6). *Built:* `POST /api/users/bootstrap` makes no account without `{"consent": {"notice_version", "adult": true}}`: 428 without it, 409 when the notice changed meanwhile, 403 under 18. Each acceptance is a row in `consent_records`. The web app shows the notice first (`components/consent-screen.tsx`) and no page, feed request or account comes before "I agree"; only the notice, the rules, the grievance page and sign-in (to an alias that accepted already) open before it.
2. **No age question** (code). Processing a child's data needs a parent's verifiable consent (DPDP Act section 9, Rules rule 10). The app has no way to verify a parent, so it is for adults only: the box on the consent screen, an age under 18 refused on the profile, and `MINIMUM_AGE` below 18 refused at start-up. A person can still tick the box falsely; the notice asks anyone who knows of a child's account to report it, and the grievance officer deletes it.
3. **No grievance officer** (code). The IT Rules 2021 ask an intermediary to publish the grievance officer's name and contact, acknowledge complaints within 24 hours and resolve them in time. *Built:* `/grievance` (contact, deadlines, form, a person's own tickets, a lookup for tickets filed without an account), `POST /api/grievances` (5 an hour per account or, without one, per address), the officer's queue (`/admin/grievances`, the nearest deadline first, urgent ones flagged), answers that close the ticket and notify the person, and a `db_check` warning for tickets past their deadline. A ticket's key travels in a header, never in the address (servers and proxies log addresses).
4. **A ban took away the rights a ban should not take** (code): a suspended account answered 403 to "give me my data", "delete my account" and had no appeal. *Fix:* `get_account_owner`, used by export, deletion, account status and "my tickets" only; the suspended screen has Download my data, Delete my account and Appeal (a complaint about the account, pre-selected).
5. **Nothing was ever erased** (code). Feed history, expired 24-hour posts (with place and photo), notifications, closed complaints and SOS events stayed for good, and the photo of a deleted post, comment or account stayed reachable by its address. *Built:* `services/retention.py`, run by the moderation sweep a bounded amount at a time; photos of deleted things go into `media_deletions` and are erased from `uploads/` or Cloudinary once no post, comment or live account uses them; a reported item's photo waits 180 days (IT Rules 2021, removed content kept for investigations).
6. **No reminders** (code). The IT Rules ask that people be told the rules and the privacy policy at least once a year, and since the 2026 amendment what breaking the rules leads to at least every three months. *Built:* `/api/users/me` says when a reminder is due; the app shows a banner; OK records it (`POST /api/users/me/notices`).
7. **The standalone moderation worker erased nothing** (code). With `MODERATION_SWEEP_MINUTES=0` and `python -m app.moderation_worker --watch` (the set-up the README offers), round 3's deleted-account records and request receipts were never purged, and this round's retention would not have run. *Fix:* `app/housekeeping.py`, run by both; one failing step does not stop the others.
8. **Two API processes erased the same backlog at once** (code): double work, and two batched deletes locking the same rows in different orders can deadlock. *Fix:* a PostgreSQL advisory lock, held on a connection of its own for the whole run; the other process skips.
9. **"adult": "yes" counted as yes** (API). A lenient boolean took "yes", "on" and 1. *Fix:* strictly `true` or `false` (A15).
10. **The exact GPS position went into two addresses** (code). The privacy notice says the exact position never leaves the phone, but the place search and the nearby offers sent it unrounded in the URL (feeds were already rounded to ~100 m in round 3). *Fix:* both rounded the same way.
11. **An empty setting showed as an empty name** (code): `GRIEVANCE_OFFICER_NAME=` in `.env` is an empty string, not "not set". *Fix:* treated as missing; the pages say "not published yet" and the API warns at start-up on https.

**How real people broke it** (`edge_cases.py`; before = the code before these fixes)

12. **Posts and aliases that draw nothing** (API, X01). Eight Hangul fillers (U+3164) passed as a six-character title, rows of joiners as a post, and combining marks on nothing as text: an empty-looking card that still counts as a post, or a blank name to hide behind. *Fix:* those characters are removed with the other invisible ones, and a text that still shows nothing is refused ("This text would show as blank").
13. **"Zalgo" text** (API, X05): 100 combining marks on one letter were stored, and they draw over the lines above and below, covering other posts and buttons. *Fix:* at most 4 marks in a row on one letter (Indian scripts need up to 3: ज़ु with chandrabindu); Hindi, Bengali, Gurmukhi, Kannada, Vietnamese, emoji families and flags come through unchanged.
14. **A phone with no GPS fix posted into the Atlantic** (API X07, browser B13). Such phones (and emulators) answer exactly 0, 0; "Use my location" saved it as home and posts were filed there, where nobody nearby would ever see them. *Fix:* the app says "Your phone did not give a real position" and does not save it; the API refuses a post or SOS presence at exactly 0, 0 with a similar message. (Places are pinned by hand and keep any position.)
15. **A Hindi alias could not confirm its own deletion** (API X21). ज़ can be typed as one character (U+095B) or as ज + nukta; the stored alias is in one form, and typing the other never matched: "Type your alias exactly" for ever, and the button stayed disabled. *Fix:* both sides compared in one Unicode form, in the API and in the app.
16. **A tab left open across a deploy broke** (browser B10). After a deploy the old version's page files are gone; moving to another page showed "Kuch toot gaya: Loading chunk 636 failed". *Fix:* the app recognises it and loads the page again once ("Sheheri was just updated"), at most once per page every 15 seconds, so a file that is really missing cannot cause a reload loop.
17. **A wrong phone clock aged every post** (browser B12). Three days ahead, every new post said "3d ago". *Fix:* `GET /api/users/me` sends the server's time, and "5m ago" is worked out against it (a difference under two minutes is left alone).
18. **A ban or a deletion elsewhere left the tab looking signed in** (browser B20, B21). A ban that landed while someone wrote a post showed only "Account is banned." under the form; an account deleted on the phone left the laptop's tab saying "User unavailable." to every action. *Fix:* any request that finds the session gone or the account suspended tells the app, which shows the suspended screen (with the person's rights), or the notice screen naming the alias whose session ended.
19. Small, found on the way: the moderators' screen read a suspension's end date as local time (a day off after 18:30 UTC); the officer's notifications and the person's answers are now separate kinds, so each opens the right page.

**Found by the database and dependency checks**

20. **The search index slowed down after bulk erasing** (DB). The trigram index behind search (round 3) collects new entries in a "pending list" that every search reads in full until it is merged, which happens only at 4 MB (by an insert or update, while it holds its row lock) or at a vacuum. The first retention run erased 6,666 expired posts at once and filled it: a search's index scan read 409 pages instead of 3 (reproduced for the results folder: 390 pending pages, 397 pages read instead of 7). In the same minutes a Hindi search once took 2.2 s (0.06 s normally) and a 300-vote race answered 9 of 300 with 503 (no vote lost; the same race alone: 300 of 300 in 6.9 s), consistent with a merge of the full list stalling a post's writers. *Fix:* every retention run merges the pending list (406 pages in 0.1 s on the test database).
21. **Pillow 12.3.0, the photo library, had 24 advisories published since round 3** (dependency audit, then measured). Most concern formats Sheheri never accepts (TIFF, EPS, PDF, XBM, MIC, MSP), but one applies to every upload: a 7.8 MB GIF with 30,000 comment blocks took 9.1 s per open, and an upload opens a photo twice. Through the API one such upload took 20.9 s and was accepted (X23); the 5 uploads a minute one account may make keep more than one and a half cores busy. *Fix:* Pillow 13.0.0 on Python 3.11 or later (`requirements.txt`, `pyproject.toml` and `uv.lock` pick it there; 0.06 s for the same GIF). Python 3.10 cannot install Pillow 13 and reaches its end of life this month; there the upload code itself refuses comment-stuffed GIFs (in 8 ms; 92 ms for the whole request), and on every version Pillow may read only JPEG, PNG, WEBP and GIF, so no other decoder ever sees an upload. An https API on Pillow 12 says so at start-up. **Move the server to Python 3.11 or later.**

**What held up the first time** (passed before any fix): a double tap and Enter on "I agree" over 3G (one account), two tabs (the second joins the first's alias), back and forward, a post link shared on WhatsApp opened by someone new (the post opens after "I agree"; a deleted one says so), posting with no signal (error shown, draft kept, sent once later), 280 px folding phones and 320 px phones with a 2,100-letter word (nothing scrolls sideways), the keyboard alone, screen-reader names, the notice changing while open, writing to a post deleted a moment ago (404, never 500), messages to someone who blocked you or left, a second device after deletion (401), two officers closing one ticket at once (one wins, one notification), a 4,000-character complaint in Hindi, and phone photos: HEIC (refused with the formats that work), sideways (stored upright), CMYK, 16-bit, transparent, animated, a 9,000 px panorama (shrunk to 2,048), a Hindi file name, empty, cut off, a decompression bomb (refused in about 50 ms).

### 14.3 Built

- **Consent first**: the consent screen (English and Hindi, a summary, links to the full notice, the rules and the grievance page, "I am 18 or older", "I agree"; for an older account, "Don't agree?" with download and delete), `consent_records`, `POST /api/users/me/consent`, `POST /api/users/me/notices`.
- **Pages**: `/privacy`, `/terms` (the IT Rules list of what may not be posted, and what breaking it leads to), `/grievance`, `/admin/grievances`; links on every page and in Profile, Your data (with the date the notice was accepted).
- **API**: `GET /api/legal` (who runs Sheheri, the officer, deadlines, retention; the pages are built from it), `POST /api/grievances`, `GET /api/grievances/mine`, `GET /api/grievances/{id}` (key in `X-Ticket-Key`), `GET` and `POST /api/admin/grievances[/{id}]`, `GET /api/users/me/account-status`.
- **Retention and photo erasure**: `services/retention.py`, `app/housekeeping.py`, `media_deletions`; migration 012.
- **For running it**: the settings in `.env.example` ("Privacy notice, grievance officer, retention"), three more `db_check` warnings (no account says it is under 18, complaints answered in time, the photo queue is being worked off), `docs/legal/BREACH_RUNBOOK.md`.

### 14.4 Verified, on the final code

| | Result |
|---|---|
| Backend tests | **387 of 387** with FastAPI 0.143.0 and Pillow 13.0.0, and with FastAPI 0.116.1 and Pillow 12.3.0 (your computer's versions), each time with the 81 tests that need PostgreSQL included (on SQLite alone they are skipped). 34 more than after round 3 |
| PostgreSQL + PostGIS suite | 69 of 69, including migration 012 run twice, retention through several batches, the advisory lock, the search-index merge, and the notice before an account |
| Edge cases (`edge_cases.py`) | API 23 of 23 (18 before), browser 21 of 21 (16 before), in the merged purple theme |
| Browser checks, round 2's 32 (with the notice now in front of every new person) | 32 of 32 |
| India browser checks (`e2e_india.py`) | 17 of 17. On 3G the notice shows after 4.1 s and, after "I agree", the feed after 1.7 s more; a 7.7 MB phone photo uploads as 730 KB, without its GPS position, in 24 s |
| WebKit, Safari's engine (`e2e_webkit.py`) | 6 of 6 |
| Feature and permission checks (`features.py`) | 293 checks, 0 failed: 83 routes, 58 of them refuse someone without the right, 4 stay open to a suspended account's owner (export, delete, account status, their complaints) |
| Attack probes (`attack_probe.py`) | 18 of 18, with the 4 new ones: skipping or faking the notice (428 or 422, no cookie), `"adult": "yes"` (422), flooding the complaint form (5 an hour, then 429), guessing a complaint's key (30 × 404, then 429), invisible-character posts and aliases (422) |
| Same-second races (section 2) | all 9 correct, 0 deadlocks: 300 upvotes in one second all stored in 6.4 s, 1,000 in 32.3 s |
| Storms (section 3) | 10 of 10 |
| Mixed traffic (section 5) | 25 people: 25.1 requests/s, median 82 ms, p95 453 ms (round 3: 24.9, 94, 484 ms). 100 people: 31.7 requests/s, median 1.7 s, both cores at 100 % (round 3: 29.6, 1.8 s, 3 × 503). 0 errors, 0 deadlocks; no slowdown from round 4 beyond this machine's run-to-run noise |
| Fuzzing, every route | 11,266 generated requests (5,814 as a person, 5,452 as an admin), 0 server errors |
| `db_check` on the 100,000-person database after all of it | 0 failed: 34 checks and 14 unique keys. Notes: 8,284 expired 24-hour posts hidden (inside the 30 days before they are erased), and 4 test accounts whose stored age is under 18 (seed data: on a real database, accounts for the officer to look at) |
| Dependency audits | `pip-audit`: 52 packages, no known vulnerability with Pillow 13.0.0 (before: the 24 of Pillow 12.3.0, which stay on Python 3.10, guarded as in 21). `npm audit` (production): none |
| Migration 012 on the 100,000-person database | 1.7 s (the feed history index; writes to it wait that long) |

Four problems in the tests themselves were found and fixed on the way. The ghost-mode test compared the whole `/api/users/me` answer, which now carries the server's clock, so it failed whenever a second ticked over in between (it now compares everything else). The India 3G check timed the feed from the first visit, which now starts with the notice (it times the notice, then the feed after "I agree"). The browser part of the edge cases set its test sessions for `127.0.0.1` while the web app calls `localhost`, so the browser never sent them (it uses `localhost` now). And one full run had to be repeated: the test web server of the run before survived its restart and kept serving the old build, whose page files were gone, so 12 browser checks failed for that reason only. The repeat stopped that server by its process id first and checked that the page's stylesheet loads.

On your computer after delivery (Python 3.10.12, FastAPI 0.116.1, Pillow 12.3.0, your `.env`, network calls blocked for the run): 387 tests OK, 81 skipped (the PostgreSQL ones, which need a throwaway test database), in 44 s; every delivered file checked by its hash (the six screenshots by their pixels: the copy to your computer adds a content-credentials block to images).

### 14.5 Product-level changes, and how to undo each

| Change | Why | To undo |
|---|---|---|
| No account before the notice is accepted by someone who says they are 18 or older | 1, 2 | not advised (DPDP Act sections 5, 6, 9): `ConsentGate` in `app/layout.tsx`, `check_consent` in `POST /api/users/bootstrap` |
| Older accounts asked to accept once; the API does not refuse their writes meanwhile | 1 | to make it a hard stop, check `consent_version` in `get_current_user` (an old open tab would then fail until reloaded) |
| Reminders: rules every 90 days, notice every 365 | 6 | `RULES_REMINDER_DAYS`, `PRIVACY_REMINDER_DAYS` (0 = never) |
| Complaints: 5 an hour per account, or per address without one; deadlines 2 h / 72 h / 7 days | 3 | `@limiter.limit` in `routers/legal.py`; `GRIEVANCE_*` settings |
| A banned account can export, delete itself and appeal | 4 | `get_account_owner` → `get_current_user` on those routes |
| Retention periods (feed history 365 days, expired posts 30, notifications 365, closed complaints 365, SOS events 90) and photo erasure | 5 | each `*_DAYS` setting, `0` = keep for good; `queue_media` calls for the photos |
| The age statement must be strictly `true` | 9 | `adult: bool` in `ConsentPayload` |
| Text that draws nothing refused; at most 4 combining marks in a row | 12, 13 | `visible()` and `MAX_MARKS` in `text_rules.py` |
| A post or SOS presence at exactly 0, 0 refused | 14 | `_real_position` in `schemas.py`; the check in `lib/area-context.tsx` |
| A stale tab reloads itself once on a missing page file | 16 | `lib/update-recovery.ts`, `app/error.tsx` |
| A GIF with more than 64 comment blocks (or 64 KB of comments) refused; uploads read as JPEG, PNG, WEBP or GIF only | 21 | `MAX_GIF_COMMENTS`, `MAX_GIF_COMMENT_BYTES`, `FORMATS` in `services/images.py` |
| Relative times use the server's clock | 17 | `setServerClock` in `lib/viewer-context.tsx` |
| A ban or a lost session mid-use switches the screen | 18 | `SESSION_ENDED_EVENT`, `SUSPENDED_EVENT` in `lib/api.ts` |

### 14.6 The law: what the app now does, and what is still yours to do

**A summary of public sources, to prepare a conversation with a lawyer; not legal advice. The Gazette texts prevail.**

*Dates.* The DPDP Rules 2025 were notified on 13 November 2025. Most duties apply from 13 May 2027: notice and consent (rule 3), security safeguards, breach notification (rule 7), retention and erasure (rule 8), the published contact (rule 9), children's data (rule 10), the rights of the people whose data it is (rule 14). The IT Rules 2021 (intermediaries) apply already, including the amendment of February 2026.

*What the app does now, against each duty.*

- **Notice** (DPDP Act s.5, Rules r.3): a notice on its own, in plain language, listing the data kept, why, who else handles it, how long, the rights and how to use them, how to withdraw consent, the grievance contact and the Data Protection Board; in English and Hindi (s.5(3) asks for English or a language of the Eighth Schedule on request). The texts are in `apps/frontend/lib/legal-text.tsx`.
- **Consent** (s.6): a clear affirmative action (a box and a button), proof kept (`consent_records`), withdrawal as easy as giving it (deleting the account withdraws it; the notice says so, because the app cannot work without the data).
- **Children** (s.9, r.10): adults only, by declaration. Verifiable parental consent is not built.
- **Rights** (s.11–14): see and download (export), correct (profile; the rest through the grievance page), erase (delete), nominate someone (through the grievance page), grievance redressal (the officer; the notice names the Board). A suspended account keeps them.
- **Retention** (r.8; IT Rules r.3(1)(g), (h)): the periods in 14.5; a deleted account's sign-in details and reported content are kept 180 days, sealed (round 3).
- **Logs** (CERT-In directions of 28 April 2022; DPDP Rules): the API's own logs no longer hold search words or coordinates (round 3), but where and how long the **host** keeps logs is a setting of the host: CERT-In asks for 180 days within India, the DPDP Rules for about a year.
- **Grievance officer** (IT Rules r.3(2)): name, contact and deadlines published from the settings; complaints acknowledged at once; the deadlines are settings: 2 hours for intimate images and impersonation, 72 hours for other removal requests, 7 days for the rest. The 2-hour and 7-day figures of the 2026 amendment come from a single secondary source in my research: confirm them. An unhappy person can appeal to the Grievance Appellate Committee within 30 days (gac.gov.in; on the grievance page).
- **Rules and reminders** (IT Rules r.3(1)): the community rules list what the IT Rules forbid, say what breaking them leads to (removal, warning, limited visibility, suspension; liability under the Bharatiya Nyaya Sanhita 2023, the IT Act 2000, the POCSO Act 2012; reports to the authorities where the law requires), and are shown again every three months.
- **Breach** (DPDP Rules r.7, CERT-In): `docs/legal/BREACH_RUNBOOK.md`: CERT-In within 6 hours of noticing; each affected person without delay, through their account; the Board without delay, with a detailed report within 72 hours.

*Still yours to do before launch:*

1. Fill in `LEGAL_ENTITY_NAME`, `LEGAL_ADDRESS`, `GRIEVANCE_OFFICER_NAME`, `GRIEVANCE_EMAIL` (and `GRIEVANCE_PHONE`, `PRIVACY_CONTACT_EMAIL`).
2. Have a lawyer read the notice, the rules and the grievance page in both languages, and the retention periods; then raise `PRIVACY_NOTICE_VERSION`.
3. Someone who can act within 2 hours on an intimate-image or impersonation complaint, every day.
4. The host's logs: 180 days in India (CERT-In); NTP-synchronised clocks.
5. The Data Protection Board's complaint channel, once it is published, in the notice (the notice names the Board without a link: I could not verify an official address).
6. At 50 lakh registered users in India, the duties of a significant social media intermediary (round 3, 13.6).

Sources: [DPDP Rules 2025, rule 7 (dpdpa.com)](https://dpdpa.com/dpdparules/rule7.html), [CERT-In directions of 28 April 2022 (TaxGuru)](https://taxguru.in/corporate-law/cert-in-issues-directions-relating-information-security-practices.html), [Grievance Appellate Committee](https://gac.gov.in/), [KPMG: DPDP Rules 2025, guidance](https://assets.kpmg.com/content/dam/kpmgsites/in/pdf/2025/11/dpdp-rules-2025-guidance-to-dpdp-act-implementation.pdf), and the round-3 sources in 13.6. The rule 7 and CERT-In pages are third-party reproductions; the official texts prevail.

### 14.7 How to deploy round 4

The full list is in `apps/backend/README.md` ("Production checklist, part 3").

1. Back up the Aiven database (`pg_dump -Fc`).
2. `python -m pip install -r requirements.txt` (or `uv sync`): Pillow 13.0.0 on Python 3.11 or later; on Python 3.10 it stays 12.3.0, with the guards of 21. Plan the move to Python 3.11+.
3. `python -m app.migrate`, read it, then `python -m app.migrate --apply` (012).
4. Settings: the four legal details, and decide the retention periods (or keep the defaults).
5. `python -m app.db_check`: expect 0 FAIL.
6. Web app: build with the https API address and deploy. The first time each person opens it they see the notice.
7. By hand, once: open the site in a private window (the notice, Hindi, the 18+ box), file a test complaint without an account, answer it at `/admin/grievances`, and suspend a test account to see its screen.

### 14.8 Not fixed, for you to decide

- **A shared mobile address and the complaint limit.** Without an account, complaints are limited per address (5 an hour). Behind a mobile carrier's shared address (CGNAT, common on Jio and Airtel) strangers share that limit; a victim could meet a 429 in a busy hour. Raising it lets one address flood the officer instead.
- **Older accounts can keep posting from an old open tab** until they reload and accept (the API does not refuse them; 14.5).
- **Google display names saved by older versions** (`users.username`) are still stored for some older accounts, privately (the notice says so). To erase them all: `UPDATE users SET username = NULL WHERE username IS NOT NULL;` after a backup.
- **Other languages of the Eighth Schedule** on request: the texts are in one file; add a language there.
- **The Hindi texts** were written for this round: have a native speaker and the lawyer read them.
- **Verifiable parental consent** for 13–17-year-olds, if you ever want them: not built.
- **Fake-account rings** (rounds 2 and 3, unchanged).
- **Browsers not covered**: as in round 3 (Firefox, iOS Safari itself).

### 14.9 Changed files

Backend (`apps/backend`): `app/config.py`, `app/db_check.py`, `app/dependencies.py`, `app/housekeeping.py` (new), `app/main.py`, `app/models.py`, `app/moderation_worker.py`, `app/schemas.py`, `app/text_rules.py`, `app/routers/{auth,posts,users}.py`, `app/routers/legal.py` (new), `app/services/{account,feed,images,social}.py`, `app/services/{consent,retention}.py` (new), `migrations/012_consent_grievances_retention.sql` (new), `tests/test_round4_compliance.py`, `tests/test_round4_edge_cases.py` (new), `tests/{test_privacy_and_safety,test_postgis_integration,test_spec_backend}.py`, `requirements.txt`, `pyproject.toml`, `uv.lock` (Pillow 13.0.0 on Python 3.11+), `.env.example`, `README.md`.

Web app (`apps/frontend`): `app/privacy/page.tsx`, `app/terms/page.tsx`, `app/grievance/{page,GrievanceClient}.tsx`, `app/admin/grievances/page.tsx`, `components/{account-rights,consent-screen,legal,legal-page,suspended-screen}.tsx`, `lib/{legal-text.tsx,open-routes.ts,update-recovery.ts}` (new); `app/layout.tsx`, `app/globals.css`, `app/error.tsx`, `app/login/page.tsx`, `app/notifications/page.tsx`, `app/profile/page.tsx`, `app/admin/moderation/page.tsx`, `components/app-shell.tsx`, `lib/{api.ts,area-context.tsx,use-viewer.ts,viewer-context.tsx}`.

Docs: `docs/legal/BREACH_RUNBOOK.md` (new), `docs/DATABASE.md` (section 0), this report.

Test harness (`stress_test`): `edge_cases.py`, `edge_browser.py` (new), `attack_probe.py` (A15–A18), `features.py` (the "owner" level, the notice, reminders and complaints), `common.py` (`consent()`), `e2e_browser.py`, `e2e_india.py`, `e2e_webkit.py` (accept the notice like a person), `loadgen.py`, `storms.py`, `rate_limit_workers.py` (sign-ups with consent), `README.md`; results in `results_2026-10-21/`.
