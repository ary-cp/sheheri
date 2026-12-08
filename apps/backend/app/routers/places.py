from difflib import SequenceMatcher
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import ValidationError
from sqlalchemy import String, and_, cast, func, literal, or_, select, text, update
from sqlalchemy.orm import Session

from ..database import ReleaseSessionRoute, get_db
from ..dependencies import get_current_user, get_optional_user, require_admin
from ..ledger import claim
from ..models import AuraReward, Place, Post, User, utcnow
from ..rate_limit import limiter
from ..schemas import ApprovePlaceRequest, ApprovePlaceResponse, CreditInput, PlaceInput, PlaceSubmit, PlaceSubmitResponse, ReviewInput
from ..schemas import normalize_place_text as normalize
from ..spatial import distance_expression, point_text, within_expression
from ..services.business import merchant_is_public, merchant_summary

router = APIRouter(prefix="/api", tags=["places"], route_class=ReleaseSessionRoute)
CATEGORIES = ("cafe", "restaurant", "shop", "campus", "library", "park", "sports", "other")
DUPLICATE_RADIUS_M = 50  # two pins closer than this may be the same place
SAME_PIN_M = 1           # the same pin sent twice, allowing for float rounding
SAME_SPOT_M = 15         # at approval: an approved place this close is shown whatever it is called
DISCOVERY_REWARD = 100   # "First Discoverer" Aura, granted once per approved place
REVIEW_LOCK = 475001     # pg advisory lock: one place review at a time
SUBMIT_LOCK = 475002     # pg advisory lock namespace: one submission per contributor at a time


def visibility(viewer):
    if viewer and viewer.is_admin:
        return Place.status.in_(["approved", "pending"])
    return or_(Place.status == "approved", (Place.status == "pending") & (Place.creator_id == viewer.id)) if viewer else Place.status == "approved"


def accessible(db, place_id, viewer):
    place = db.get(Place, place_id)
    if not place:
        raise HTTPException(404, "Place not found.")
    private = viewer and (viewer.is_admin or place.creator_id == viewer.id)
    if place.status != "approved" and not private:
        raise HTTPException(404, "Place not found.")
    return place


def load_creators(db, places):
    """Every contributor on the page in one query, instead of one lookup per place."""
    ids = {user_id for place in places for user_id in (place.creator_id, place.business_id) if user_id}
    return {user.id: user for user in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}


def serialize_place(db, place, viewer=None, meters=None, count=0, creators=None):
    if not place.creator_id:
        creator = None
    elif creators is not None:
        creator = creators.get(place.creator_id)
    else:
        creator = db.get(User, place.creator_id)
    credit = None
    if place.status == "approved" and place.show_credit and creator:
        credit = {"id": creator.id, "alias": creator.anonymous_name} if not creator.is_deleted else {"id": None, "alias": "Anonymous contributor"}
    private = viewer and (viewer.is_admin or place.creator_id == viewer.id)
    merchant = (creators.get(place.business_id) if creators is not None else db.get(User, place.business_id)) if place.business_id else None
    return {
        "id": place.id, "name": place.name, "category": place.category,
        "description": place.description, "aliases": place.aliases,
        "latitude": place.latitude, "longitude": place.longitude,
        "status": place.status, "post_count": count,
        "distance_m": round(meters, 1) if meters is not None else None,
        "discoverer": credit, "is_owner": bool(viewer and place.creator_id == viewer.id),
        "show_credit": place.show_credit if private else None,
        "review_note": place.review_note if private else None,
        "created_at": place.created_at.isoformat(),
        "business": merchant_summary(merchant) if place.status == "approved" and merchant_is_public(merchant) else None,
    }


def submitted_terms(payload):
    """The submitted name and aliases in comparable form, name first."""
    return list(dict.fromkeys([normalize(payload.name), *payload.aliases]))


def nearby_without_a_name_match(distance, creator_id):
    """What an approval is shown although nothing in the text matches.

    Trigram similarity cannot relate "Sharma Tea Stall" to the same stall
    written in Devanagari, and each approval is worth +100 Aura. So the admin
    also sees an approved place on practically the same spot, and anything the
    same contributor already has within the duplicate radius.
    """
    same_spot = and_(Place.status == "approved", distance <= SAME_SPOT_M)
    return or_(same_spot, Place.creator_id == creator_id) if creator_id else same_spot


def duplicate_query(db, payload, viewer, exclude_id=None, admin_review=False, creator_id=None):
    """Places within 50 m whose name is similar OR that share an alias.

    Proximity is the gate; either text signal then qualifies. Requiring all
    three at once would miss places with no aliases and short acronyms such as
    FC. The one statement returns each row with its distance and, on
    PostgreSQL, its pg_trgm similarity, so nothing is looked up per candidate.
    """
    terms = submitted_terms(payload)
    distance = distance_expression(db, Place, payload.latitude, payload.longitude)
    stmt = select(Place, distance.label("distance_m")).where(
        Place.status.in_(["approved", "pending"]) if admin_review else visibility(viewer),
        within_expression(db, Place, payload.latitude, payload.longitude, DUPLICATE_RADIUS_M),
    )
    if exclude_id:
        stmt = stmt.where(Place.id != exclude_id)
    if db.get_bind().dialect.name == "postgresql":
        name = func.lower(Place.name)
        stored_alias = func.unnest(Place.aliases).column_valued("stored_alias")
        fuzzy_alias = select(literal(1)).where(or_(*(stored_alias.op("%")(term) for term in terms))).exists()
        # Exact matches also cover names pg_trgm cannot break into trigrams.
        shared_alias = or_(Place.aliases.overlap(terms), name.in_(terms[1:])) if terms[1:] else Place.aliases.overlap(terms)
        # Best trigram score of the stored name against anything submitted.
        similarity = func.greatest(*(func.similarity(name, term) for term in terms))
        stmt = (
            stmt.add_columns(similarity.label("name_similarity"), or_(shared_alias, fuzzy_alias).label("alias_match"))
            .where(or_(*(name.op("%")(term) for term in terms), name == terms[0], shared_alias, fuzzy_alias, *([nearby_without_a_name_match(distance, creator_id)] if admin_review else [])))
            # Public places first: a page of pending look-alikes must never
            # push an approved duplicate out of the list an approval checks.
            .order_by(Place.status, similarity.desc(), distance, Place.id)
            .limit(8)
        )
    else:
        stmt = stmt.order_by(Place.created_at).limit(100)
    return stmt


def duplicate_candidates(db, payload, viewer, exclude_id=None, admin_review=False, creator_id=None):
    terms = submitted_terms(payload)
    postgres = db.get_bind().dialect.name == "postgresql"
    rows = db.execute(duplicate_query(db, payload, viewer, exclude_id, admin_review, creator_id)).all()
    creators = load_creators(db, [row[0] for row in rows])
    results = []
    for row in rows:
        place, meters = row[0], row[1]
        if postgres:
            score, alias_hit = float(row.name_similarity), bool(row.alias_match)
        else:
            # SQLite has no pg_trgm: an explicit development approximation.
            stored_name, stored_aliases = normalize(place.name), list(place.aliases or [])
            alias_hit = bool(set(terms).intersection(stored_aliases)) or stored_name in terms[1:]
            score = max(SequenceMatcher(None, term, stored_name).ratio() for term in terms)
            fuzzy = max([SequenceMatcher(None, term, alias).ratio() for term in terms for alias in stored_aliases], default=0)
            nearby = admin_review and ((place.status == "approved" and meters <= SAME_SPOT_M) or (creator_id is not None and place.creator_id == creator_id))
            if max(score, fuzzy) < .55 and not alias_hit and not nearby:
                continue
        match = {"name_similarity": round(score, 2), "alias": alias_hit}
        if admin_review:
            match.update(same_spot=place.status == "approved" and meters <= SAME_SPOT_M, same_contributor=creator_id is not None and place.creator_id == creator_id)
        results.append({**serialize_place(db, place, viewer, meters, creators=creators), "match": match})
    if not postgres:
        results.sort(key=lambda item: (item["status"], -item["match"]["name_similarity"], item["distance_m"]))
    return results[:8]


@router.get("/places")
def list_places(lat: float = Query(ge=-90, le=90), lng: float = Query(ge=-180, le=180),
                radius_m: int = Query(default=5000, ge=100, le=50000), search: str = Query(default="", max_length=120),
                viewer: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    stmt = select(Place, distance_expression(db, Place, lat, lng).label("distance")).where(visibility(viewer), within_expression(db, Place, lat, lng, radius_m))
    if search.strip():
        from ..services.feed import like_pattern
        token = like_pattern(normalize(search))
        aliases = Place.aliases.contains([normalize(search)]) if db.get_bind().dialect.name == "postgresql" else cast(Place.aliases, String).like('%"' + normalize(search) + '"%')
        stmt = stmt.where(or_(func.lower(Place.name).like(token, escape="\\"), aliases))
    rows = db.execute(stmt.order_by("distance", Place.id).limit(201)).all()
    has_more = len(rows) > 200
    rows = rows[:200]
    if not rows:
        return {"places": [], "has_more": False}
    ids = [row[0].id for row in rows]
    from ..services.social import get_blocked_ids
    counts_stmt = select(Post.place_id, func.count()).join(User, User.id == Post.user_id).where(
        Post.place_id.in_(ids), Post.is_deleted.is_(False), User.is_banned.is_(False), User.is_deleted.is_(False),
        or_(Post.expires_at.is_(None), Post.expires_at > utcnow()),
        or_(User.moderation_status != "ghost_mode", Post.user_id == viewer.id) if viewer else User.moderation_status != "ghost_mode",
    )
    blocked = get_blocked_ids(db, viewer.id if viewer else None)
    if blocked:
        counts_stmt = counts_stmt.where(Post.user_id.not_in(blocked))
    counts = dict(db.execute(counts_stmt.group_by(Post.place_id)).all())
    creators = load_creators(db, [place for place, _ in rows])
    return {"places": [serialize_place(db, place, viewer, meters, counts.get(place.id, 0), creators=creators) for place, meters in rows], "has_more": has_more}


@router.post("/places/check")
@limiter.limit("30/minute")
def check_place(request: Request, payload: PlaceInput, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"candidates": duplicate_candidates(db, payload, viewer)}


def find_own_pending(db, viewer, payload):
    """The same person, name, category and pin, still pending: a double tap or
    a client retry, not a second place. A pin moved even a few metres is a new
    submission and goes through the normal duplicate check."""
    return db.scalar(select(Place).where(
        Place.creator_id == viewer.id, Place.status == "pending",
        func.lower(Place.name) == func.lower(payload.name), Place.category == payload.category,
        within_expression(db, Place, payload.latitude, payload.longitude, SAME_PIN_M),
    ).order_by(Place.created_at, Place.id).limit(1))


def create_place(db, viewer, payload, *, strict):
    """Save a submission as pending. Returns (place, candidates, created).

    Pending places are the "ghost state": `visibility` shows them only to the
    person who submitted them and to admins until a review approves them.
    """
    if db.get_bind().dialect.name == "postgresql":
        # One submission at a time per contributor, so two simultaneous taps
        # cannot both pass the "already submitted?" check below.
        db.execute(text("SELECT pg_advisory_xact_lock(:space, hashtext(:contributor))"), {"space": SUBMIT_LOCK, "contributor": viewer.id})
    existing = find_own_pending(db, viewer, payload)
    if existing:
        return existing, duplicate_candidates(db, payload, viewer, exclude_id=existing.id), False
    candidates = duplicate_candidates(db, payload, viewer)
    if strict and candidates and not getattr(payload, "confirmed_distinct", False):
        raise HTTPException(409, {"message": "A similar place already exists within 50 m. Use it, or confirm that yours is a different place.", "candidates": candidates})
    place = Place(**payload.model_dump(exclude={"confirmed_distinct"}), creator_id=viewer.id, location=point_text(payload.latitude, payload.longitude))
    db.add(place); db.commit(); db.refresh(place)
    return place, candidates, True


@router.post("/places", status_code=201)
@limiter.limit("10/hour")
def submit_place(request: Request, response: Response, payload: PlaceInput, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Returns suggestions while allowing genuinely distinct nearby businesses.
    place, candidates, created = create_place(db, viewer, payload, strict=False)
    if not created:
        response.status_code = 200
    return {"place": serialize_place(db, place, viewer), "candidates": candidates}


@router.post("/places/submit", status_code=201, response_model=PlaceSubmitResponse)
@limiter.limit("20/hour")  # a refusal followed by a confirmed resend is two calls for one place
def submit_place_checked(request: Request, response: Response, payload: PlaceSubmit, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Duplicate-preventing submission.

    409 with the candidates when a similar place exists within 50 m; send the
    same body again with confirmed_distinct=true to submit anyway. 200 with
    created=false when this is a repeat of your own pending submission.
    """
    place, candidates, created = create_place(db, viewer, payload, strict=True)
    if not created:
        response.status_code = 200
    return {"place": serialize_place(db, place, viewer), "candidates": candidates, "created": created}


@router.get("/places/{place_id}")
def get_place(place_id: str, viewer: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    place = accessible(db, place_id, viewer)
    return {"place": serialize_place(db, place, viewer)}


@router.patch("/places/{place_id}")
def edit_pending(place_id: str, payload: PlaceInput, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    accessible(db, place_id, viewer)
    # Locked re-read: an approval may be committing right now, and an edit
    # must not slip into a place after it has been reviewed.
    place = db.scalar(select(Place).where(Place.id == place_id).with_for_update().execution_options(populate_existing=True))
    if place.creator_id != viewer.id:
        raise HTTPException(403, "Only the submitter can edit this place.")
    if place.status != "pending":
        raise HTTPException(409, "Submit a suggested edit for an approved place.")
    for key, value in payload.model_dump().items():
        setattr(place, key, value)
    place.location = point_text(payload.latitude, payload.longitude)
    db.commit()
    return {"place": serialize_place(db, place, viewer)}


@router.post("/places/{place_id}/withdraw")
def withdraw(place_id: str, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    accessible(db, place_id, viewer)
    # Locked re-read: a withdrawal must not overwrite an approval (and keep
    # its reward) that committed a moment earlier.
    place = db.scalar(select(Place).where(Place.id == place_id).with_for_update().execution_options(populate_existing=True))
    if place.creator_id != viewer.id or place.status != "pending":
        raise HTTPException(403, "Only your pending submission can be withdrawn.")
    place.status = "withdrawn"; db.commit()
    return {"status": "withdrawn"}


@router.patch("/places/{place_id}/credit")
def set_credit(place_id: str, payload: CreditInput, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    place = accessible(db, place_id, viewer)
    if place.creator_id != viewer.id:
        raise HTTPException(403, "Only the contributor can change their credit.")
    place.show_credit = payload.show_credit; db.commit()
    return {"place": serialize_place(db, place, viewer)}


@router.get("/admin/places")
def review_queue(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(Place).where(Place.status == "pending").order_by(Place.created_at).limit(100)).all()
    creators = load_creators(db, rows)
    return {"places": [serialize_place(db, p, admin, creators=creators) for p in rows]}


def stored_problem(error):
    first = error.errors()[0]
    return f"{'.'.join(str(part) for part in first['loc'])}: {first['msg']}"


def reward_summary(db, place):
    reward = db.get(AuraReward, place.id + "_discover")
    return {"reward_id": reward.reward_id, "amount": reward.amount} if reward else None


def review_place(db, admin, place_id, payload):
    """Approve or reject in ONE transaction: place status, the reward ledger row,
    the recalculated Aura, its history line and the notification commit together
    or not at all."""
    # A shared review lock also prevents two similar submissions being approved
    # concurrently. Row locking serializes double clicks on a single place.
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": REVIEW_LOCK})
    place = db.scalar(select(Place).where(Place.id == place_id).with_for_update())
    if not place:
        raise HTTPException(404, "Place not found.")
    if place.status == "approved" and payload.action == "approve":
        return {"place": serialize_place(db, place, admin), "rewarded": False, "reward": reward_summary(db, place)}
    if place.status != "pending":
        raise HTTPException(409, "Submission is no longer pending.")
    if payload.action == "approve":
        try:
            proposed = PlaceInput(name=place.name, category=place.category, aliases=place.aliases, latitude=place.latitude, longitude=place.longitude)
        except ValidationError as error:
            # Stored before today's rules. It can be rejected, or edited by its contributor and resubmitted.
            raise HTTPException(422, "This submission does not pass today's validation and cannot be approved as it is: " + stored_problem(error))
        candidates = duplicate_candidates(db, proposed, admin, exclude_id=place.id, admin_review=True, creator_id=place.creator_id)
        approved = [p for p in candidates if p["status"] == "approved"]
        if approved and not payload.confirmed_distinct:
            raise HTTPException(409, {"message": "Resolve possible duplicates before approval.", "candidates": approved})
        if approved and len(payload.reason.strip()) < 8:
            raise HTTPException(422, "Explain why this is a distinct place before approving.")
        place.status = "approved"; place.approved_at = utcnow()
        rewarded = False
        if place.creator_id:
            creator = db.scalar(select(User).where(User.id == place.creator_id).with_for_update(key_share=True).execution_options(populate_existing=True))
            reward_id = place.id + "_discover"
            # The ledger row IS the reward. Its key is derived from the place, so
            # the database lets exactly one request insert it, whatever the
            # locks above did. Everyone else gets rewarded=False.
            if creator and not creator.is_banned and not creator.is_deleted and claim(db, AuraReward, reward_id=reward_id, place_id=place.id, user_id=place.creator_id, amount=DISCOVERY_REWARD):
                from ..services.aura import refresh_aura
                db.flush()
                refresh_aura(db, place.creator_id, "First discoverer: approved place", slot="discovery:" + reward_id)
                from ..services.social import create_notification
                create_notification(db, place.creator_id, "place_approved", admin.id, "place", place.id, f"Your place is live. +{DISCOVERY_REWARD} Aura earned.")
                rewarded = True
    else:
        if not payload.reason.strip():
            raise HTTPException(422, "A rejection reason is required.")
        place.status = "rejected"; rewarded = False
    place.reviewed_by = admin.id; place.review_note = payload.reason.strip()
    db.commit()
    return {"place": serialize_place(db, place, admin), "rewarded": rewarded, "reward": reward_summary(db, place)}


@router.post("/admin/places/{place_id}/review")
def approve_place(place_id: str, payload: ReviewInput, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return review_place(db, admin, place_id, payload)


@router.post("/admin/approve_place", response_model=ApprovePlaceResponse)
def approve_place_by_id(payload: ApprovePlaceRequest, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Approve a pending place and grant its First Discoverer reward.

    Safe to call twice (double click, retry): the second call finds the place
    already approved and the reward already in the ledger, and returns
    rewarded=false with the same reward id.
    """
    return review_place(db, admin, payload.place_id, ReviewInput(action="approve", reason=payload.reason, confirmed_distinct=payload.confirmed_distinct))


@router.post("/places/{place_id}/edits", status_code=201)
@limiter.limit("10/hour")
def suggest_edit(request: Request, place_id: str, payload: PlaceInput, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    from ..models import PlaceEdit
    place = accessible(db, place_id, viewer)
    if place.status != "approved":
        raise HTTPException(409, "Only approved places accept suggested edits.")
    edit = PlaceEdit(place_id=place.id, creator_id=viewer.id, proposed=payload.model_dump(exclude={"show_credit"}))
    db.add(edit); db.commit()
    return {"edit_id": edit.id, "status": "pending"}


@router.get("/admin/place-edits")
def edit_queue(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from ..models import PlaceEdit
    edits = db.scalars(select(PlaceEdit).where(PlaceEdit.status == "pending").order_by(PlaceEdit.created_at).limit(100)).all()
    return {"edits": [{"id": e.id, "place_id": e.place_id, "proposed": e.proposed} for e in edits]}


@router.post("/admin/place-edits/{edit_id}/review")
def review_edit(edit_id: str, payload: ReviewInput, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from ..models import PlaceEdit
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": REVIEW_LOCK})
    edit = db.scalar(select(PlaceEdit).where(PlaceEdit.id == edit_id).with_for_update())
    if not edit:
        raise HTTPException(404, "Edit not found.")
    if edit.status != "pending":
        return {"status": edit.status}
    place = db.scalar(select(Place).where(Place.id == edit.place_id).with_for_update())
    if not place or place.status != "approved":
        raise HTTPException(409, "Place is no longer approved.")
    if payload.action == "approve":
        try:
            proposed = PlaceInput(**edit.proposed)
        except ValidationError as error:
            raise HTTPException(422, "This edit does not pass today's validation and cannot be approved as it is: " + stored_problem(error))
        matches = duplicate_candidates(db, proposed, admin, exclude_id=place.id, admin_review=True)
        similar = any(p["status"] == "approved" for p in matches)
        if similar and not payload.confirmed_distinct:
            raise HTTPException(409, "Resolve possible duplicate places before approving this edit.")
        if similar and len(payload.reason.strip()) < 8:
            raise HTTPException(422, "Explain why this is a distinct place before approving.")
        for key, value in proposed.model_dump(exclude={"show_credit"}).items():
            setattr(place, key, value)
        place.location = point_text(proposed.latitude, proposed.longitude)
        # Existing linked posts follow the public place's corrected geography.
        db.execute(update(Post).where(Post.place_id == place.id).values(place=place.name, latitude=place.latitude, longitude=place.longitude, location=place.location))
        edit.status = "approved"
    else:
        if not payload.reason.strip():
            raise HTTPException(422, "A rejection reason is required.")
        edit.status = "rejected"
    edit.reviewed_by = admin.id; edit.review_note = payload.reason.strip(); db.commit()
    return {"status": edit.status}

