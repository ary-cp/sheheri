"""Remove recorded legacy click/save bonuses, preserving other Aura sources.

Read-only by default. Never reset balances from incomplete history/seed data.
"""
import argparse
from uuid import NAMESPACE_URL, uuid5
from sqlalchemy import func, select
from .database import SessionLocal
from .models import AuraHistory, AuraSnapshot, LifetimeInteraction, User
from .services.social import apply_aura_change

LEGACY_BONUSES = (
    "community participation (upvote)",
    "community participation (upvote removed)",
    "story bookmarked",
    "bookmark removed",
)


def reconcile(session, apply=False):
    changes = []
    users = session.scalars(select(User).where(User.is_deleted.is_(False), User.is_banned.is_(False)).order_by(User.id).with_for_update(key_share=True) if apply else select(User).where(User.is_deleted.is_(False), User.is_banned.is_(False)).order_by(User.id)).all()
    for user in users:
        # The lifetime policy supersedes incremental legacy corrections.
        if session.scalar(select(AuraSnapshot.id).where(AuraSnapshot.user_id == user.id).limit(1)) or session.scalar(select(LifetimeInteraction.id).where(LifetimeInteraction.recipient_id == user.id).limit(1)) or session.scalar(select(AuraHistory.id).where(AuraHistory.user_id == user.id, AuraHistory.reason.in_(("Lifetime Aura policy applied", "Lifetime interaction milestone"))).limit(1)):
            continue
        marker = "aur_" + uuid5(NAMESPACE_URL, "sheheri:action-bonus-cleanup:v1:" + user.id).hex
        if session.get(AuraHistory, marker):
            continue
        bonus = session.scalar(select(func.coalesce(func.sum(AuraHistory.change), 0)).where(AuraHistory.user_id == user.id, AuraHistory.reason.in_(LEGACY_BONUSES)))
        if not bonus:
            continue
        changes.append({"user_id": user.id, "change": -int(bonus)})
        if apply:
            correction = apply_aura_change(session, user.id, -int(bonus), "Legacy click/save bonus correction", user.id, "user")
            if correction:
                correction.id = marker
    if apply:
        session.commit()
    return changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as session:
        rows = reconcile(session, args.apply)
        for row in rows:
            print(row["user_id"], f'{row["change"]:+d}')
        print(f'{len(rows)} balances {"corrected" if args.apply else "would change; read-only check"}.')


if __name__ == "__main__":
    main()
