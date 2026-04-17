from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User
from ..schemas import ProfileUpdate
from ..services.social import build_profile, ensure_viewer, generate_alias, serialize_user


router = APIRouter(prefix="/api/users", tags=["users"])


@router.post("/bootstrap")
def bootstrap_user(
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    viewer = ensure_viewer(db, x_viewer_id)
    return {"viewer": serialize_user(viewer)}


@router.patch("/{user_id}")
def update_user_profile(user_id: str, payload: ProfileUpdate, db: Session = Depends(get_db)) -> dict[str, object]:
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found.")

    changes = payload.model_dump(exclude_unset=True)
    if "anonymous_name" in changes and changes["anonymous_name"]:
        exists = db.scalar(select(User).where(User.anonymous_name == changes["anonymous_name"], User.id != user_id))
        if exists:
            changes["anonymous_name"] = generate_alias(db)

    for field, value in changes.items():
        setattr(user, field, value)
    db.commit()
    db.refresh(user)
    return {"viewer": serialize_user(user)}


@router.get("/{user_id}/profile")
def get_profile(
    user_id: str,
    x_viewer_id: str | None = Header(default=None, alias="X-Viewer-Id"),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    return build_profile(db, user_id, x_viewer_id)
