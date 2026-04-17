create table if not exists public.users (
  id text primary key,
  google_sid text unique,
  username text,
  anonymous_name text not null unique,
  bio text,
  pronouns text,
  age integer,
  profile_image text,
  created_at timestamp not null default timezone('utc', now()),
  is_deleted boolean not null default false,
  is_banned boolean not null default false,
  aura integer not null default 0
);

create table if not exists public.posts (
  id text primary key,
  user_id text not null references public.users(id) on delete cascade,
  title text not null,
  content text not null,
  image_url text,
  is_deleted boolean not null default false,
  tags text,
  place text not null,
  category text not null,
  created_at timestamp not null default timezone('utc', now()),
  vote_score integer not null default 0,
  comment_count integer not null default 0,
  bookmark_count integer not null default 0,
  report_count integer not null default 0
);

create table if not exists public.comments (
  id text primary key,
  post_id text not null references public.posts(id) on delete cascade,
  user_id text not null references public.users(id) on delete cascade,
  reply_to_id text references public.comments(id) on delete set null,
  content text not null,
  created_at timestamp not null default timezone('utc', now()),
  deleted_at timestamp,
  media_url text,
  vote_score integer not null default 0,
  report_count integer not null default 0,
  is_deleted boolean not null default false
);

create table if not exists public.votes (
  id text primary key,
  target_type text not null,
  target_id text not null,
  user_id text not null references public.users(id) on delete cascade,
  net_addition integer not null,
  created_at timestamp not null default timezone('utc', now()),
  constraint uq_vote_actor_target unique (user_id, target_type, target_id)
);

create table if not exists public.reports (
  id text primary key,
  target_type text not null,
  target_id text not null,
  reporter_id text not null references public.users(id) on delete cascade,
  description text not null,
  status text not null default 'open',
  reviewed_by text,
  created_at timestamp not null default timezone('utc', now()),
  resolved_at timestamp
);

create table if not exists public.bookmarks (
  id text primary key,
  user_id text not null references public.users(id) on delete cascade,
  post_id text not null references public.posts(id) on delete cascade,
  saved_at timestamp not null default timezone('utc', now()),
  constraint uq_bookmark_user_post unique (user_id, post_id)
);

create table if not exists public.aura_history (
  id text primary key,
  user_id text not null references public.users(id) on delete cascade,
  target_id text not null,
  target_type text not null,
  change integer not null,
  reason text not null,
  created_at timestamp not null default timezone('utc', now())
);

create table if not exists public.blocks (
  id text primary key,
  blocker_id text not null references public.users(id) on delete cascade,
  blocked_id text not null references public.users(id) on delete cascade,
  blocked_at timestamp not null default timezone('utc', now()),
  status text not null default 'active',
  constraint uq_block_pair unique (blocker_id, blocked_id)
);
