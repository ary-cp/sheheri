"""Import existing interactions and initialize versioned karma snapshots.

python -m app.migrate_lifetime_aura            preview: what would change, per profile; nothing is kept
python -m app.migrate_lifetime_aura --apply    write receipts for stored votes and saves, and the first snapshots

Review the preview and take a backup before --apply: it deliberately replaces
unearned, seeded and per-click balances with the calculated score. Erased
history cannot be reconstructed. Run it after the schema migration.

One profile at a time, each in its own short transaction, so no more than one
account row is ever held and the API can stay up while it runs. It can be run
again at any time: a receipt exists at most once, and a profile whose score
is already published as calculated gets no new snapshot.
"""
import argparse
from sqlalchemy import select
from .database import SessionLocal
from .models import User
from .services.aura import import_existing, lifetime_summary


def migrate(session, apply=False):
    changes = []
    ids = session.scalars(select(User.id).order_by(User.id)).all()
    session.rollback()
    for user_id in ids:
        user = session.scalar(select(User).where(User.id == user_id).with_for_update(key_share=True).execution_options(populate_existing=True))
        if user is None:
            session.rollback()
            continue
        before = user.aura
        import_existing(session, user_id)
        changes.append({"user_id": user_id, "before": before, "after": user.aura, "interactions": lifetime_summary(session, user_id)["totals"]})
        if apply:
            session.commit()
        else:
            session.rollback()
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as session:
        for row in migrate(session, args.apply):
            print(row)
    print("Initialized karma snapshots." if args.apply else "Preview only; nothing was kept.")


if __name__ == "__main__":
    main()
