"""PostGIS storage in PostgreSQL; deterministic SQLite fallback for local development."""
import math
from sqlalchemy import Text, cast, func
from sqlalchemy.types import UserDefinedType


class Geography(UserDefinedType):
    cache_ok = True

    def get_col_spec(self, **kw):
        return "geography(POINT,4326)"

    def bind_expression(self, value):
        return cast(value, self)


location_type = Geography().with_variant(Text(), "sqlite")


def point_text(lat: float, lng: float) -> str:
    return f"SRID=4326;POINT({lng} {lat})"


# Where an anonymous post was written is kept only to the nearest point of this
# grid: 0.0025 degrees, about 280 m north-south and 250-275 m east-west across
# India. Posts that are not attached to a listed place used to keep the exact
# GPS fix of the phone, and the feed's distance from any point a stranger chose
# (to 0.1 m) let three requests find it to within a few metres: often a home.
# Migration 009 rounds the posts written before this change in the same way.
LOCATION_GRID_DEGREES = 0.0025


def coarse_point(lat: float, lng: float) -> tuple[float, float]:
    """The grid point nearest to (lat, lng): what is stored for a post without a place."""
    def snap(value: float) -> float:
        return round(math.floor(value / LOCATION_GRID_DEGREES + 0.5) * LOCATION_GRID_DEGREES, 6)
    return snap(lat), snap(lng)


def coarse_distance(meters: float | None) -> float | None:
    """Distance to a post without a place, in 50 m steps (never below 50 m)."""
    if meters is None:
        return None
    return float(max(50, int(meters / 50 + 0.5) * 50))


def distance_m(lat1, lng1, lat2, lng2):
    if None in (lat1, lng1, lat2, lng2):
        return None
    rad = math.radians
    a = math.sin(rad(lat2 - lat1) / 2) ** 2 + math.cos(rad(lat1)) * math.cos(rad(lat2)) * math.sin(rad(lng2 - lng1) / 2) ** 2
    return 6371008.8 * 2 * math.asin(math.sqrt(min(1, max(0, a))))


def origin_point(lat, lng):
    return cast(func.ST_SetSRID(func.ST_Point(lng, lat), 4326), Geography())


def distance_expression(session, model, lat, lng):
    if session.get_bind().dialect.name == "postgresql":
        return func.ST_Distance(model.location, origin_point(lat, lng))
    return func.sheheri_distance_m(lat, lng, model.latitude, model.longitude)


def within_expression(session, model, lat, lng, radius):
    if session.get_bind().dialect.name == "postgresql":
        return func.ST_DWithin(model.location, origin_point(lat, lng), radius)
    return distance_expression(session, model, lat, lng) <= radius
