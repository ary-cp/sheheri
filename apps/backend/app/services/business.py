"""Public merchant/offer projections shared by business and place routes."""
from sqlalchemy import and_, select
from ..models import FlashOffer, Place, User, utcnow


def merchant_is_public(user):
    return bool(user and user.is_verified_business and not user.is_deleted
                and not user.is_banned and user.moderation_status in ("active", "warning"))


def merchant_summary(user):
    return {"id": user.id, "business_name": user.business_name,
            "business_category": user.business_category, "is_verified_business": True}


def business_profile(user):
    return {"id": user.id, "business_name": user.business_name,
            "business_category": user.business_category,
            "business_phone": user.business_phone, "business_address": user.business_address,
            "is_verified_business": user.is_verified_business,
            "created_at": user.created_at.isoformat() + "Z"}


def active_offer_query(now=None):
    return (select(FlashOffer, User, Place)
            .join(User, User.id == FlashOffer.business_id)
            .join(Place, and_(Place.id == FlashOffer.place_id, Place.business_id == User.id))
            .where(FlashOffer.is_active.is_(True), FlashOffer.expires_at > (now or utcnow()),
                   User.is_verified_business.is_(True), User.is_deleted.is_(False),
                   User.is_banned.is_(False), User.moderation_status.in_(["active", "warning"]),
                   Place.status == "approved"))


def serialize_offer(offer, merchant, place, meters=None):
    return {"id": offer.id, "business_id": offer.business_id, "place_id": offer.place_id,
            "title": offer.title, "description": offer.description,
            "discount_tag": offer.discount_tag, "is_active": offer.is_active,
            "created_at": offer.created_at.isoformat() + "Z",
            "expires_at": offer.expires_at.isoformat() + "Z",
            "distance_m": round(meters, 1) if meters is not None else None,
            "business": merchant_summary(merchant),
            "place": {"id": place.id, "name": place.name,
                      "latitude": place.latitude, "longitude": place.longitude}}
