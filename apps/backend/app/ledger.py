"""Insert-once ledger rows.

A reward or a penalty is granted by claiming a row whose primary key is derived
from the thing being rewarded or penalised. The database's unique key picks the
single winner, so a double click, a client retry or two workers running at the
same moment cannot grant it twice.
"""
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert


def claim(session, model, **values) -> bool:
    """INSERT ... ON CONFLICT DO NOTHING. True only for the caller that inserted.

    The row joins the caller's open transaction: if that transaction rolls back,
    the claim is released with it.
    """
    table = model.__table__
    insert = postgres_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    key = next(iter(table.primary_key.columns))
    # RETURNING yields a row only when one was inserted. The driver's rowcount
    # is not reported for INSERT on PostgreSQL, so it cannot be the signal.
    statement = insert(table).values(**values).on_conflict_do_nothing().returning(key)
    return session.execute(statement).first() is not None
