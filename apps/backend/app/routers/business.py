from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..database import ReleaseSessionRoute, get_db
from ..dependencies import get_current_user, get_optional_user, require_admin
from ..models import Block, BusinessReview, FlashOffer, Place, User, utcnow
from ..rate_limit import limiter
from ..schemas import BusinessRegister, BusinessVerification, FlashOfferCreate
from ..services.business import active_offer_query, business_profile, merchant_is_public, serialize_offer
from ..spatial import distance_expression, within_expression

router = APIRouter(prefix="/api", tags=["business"], route_class=ReleaseSessionRoute)


def locked_user(db, user_id):
    return db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))


def can_trade(user):
    if user.is_deleted or user.is_banned or user.moderation_status not in ("active", "warning"):
        raise HTTPException(403, "Account cannot publish business offers.")


def can_trade_as_owner(user):
    """What the account itself is told. A shadowban must not be revealed to its
    owner, so ghost mode is not refused here; its business and offers are kept
    out of every public listing instead (merchant_is_public, active_offer_query)."""
    if user.is_deleted or user.is_banned:
        raise HTTPException(403, "Account cannot publish business offers.")


def blocked_merchants(viewer):
    return select(Block.blocked_id).where(Block.blocker_id == viewer.id, Block.status == "active")


@router.post("/business/register")
@limiter.limit("5/minute")
def register(request: Request, payload: BusinessRegister, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user = locked_user(db, viewer.id)
    can_trade_as_owner(user)
    changes = payload.model_dump()
    changed = any(getattr(user, key) != value for key, value in changes.items())
    if changed:
        # An identical retry preserves verification. Changed business details
        # require review again and cannot silently change a verified identity.
        user.is_verified_business = False
        for key, value in changes.items():
            setattr(user, key, value)
        db.execute(update(FlashOffer).where(FlashOffer.business_id == user.id).values(is_active=False))
    db.commit()
    return {"business": business_profile(user), "status": "verified" if user.is_verified_business else "pending"}


@router.post("/business/offers", status_code=201)
@limiter.limit("10/minute")
def create_offer(request: Request, payload: FlashOfferCreate, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user = locked_user(db, viewer.id)
    can_trade_as_owner(user)
    if not user.is_verified_business:
        raise HTTPException(403, "Business verification is required before publishing offers.")
    places = db.scalars(select(Place).where(Place.business_id == user.id, Place.status == "approved").order_by(Place.id)).all()
    place_id = payload.place_id
    if place_id is None and len(places) == 1:
        place_id = places[0].id
    place = next((p for p in places if p.id == place_id), None)
    if not place:
        raise HTTPException(422, "Choose an approved place linked to your business by an admin.")
    now = utcnow()
    expiry = payload.expires_at or now + timedelta(hours=24)
    if not now < expiry <= now + timedelta(hours=24):
        raise HTTPException(422, "Offer expiry must be in the future, within 24 hours.")
    active_count = db.scalar(select(func.count()).select_from(FlashOffer).where(
        FlashOffer.business_id == user.id, FlashOffer.is_active.is_(True), FlashOffer.expires_at > now))
    if active_count >= 5:
        raise HTTPException(409, "At most five active offers per business. End an offer before publishing another.")
    offer = FlashOffer(business_id=user.id, place_id=place.id, title=payload.title,
                       description=payload.description, discount_tag=payload.discount_tag,
                       created_at=now, expires_at=expiry)
    db.add(offer)
    db.commit()
    return {"offer": serialize_offer(offer, user, place)}


@router.patch("/business/offers/{offer_id}/end")
def end_offer(offer_id: str, viewer: User = Depends(get_current_user), db: Session = Depends(get_db)):
    offer = db.scalar(select(FlashOffer).where(FlashOffer.id == offer_id).with_for_update())
    if not offer or (offer.business_id != viewer.id and not viewer.is_admin):
        raise HTTPException(404, "Offer not found.")
    offer.is_active = False
    db.commit()
    return {"id": offer.id, "is_active": False}


@router.get("/business/offers/nearby")
def nearby_offers(lat: float | None = Query(default=None, ge=-90, le=90),
                  lng: float | None = Query(default=None, ge=-180, le=180),
                  radius_m: float = Query(default=1000, ge=50, le=10000),
                  place_id: str | None = Query(default=None, max_length=40),
                  limit: int = Query(default=20, ge=1, le=100),
                  viewer: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if (lat is None) != (lng is None):
        raise HTTPException(422, "Provide both latitude and longitude.")
    now = utcnow()
    stmt = active_offer_query(now)
    if place_id:
        stmt = stmt.where(Place.id == place_id)
    if viewer:
        stmt = stmt.where(User.id.not_in(blocked_merchants(viewer)))
    if lat is not None:
        distance = distance_expression(db, Place, lat, lng)
        stmt = stmt.add_columns(distance.label("distance_m")).where(within_expression(db, Place, lat, lng, radius_m)).order_by(distance, FlashOffer.created_at.desc(), FlashOffer.id.desc())
    else:
        stmt = stmt.order_by(FlashOffer.created_at.desc(), FlashOffer.id.desc())
    rows = db.execute(stmt.limit(limit + 1)).all()
    return {"offers": [serialize_offer(r[0], r[1], r[2], r[3] if lat is not None else None) for r in rows[:limit]],
            "has_more": len(rows) > limit, "server_time": now.isoformat() + "Z"}


@router.get("/business/{business_id}")
def get_business(business_id: str, viewer: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    user = db.get(User, business_id)
    private = viewer and (viewer.id == business_id or viewer.is_admin)
    if not user or not user.business_name or user.is_deleted or (not private and not merchant_is_public(user)):
        raise HTTPException(404, "Business not found.")
    if viewer and db.scalar(select(Block.id).where(Block.blocker_id == viewer.id, Block.blocked_id == business_id, Block.status == "active")):
        raise HTTPException(404, "Business not found.")
    places = db.scalars(select(Place).where(Place.business_id == business_id, Place.status == "approved").order_by(Place.name)).all()
    offers = db.execute(active_offer_query().where(User.id == business_id).order_by(FlashOffer.expires_at, FlashOffer.id).limit(5)).all()
    return {"business": business_profile(user),
            "places": [{"id": p.id, "name": p.name} for p in places],
            "offers": [serialize_offer(*r) for r in offers]}


@router.get("/admin/businesses")
def review_queue(verified: bool = False, limit: int = Query(default=50, ge=1, le=100),
                 admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(User).where(User.business_name.is_not(None), User.is_verified_business == verified,
                                       User.is_deleted.is_(False)).order_by(User.created_at, User.id).limit(limit)).all()
    return {"businesses": [business_profile(user) for user in rows]}


@router.post("/admin/businesses/{business_id}/verify")
def verify_business(business_id: str, payload: BusinessVerification, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = locked_user(db, business_id)
    if not user or not all((user.business_name, user.business_category, user.business_phone, user.business_address)):
        raise HTTPException(404, "Business registration not found.")
    place = None
    if payload.action == "approve":
        can_trade(user)
        place = db.scalar(select(Place).where(Place.id == payload.place_id, Place.status == "approved").with_for_update().execution_options(populate_existing=True))
        if not place:
            raise HTTPException(422, "Select an approved place after checking merchant ownership.")
        if place.business_id and place.business_id != user.id:
            raise HTTPException(409, "This place is already linked to another business.")
        place.business_id = user.id
        user.is_verified_business = True
    else:
        user.is_verified_business = False
        db.execute(update(FlashOffer).where(FlashOffer.business_id == user.id).values(is_active=False))
        db.execute(update(Place).where(Place.business_id == user.id).values(business_id=None))
    db.add(BusinessReview(business_id=user.id, admin_id=admin.id, place_id=place.id if place else None,
                          action=payload.action, reason=payload.reason))
    db.commit()
    return {"business": business_profile(user)}
