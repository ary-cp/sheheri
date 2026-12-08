"""Explicit, versioned PostgreSQL migrations. Check is read-only by default.

python -m app.migrate            what is pending, and what the code expects that
                                 this database does not have yet (changes nothing)
python -m app.migrate --apply    install the extensions, create missing tables,
                                 then run every pending migrations/*.sql in order
"""
import argparse
from pathlib import Path
from sqlalchemy import inspect, text
from sqlalchemy.exc import DBAPIError
from .database import Base, engine

REQUIRED_EXTENSIONS = ("postgis", "pg_trgm")


def schema_report(conn):
    """Read-only: what the models expect that the connected database lacks."""
    from . import models, models_sos  # noqa: F401
    present = set(conn.execute(text("SELECT extname FROM pg_extension")).scalars())
    gaps = [f"extension {name} is not installed" for name in REQUIRED_EXTENSIONS if name not in present]
    existing: dict[str, set[str]] = {}
    for table_name, column_name in conn.execute(text("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = current_schema()")):
        existing.setdefault(table_name, set()).add(column_name)
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            gaps.append(f"table {table.name} is missing")
            continue
        gaps.extend(f"column {table.name}.{column.name} is missing" for column in table.columns if column.name not in existing[table.name])
    # Unique keys the race fixes depend on: a database created by older code
    # can lack one even though every table and column is there.
    from .db_check import missing_unique_keys
    gaps.extend(f"unique key {item} is missing (see python -m app.db_check)" for item in missing_unique_keys(conn)
                if item.split(" ", 1)[0] in existing)
    return gaps


def bootstrap(conn):
    """Make an empty or older database ready for the versioned files: they ALTER
    tables such as users and posts, so those have to exist first."""
    from . import models, models_sos  # noqa: F401
    for name in REQUIRED_EXTENSIONS:
        conn.exec_driver_sql(f"CREATE EXTENSION IF NOT EXISTS {name}")
    Base.metadata.create_all(bind=conn)


def migration_files():
    return sorted((Path(__file__).resolve().parents[1] / "migrations").glob("*.sql"))


def installed_versions(target):
    with target.connect() as conn:
        if not inspect(conn).has_table("sheheri_schema_versions"):
            return set()
        return set(conn.execute(text("SELECT version FROM sheheri_schema_versions")).scalars())


def apply_all(target):
    """Bootstrap, then run every pending file once, each in its own transaction.
    Returns the names it applied. Safe to run again: applied files are skipped."""
    with target.begin() as conn:
        conn.exec_driver_sql("SELECT pg_advisory_xact_lock(475000)")
        conn.exec_driver_sql("SET LOCAL statement_timeout = 0")   # a migration may rewrite every row
        bootstrap(conn)
    installed = installed_versions(target)
    applied = []
    for path in migration_files():
        if path.stem in installed:
            continue
        with target.begin() as conn:
            conn.exec_driver_sql("SELECT pg_advisory_xact_lock(475000)")
            conn.exec_driver_sql("CREATE TABLE IF NOT EXISTS sheheri_schema_versions (version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
            if conn.execute(text("SELECT 1 FROM sheheri_schema_versions WHERE version=:v"), {"v": path.stem}).first():
                continue
            conn.exec_driver_sql("SET LOCAL statement_timeout = 0")
            print("Applying " + path.name)
            conn.exec_driver_sql(path.read_text(encoding="utf-8-sig"))
            conn.execute(text("INSERT INTO sheheri_schema_versions(version) VALUES (:v)"), {"v": path.stem})
            applied.append(path.name)
    return applied


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if engine.dialect.name != "postgresql":
        print("SQLite development uses additive initialization; PostGIS migrations target PostgreSQL.")
        return
    if args.apply:
        try:
            apply_all(engine)
        except DBAPIError as error:
            # Each file is one transaction, so the file named last above left nothing behind.
            reason = str(getattr(error, "orig", None) or error).strip()
            raise SystemExit("That migration failed and was rolled back; nothing from it was kept. Earlier files stay applied.\n\n" + reason) from None
        pending = []
    else:
        installed = installed_versions(engine)
        pending = [path.name for path in migration_files() if path.stem not in installed]
        for name in pending:
            print("Pending " + name)
    with engine.connect() as conn:
        gaps = schema_report(conn)
    for gap in gaps:
        print("Schema gap: " + gap)
    if args.apply:
        print("Applied, but the gaps above are not covered by any migration file. Add them before starting the API." if gaps else "Database matches the code.")
    elif pending or gaps:
        print("No changes applied. Use --apply after reviewing the migration and taking a backup.")
    else:
        print("Nothing pending. Database matches the code.")


if __name__ == "__main__":
    main()
