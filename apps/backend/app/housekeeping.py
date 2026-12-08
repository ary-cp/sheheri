"""What the moderation sweep does besides moderation: erasing what has run out.

- request receipts older than 7 days (services/receipts.py)
- sealed records of deleted accounts whose time is up (services/account.py)
- data past its retention period, and photos waiting to be erased
  (services/retention.py; one process at a time on PostgreSQL)

The API runs this every MODERATION_SWEEP_MINUTES. With the in-process sweep
switched off (MODERATION_SWEEP_MINUTES=0), `python -m app.moderation_worker`
runs it instead: before round 4 the worker ran the moderation sweep only, so
with that set-up nothing was ever erased.
"""
import logging

log = logging.getLogger("sheheri.housekeeping")


def purge_receipts() -> int:
    from .database import SessionLocal
    from .services.receipts import purge
    with SessionLocal() as session:
        return purge(session)


def purge_holds() -> int:
    from .database import SessionLocal
    from .services.account import purge_holds as purge
    with SessionLocal() as session:
        return purge(session)


def purge_retention() -> dict[str, int]:
    from .config import get_settings
    from .database import SessionLocal
    from .services.retention import purge_expired_once
    return purge_expired_once(SessionLocal, get_settings())


STEPS = (("request receipts", purge_receipts), ("deleted-account records", purge_holds), ("retention", purge_retention))


def run_housekeeping() -> dict[str, object]:
    """Every step, each on its own: one that fails does not stop the others."""
    results: dict[str, object] = {}
    for name, step in STEPS:
        try:
            results[name] = step()
        except Exception:
            log.exception("Housekeeping step failed: %s", name)
            results[name] = "failed"
    erased = results.get("retention")
    if isinstance(erased, dict) and any(erased.values()) and not erased.get("skipped"):
        log.info("Retention: %s", ", ".join(f"{k} {v}" for k, v in erased.items() if v))
    return results
