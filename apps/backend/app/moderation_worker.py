"""Automatic moderation sweep, outside the API process.

The API already runs this sweep itself every MODERATION_SWEEP_MINUTES, also
when MODERATION_AUTO_ENFORCE is false (it is what ends a timed shadowban). Use
this when the in-process sweep is switched off (MODERATION_SWEEP_MINUTES=0),
from cron or a supervisor, or to run one sweep by hand. Each sweep also erases
what has run out (app/housekeeping.py), as the in-process sweep does:

    python -m app.moderation_worker            one sweep, then exit
    python -m app.moderation_worker --watch    one sweep every --minutes
"""
import argparse
import logging
import time

from .housekeeping import run_housekeeping
from .services.moderation import run_sweep

log = logging.getLogger("sheheri.moderation")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--watch", action="store_true")
    parser.add_argument("--minutes", type=int, default=15)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    while True:
        try:
            result = run_sweep()
            log.info("Automatic moderation sweep: %s", result)
        except Exception:
            # The database being away for one sweep must not end a worker that
            # is meant to keep running. A single run still fails loudly.
            if not args.watch:
                raise
            result = None
            log.exception("Automatic moderation sweep could not run; trying again in %s minute(s)", max(1, args.minutes))
        log.info("Housekeeping: %s", run_housekeeping())       # each step catches and logs its own failure
        if not args.watch:
            raise SystemExit(1 if result["failed"] else 0)
        time.sleep(max(1, args.minutes) * 60)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
