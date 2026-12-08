import asyncio
import functools
import weakref
from typing import AsyncGenerator

import anyio
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import create_engine, event
from sqlalchemy.exc import DataError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


settings = get_settings()

engine_kwargs: dict[str, object] = {"pool_pre_ping": True}

if settings.resolved_database_url.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    # Limits apply per process. Keep pilot instances within managed PG quotas.
    engine_kwargs["pool_size"] = max(1, settings.db_pool_size)
    engine_kwargs["max_overflow"] = max(0, settings.db_max_overflow)
    engine_kwargs["pool_timeout"] = 30
    engine_kwargs["pool_recycle"] = 1800
    engine_kwargs["pool_pre_ping"] = True
    if settings.db_transaction_pooler:
        # Behind PgBouncer in transaction mode a prepared statement lives on a
        # server connection the next transaction may not get (DB_TRANSACTION_POOLER).
        engine_kwargs["connect_args"] = {"prepare_threshold": None}

engine = create_engine(settings.resolved_database_url, **engine_kwargs)


def tune_postgres_session(dbapi_connection, _record) -> None:
    """Settings every PostgreSQL connection of this app runs with.

    JIT compilation is meant for long analytic queries, and the planner switches
    it on by estimated cost alone. A feed in a dense area crosses that cost
    (tens of thousands of posts inside the circle), and compiling then took
    longer than running the query: measured at 300,000 posts, 50 km of Mumbai
    sorted by trending took 3.4 s with JIT and 0.64 s without. Committed so a
    later rollback cannot undo it.
    """
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("SET jit = off")
        # A runaway statement is cancelled instead of holding this connection
        # (and the request) for good; a transaction left open is closed so its
        # row locks cannot stall everyone voting on the same post.
        cursor.execute(f"SET statement_timeout = {max(0, int(settings.db_statement_timeout_ms))}")
        cursor.execute(f"SET idle_in_transaction_session_timeout = {max(0, int(settings.db_idle_transaction_timeout_ms))}")
    finally:
        cursor.close()
    dbapi_connection.commit()


if engine.dialect.name == "postgresql":
    event.listen(engine, "connect", tune_postgres_session)
if engine.dialect.name == "sqlite":
    from .spatial import distance_m

    @event.listens_for(engine, "connect")
    def register_distance(connection, _record):
        connection.create_function("sheheri_distance_m", 4, distance_m, deterministic=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


# A request must never hold a pooled connection while it waits for a thread.
# Sync endpoints, sync dependencies and FastAPI's check of a sync endpoint's
# return value all run on one thread pool (40 threads per process), and the
# connection pool is smaller. When a request that had finished its database work
# kept its connection while queuing for a thread, and the threads were taken by
# requests queuing for a connection, each side waited for the other until the
# 30-second pool timeout answered 500 (measured: 300 upvotes on one post in the
# same second, half of them failed after up to two minutes). So:
#   - the sign-in dependencies end their read before returning
#     (dependencies.release_connection);
#   - every route closes the request's session as soon as the endpoint returns,
#     on the endpoint's own thread (ReleaseSessionRoute below);
#   - a session still open at teardown is closed on a few threads of its own.
_limiters: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, anyio.CapacityLimiter]]" = weakref.WeakKeyDictionary()


def private_limiter(name: str, tokens: int) -> anyio.CapacityLimiter:
    """A small set of threads, per event loop, that ordinary requests never use."""
    loop = asyncio.get_running_loop()
    limiters = _limiters.setdefault(loop, {})
    if name not in limiters:
        limiters[name] = anyio.CapacityLimiter(tokens)
    return limiters[name]


async def get_db() -> AsyncGenerator[Session, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        if db.in_transaction():
            await anyio.to_thread.run_sync(db.close, limiter=private_limiter("close", 16))
        else:
            db.close()   # no transaction, no connection: nothing to wait for


class ReleaseSessionRoute(APIRoute):
    """Route class of every router: a sync endpoint closes its database session
    on its own thread as soon as it returns.

    FastAPI checks a sync endpoint's return value on the thread pool before it
    runs the dependency teardown. Without this, the session (its transaction,
    its row locks and its connection) stayed open through that wait. Endpoints
    return plain data, so nothing reads the session after they return.
    """

    def get_route_handler(self):
        dependant = self._dependant_in_use()
        call = dependant.call
        if call is not None and not asyncio.iscoroutinefunction(call) and not getattr(call, "releases_session", False):
            @functools.wraps(call)
            def endpoint(**values):
                try:
                    return call(**values)
                finally:
                    for value in values.values():
                        if isinstance(value, Session):
                            value.close()
            endpoint.releases_session = True
            dependant.call = endpoint
        return super().get_route_handler()

    def _dependant_in_use(self):
        """The dependant that super().get_route_handler() builds the handler from.

        Up to FastAPI 0.12x that is the route's own. Newer versions build a
        separate one each time a router is included in the app and hand it over
        in a context variable while they call get_route_handler(); the session
        must be released by that one, or the release silently stops happening
        (the test of this route class catches it).
        """
        try:
            from fastapi.routing import _effective_route_context_var
        except ImportError:
            return self.dependant
        context = _effective_route_context_var.get()
        if context is not None and getattr(context, "original_route", None) is self and getattr(context, "dependant", None) is not None:
            return context.dependant
        return self.dependant


async def refuse_unstorable_input(_request, error: DataError) -> JSONResponse:
    """Input that passed validation but that PostgreSQL cannot store, above all a
    NUL character in any text (fuzzing found it: a profile edit answered 500).
    The request is at fault, not the server; it is still logged."""
    import logging
    logging.getLogger("sheheri").warning("Refused input the database cannot store: %s", getattr(error, "orig", error))
    return JSONResponse({"detail": "The request contains a value that cannot be stored (for example a NUL character)."}, status_code=422)


async def overloaded(_request, _error) -> JSONResponse:
    """No database connection became free within the pool timeout: the server
    is overloaded, not broken. 503 with Retry-After lets clients and monitoring
    tell the two apart (it used to be a plain 500)."""
    import logging
    logging.getLogger("sheheri").warning("Database pool exhausted; answered 503")
    return JSONResponse({"detail": "The server is busy. Please try again in a moment."}, status_code=503, headers={"Retry-After": "5"})


def init_db() -> None:
    from . import models  # noqa: F401
    from . import models_sos  # noqa: F401

    # Never drop an existing database on startup. PostgreSQL upgrades are explicit
    # versioned migrations; SQLite gets only additive development columns.
    if engine.dialect.name == "sqlite":
        from sqlalchemy import inspect, text
        additions = {
            "users": {
                "aura_vote_eligible": "BOOLEAN NOT NULL DEFAULT TRUE",
                "moderation_status": "VARCHAR(20) NOT NULL DEFAULT 'active'",
                "is_verified_business": "BOOLEAN NOT NULL DEFAULT FALSE",
                "business_name": "VARCHAR(120)", "business_category": "VARCHAR(60)",
                "business_phone": "VARCHAR(20)", "business_address": "VARCHAR(255)",
            },
            "posts": {"place_id": "VARCHAR(40) REFERENCES places(id)", "location": "TEXT"},
            "places": {"business_id": "VARCHAR(40) REFERENCES users(id)"},
            "direct_messages": {"hidden_from_recipient": "BOOLEAN NOT NULL DEFAULT FALSE"},
        }
        inspector = inspect(engine)
        with engine.begin() as connection:
            for table, columns in additions.items():
                if not inspector.has_table(table):
                    continue
                existing = {c['name'] for c in inspector.get_columns(table)}
                for name, definition in columns.items():
                    if name not in existing:
                        connection.execute(text(f'ALTER TABLE {table} ADD COLUMN {name} {definition}'))
    else:
        from sqlalchemy import text
        with engine.connect() as connection:
            installed = set(connection.execute(text("SELECT extname FROM pg_extension")).scalars())
        if "postgis" not in installed:
            # Without it the places table (geography column) cannot be created
            # and startup would die on a raw SQL error.
            raise RuntimeError(
                "This PostgreSQL database does not have PostGIS installed.\n"
                "     Run once from apps/backend: python -m app.migrate --apply"
            )
        if "pg_trgm" not in installed:
            import logging
            logging.getLogger("sheheri").warning("pg_trgm is not installed: duplicate-place checks will fail until you run python -m app.migrate --apply")
    Base.metadata.create_all(bind=engine)
    if engine.dialect.name == "sqlite":
        # create_all does not add indexes to tables that already existed.
        with engine.begin() as connection:
            connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_users_is_verified_business ON users (is_verified_business)")
            connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_places_business_id ON places (business_id)")
            connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_users_aura ON users (aura)")
            connection.exec_driver_sql("CREATE INDEX IF NOT EXISTS ix_notifications_user_created ON notifications (user_id, created_at)")
    if engine.dialect.name == "postgresql":
        # create_all adds missing tables, never missing columns. An older
        # database that was not migrated starts fine and then fails on the
        # first request that touches such a column, so say it here.
        import logging
        from .migrate import schema_report
        with engine.connect() as connection:
            gaps = schema_report(connection)
        if gaps:
            logging.getLogger("sheheri").error("The database lacks parts of the schema this code expects (%s). Run: python -m app.migrate --apply", "; ".join(gaps[:10]))
