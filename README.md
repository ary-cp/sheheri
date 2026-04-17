# Sheheri

Sheheri is a place-first city storytelling app.

- `apps/backend`: Python FastAPI backend with SQLAlchemy (SQLite locally, Supabase Postgres online)
- `apps/frontend`: Next.js app with an interactive, app-like UI

## Features implemented from the DB pattern

- Users: anonymous name + profile, aura, ban/delete flags
- Posts: title/content/image/tags/place/category
- Comments: threaded replies + optional media URL
- Votes: for posts and comments
- Reports: for users/posts/comments
- Bookmarks: saved posts
- Blocks: hide users from your feed
- Aura history: reputation ledger

## Run (local)

Backend:

```bash
cd apps/backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --app-dir .
```

Frontend:

```bash
cd apps/frontend
npm install
npm run dev
```

Set `NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8000/api` in `apps/frontend/.env.local`.
