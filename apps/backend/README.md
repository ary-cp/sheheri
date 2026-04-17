# Sheheri Backend

Python backend for Sheheri using FastAPI + SQLAlchemy.

## Database targets

- Local: SQLite via `LOCAL_DATABASE_URL`
- Online: Supabase Postgres via `SUPABASE_DB_URL`

Select with `ACTIVE_DB_TARGET=local` or `ACTIVE_DB_TARGET=supabase`.

## Run

```bash
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --reload --app-dir .
```

Health check: `GET /api/health`

## Seed demo data

If `AUTO_SEED_DEMO=true`, demo seed runs automatically on first boot when the DB is empty.

Manual seed:

```bash
python -m app.seed
```
