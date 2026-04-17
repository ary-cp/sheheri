from typing import Literal

from pydantic import BaseModel, Field, HttpUrl


class ProfileUpdate(BaseModel):
    username: str | None = Field(default=None, max_length=60)
    anonymous_name: str | None = Field(default=None, min_length=3, max_length=40)
    bio: str | None = Field(default=None, max_length=240)
    pronouns: str | None = Field(default=None, max_length=40)
    age: int | None = Field(default=None, ge=13, le=120)
    profile_image: HttpUrl | None = None


class PostCreate(BaseModel):
    title: str = Field(min_length=6, max_length=120)
    content: str = Field(min_length=16, max_length=2200)
    place: str = Field(min_length=2, max_length=120)
    category: str = Field(min_length=3, max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=6)
    image_url: HttpUrl | None = None


class CommentCreate(BaseModel):
    content: str = Field(min_length=2, max_length=1200)
    reply_to_id: str | None = None
    media_url: HttpUrl | None = None


class VoteCreate(BaseModel):
    target_type: Literal["post", "comment"]
    target_id: str
    value: Literal[-1, 1]


class BookmarkToggle(BaseModel):
    post_id: str


class ReportCreate(BaseModel):
    target_type: Literal["user", "post", "comment"]
    target_id: str
    description: str = Field(min_length=8, max_length=320)


class BlockToggle(BaseModel):
    blocked_id: str
