import time

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from ..database import ReleaseSessionRoute, get_db
from ..dependencies import get_optional_user
from ..models import User
from ..services.social import build_trending


router = APIRouter(prefix="/api/trending", tags=["trending"], route_class=ReleaseSessionRoute)

# Trending is the same for every viewer except an account in ghost mode, which
# must still find its own posts counted. For everybody else it is computed at
# most once a minute per process: it reads a whole day of posts (40,000 at
# 100,000 people), or a week with ?hours=168.
CACHE_SECONDS = 60


@router.get("")
def get_trending(
    request: Request,
    hours: int = Query(default=24, ge=1, le=168),
    db: Session = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
) -> dict[str, object]:
    if viewer is not None and viewer.moderation_status == "ghost_mode":
        return build_trending(db, hours, viewer.id)
    cache = getattr(request.app.state, "trending_cache", None)
    if cache is None:
        cache = request.app.state.trending_cache = {}
    now = time.monotonic()
    cached = cache.get(hours)
    if cached is None or cached[0] <= now:
        cached = cache[hours] = (now + CACHE_SECONDS, build_trending(db, hours, None))
    return cached[1]
