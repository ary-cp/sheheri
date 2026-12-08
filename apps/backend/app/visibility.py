from sqlalchemy import and_, or_, select
from .models import Comment, Place, Post, User, utcnow


def user_visibility(viewer_id=None):
    return and_(User.is_deleted.is_(False), User.is_banned.is_(False),
                or_(User.moderation_status != "ghost_mode", User.id == viewer_id) if viewer_id else User.moderation_status != "ghost_mode")


def comment_visibility(viewer_id=None):
    return and_(Comment.is_deleted.is_(False), Comment.user.has(user_visibility(viewer_id)))


def post_visibility(viewer_id=None):
    return and_(
        Post.is_deleted.is_(False),
        or_(Post.expires_at.is_(None), Post.expires_at > utcnow()),
        Post.user.has(user_visibility(viewer_id)),
        or_(Post.place_id.is_(None), Post.place_id.in_(select(Place.id).where(Place.status == "approved"))),
    )
