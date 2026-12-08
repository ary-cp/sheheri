# Sheheri — Technical & Product Notes
> Place-first anonymous city storytelling platform

---

## What is Sheheri?

Sheheri is a hyperlocal social platform where people anonymously share stories, observations, and experiences tied to specific places in their city. Every post is anchored to a location — not a user profile. The map IS the feed.

**Core idea:** Reddit anonymity + neighborhood specificity + a map as the primary UI.

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Frontend | Next.js 15 (App Router, TypeScript) |
| Backend | FastAPI (Python 3.12) |
| Database | PostgreSQL via Neon (serverless, Singapore region) |
| ORM | SQLAlchemy 2.x + psycopg3 |
| Auth | Google OAuth 2.0 + httpOnly session cookie (SameSite=Lax) |
| Maps | Leaflet.js + CartoDB Dark Matter tiles (OpenStreetMap, zero API cost) |
| Geocoding | Nominatim (OpenStreetMap) — no API key needed |
| Media | Local file uploads → `/uploads/` static dir (swap for S3 in prod) |
| Rate Limiting | slowapi (per-IP, per-endpoint) |
| Encryption | Fernet symmetric encryption for DM content |

---

## Architecture

```
Browser (Next.js :3000)
    │
    ├── /api/* proxy → FastAPI (:8000)
    │       ├── Auth (Google OAuth, session cookie)
    │       ├── Feed (posts, filtering, sorting)
    │       ├── Social (votes, bookmarks, reports, blocks)
    │       ├── Notifications
    │       ├── Polls
    │       ├── Direct Messages (encrypted)
    │       ├── Trending
    │       ├── Media upload
    │       └── Admin
    │
    └── Neon Postgres (ap-southeast-1, Singapore)
```

Auth flow:
1. User clicks "Sign in with Google"
2. Backend handles OAuth callback, creates/finds User row
3. Sets `sheheri_session` httpOnly cookie (JWT, 7-day TTL)
4. Frontend never sees the token — all identity via cookie

---

## Database Schema (14 tables)

```
users           — anonymous_name (auto-generated), google_sid, aura score
posts           — title, content, place (string), category, tags[], lat/lng, is_ephemeral
comments        — threaded replies, media support
votes           — polymorphic (post | comment), net_addition tracking
bookmarks       — user ↔ post saves
reports         — polymorphic moderation queue
blocks          — user ↔ user block graph
aura_history    — karma ledger per action
notifications   — 9 event kinds (vote, comment, follow, dm, etc.)
polls           — question + closes_at per post
poll_options    — label + vote_count per option
poll_votes      — one vote per user per poll
conversations   — 1:1 DM threads (user_a ↔ user_b)
direct_messages — Fernet-encrypted content, read receipts
```

---

## Key Features (shipped)

### Place-first feed
- Every post tagged with a place name (free text + Nominatim autocomplete)
- Feed filterable by place, category, tags, keyword search
- Sort modes: Trending (score), Fresh (time), Top Aura, Controversial

### Map View (Explore page)
- Full-screen Leaflet map, CartoDB Dark Matter tiles
- Orange dot markers per place (geocoded via Nominatim)
- Click marker → slide-up drawer with last 5 posts + "Take me there" (Google Maps nav)
- User location via browser Geolocation API → map centers near you, blue dot marker
- Nearby posts sorted first when location granted

### Identity system
- Every user gets an auto-generated `anonymous_name` (e.g. `amber_lantern_96`)
- Aura score (karma) tracked per action: post vote, comment vote, bookmark received
- Aura badge tier: Observer → Chronicler → Archivist → etc.
- Optional: real username, bio, pronouns, age

### Content features
- Image uploads (8MB limit, stored as static files)
- Polls (per-post, time-limited, anonymous votes)
- Ephemeral posts (auto-expire in 24h)
- Verified location posts (lat/lng confirmed via browser)
- Tags (up to 6 per post)
- 6 categories: Campus, Cafe, Nightlife, Culture, Food, Commute

### Social graph
- Votes (up/down) on posts and comments
- Bookmarks
- Block users (hides their content from your feed)
- Report system (admin-reviewed queue)
- Threaded comments with reply-to

### Direct Messages
- 1:1 conversations
- Fernet-encrypted content at rest
- Read receipts

### Notifications (real-time)
- 9 event types: vote_post, vote_comment, comment, reply, bookmark, report_resolved, dm, poll_closed, admin_message
- Unread count badge in topbar

### Trending
- Place activity score: quiet / low / active / hot
- Calculated from post recency per place
- Shown in sidebar as street score chips

### Admin panel
- `/api/admin/*` endpoints
- Ban users, resolve reports, send admin notifications

### Internationalisation
- Full i18n via language context
- Language toggle in topbar (globe icon)

---

## API Endpoints (summary)

```
GET  /api/health
GET  /api/feed                   — main feed with filters
POST /api/posts                  — create post (auth required)
GET  /api/posts/{id}             — post detail + comments
POST /api/posts/{id}/comments    — add comment
POST /api/votes                  — cast vote (up/down)
POST /api/bookmarks              — toggle bookmark
POST /api/reports                — submit report
POST /api/blocks                 — toggle block

GET  /api/users/me               — current viewer
GET  /api/users/{id}             — public profile
PATCH /api/users/me              — update profile

GET  /api/notifications          — inbox
PATCH /api/notifications/{id}    — mark read

GET  /api/polls/{id}             — poll with results
POST /api/polls/{id}/vote        — cast poll vote

GET  /api/messages               — conversation list
GET  /api/messages/{id}          — message thread
POST /api/messages/{id}          — send DM

GET  /api/trending/places        — place activity feed

POST /api/media/upload           — image upload (multipart)

GET  /api/auth/google            — OAuth start
GET  /api/auth/google/callback   — OAuth callback
POST /api/auth/logout

GET  /api/admin/reports          — moderation queue
POST /api/admin/users/{id}/ban
POST /api/admin/notifications    — broadcast
```

---

## Rate Limiting

| Endpoint | Limit |
|----------|-------|
| POST /posts | 10/minute |
| POST /comments | 20/minute |
| POST /votes | 60/minute |
| POST /media/upload | 10/minute |
| GET /feed | 60/minute |

---

## Infrastructure (current local setup)

```
Frontend: npm run dev → localhost:3000
Backend:  uvicorn app.main:app --host localhost --port 8000 --reload
Database: Neon Postgres (serverless, free tier, 0.5 GB)
```

**Environment variables needed:**

Backend (`.env`):
```
ACTIVE_DB_TARGET=supabase          # "local" for SQLite dev
SUPABASE_DB_URL=postgresql+psycopg://...neon.tech/neondb?sslmode=require
SESSION_SECRET=<32-byte hex>
ENCRYPTION_KEY=<Fernet key>
GOOGLE_CLIENT_ID=...
GOOGLE_CLIENT_SECRET=...
GOOGLE_REDIRECT_URI=http://localhost:8000/api/auth/google/callback
```

Frontend (`.env.local`):
```
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api
NEXT_PUBLIC_GOOGLE_MAPS_API_KEY=...  (only for nav links, not maps)
```

---

## Production Deployment (path forward)

| Component | Recommended |
|-----------|-------------|
| Frontend | Vercel (Next.js native) |
| Backend | Railway / Render / Fly.io |
| Database | Neon (already set up) or Supabase |
| Media storage | AWS S3 / Cloudflare R2 (replace local uploads/) |
| CDN | Cloudflare |

Cost at zero users: ~$0/month (all free tiers)
Cost at 10k DAU: ~$50-100/month estimated

---

## What makes Sheheri different

1. **Place is the identity, not the user** — You find content by location, not by following people
2. **Anonymous but not toxic** — Aura system rewards good content, block/report removes bad actors
3. **Map as primary UI** — Most social apps have a feed; Sheheri's explore view is a live city map
4. **Zero third-party map cost** — OpenStreetMap + Leaflet, no Google Maps billing
5. **Ephemeral content** — 24-hour posts for time-sensitive observations
6. **Location verification** — GPS-stamped posts build trust without doxxing

---

## Phase 2 ideas (not yet built)

- Mohallas: neighborhood-level sub-communities within a city
- Story chains: linked qisse (sequential storytelling)
- Audio drops: voice notes tied to locations
- City leaderboard: top aura users per city
- Push notifications (PWA / FCM)
- Multi-city support with city selector
- Moderation AI (auto-flag toxic content)

---

*Last updated: April 2026*
