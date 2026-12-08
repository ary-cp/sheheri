from __future__ import annotations

from random import choice, randint, random, sample

from sqlalchemy import select

from .database import SessionLocal, init_db
from .models import Comment, Poll, PollOption, Post
from .services.social import ensure_viewer, join_tags, toggle_bookmark, toggle_vote


CATEGORIES = ["Campus", "Cafe", "Nightlife", "Culture", "Food", "Commute"]
PLACES = [
    "Connaught Place",
    "Khan Market",
    "Bandra Bandstand",
    "Lajpat Nagar",
    "Indiranagar",
    "Park Street",
    "Jubilee Hills",
    "Sector 17 Plaza",
]

TITLES = [
    "People come here for one thing and stay for another",
    "This lane gets honest after 11 pm",
    "The nicest corner in the city hides behind this storefront",
    "Everyone pretends this spot is overrated, but it delivers",
    "There is a whole second life happening around this place",
    "The vibe changes completely after sunset",
]

BODY_LINES = [
    "You can feel the city exhale here. Strangers are softer, staff are quicker, and nobody rushes you out.",
    "If you know where to sit, you see every story unfold. Dates, breakups, gossip, and solo people reclaiming their night.",
    "The food is fine, but the real reason people return is the feeling that this place belongs to the neighborhood.",
    "There is always one table where people are building something big. It makes the room feel charged in the best way.",
    "The crowd is mixed enough that you never feel watched, which is why people are bolder and more honest here.",
]

COMMENT_LINES = [
    "Agreed. The energy changes the second the music drops.",
    "This is the first truly accurate review I have seen of this place.",
    "Only locals talk about this corner like that.",
    "The staff notice everything and somehow never make it awkward.",
    "I thought I was the only one who felt this.",
    "Going there on weekdays is a completely different story.",
]

TAG_SETS = [
    ["after-dark", "safe-space"],
    ["late-night", "real-talk"],
    ["student-zone", "people-watch"],
    ["comfort-food", "soft-launch"],
    ["live-music", "city-lore"],
]

POLL_QUESTIONS = [
    ("Best time to visit?", ["Morning", "Afternoon", "Evening", "Late night"]),
    ("Worth the hype?", ["Absolutely", "Overrated", "Hidden gem", "Depends on the day"]),
    ("Best thing about this spot?", ["Vibe", "Food", "People", "Location"]),
]


def seed_demo_if_needed() -> None:
    init_db()
    with SessionLocal() as db:
        already_seeded = db.scalar(select(Post.id))
        if already_seeded:
            return

        users = [ensure_viewer(db, None) for _ in range(7)]
        # Make the first user an admin for testing
        users[0].is_admin = True
        db.commit()

        posts: list[Post] = []
        for i in range(16):
            author = choice(users)
            is_ephemeral = i == 15  # Last post is ephemeral for demo
            post = Post(
                user_id=author.id,
                title=choice(TITLES),
                content=f"{choice(BODY_LINES)} {choice(BODY_LINES)}",
                place=choice(PLACES),
                category=choice(CATEGORIES),
                image_url="https://images.unsplash.com/photo-1514933651103-005eec06c04b?auto=format&fit=crop&w=1200&q=80"
                if random() > 0.55
                else None,
                tags=join_tags(choice(TAG_SETS)),
                is_ephemeral=is_ephemeral,
                expires_at=None,  # Will be set by create_post in real usage
            )
            db.add(post)
            posts.append(post)

        db.commit()

        # Add polls to a few posts
        for post in posts[:3]:
            question, options = choice(POLL_QUESTIONS)
            poll = Poll(post_id=post.id, question=question)
            db.add(poll)
            db.flush()
            for label in options:
                db.add(PollOption(poll_id=poll.id, label=label))
        db.commit()

        for post in posts:
            comment_authors = sample(users, k=randint(2, min(5, len(users))))
            root_comments: list[Comment] = []
            for author in comment_authors:
                comment = Comment(post_id=post.id, user_id=author.id, content=choice(COMMENT_LINES))
                db.add(comment)
                post.comment_count += 1
                root_comments.append(comment)
            db.commit()

            if root_comments and random() > 0.35:
                parent = choice(root_comments)
                reply_author = choice([user for user in users if user.id != parent.user_id])
                reply = Comment(
                    post_id=post.id,
                    user_id=reply_author.id,
                    reply_to_id=parent.id,
                    content=choice(COMMENT_LINES),
                )
                db.add(reply)
                post.comment_count += 1
                db.commit()

        for post in posts:
            voters = [user for user in users if user.id != post.user_id]
            for voter in sample(voters, k=randint(2, min(5, len(voters)))):
                toggle_vote(db, voter.id, "post", post.id, choice([1, 1, 1, -1]))
            if random() > 0.45 and voters:
                toggle_bookmark(db, choice(voters).id, post.id)


if __name__ == "__main__":
    seed_demo_if_needed()
    print("Seed complete.")
