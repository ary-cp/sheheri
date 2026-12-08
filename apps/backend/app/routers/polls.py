from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from ..database import ReleaseSessionRoute, get_db
from ..dependencies import get_current_user
from ..models import User
from ..rate_limit import limiter
from ..schemas import PollVoteCreate
from ..services.social import cast_poll_vote


router = APIRouter(prefix="/api/polls", tags=["polls"], route_class=ReleaseSessionRoute)


@router.post("/vote")
@limiter.limit("30/minute")
def vote_on_poll(
    request: Request,
    payload: PollVoteCreate,
    viewer: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return cast_poll_vote(db, viewer.id, payload.poll_id, payload.option_id)
