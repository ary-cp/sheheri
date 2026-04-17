export const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_BASE_URL ?? 'http://127.0.0.1:8000/api';

const VIEWER_STORAGE_KEY = 'sheheri.viewer.id';

export type UserSummary = {
  id: string;
  username: string | null;
  anonymous_name: string;
  bio: string | null;
  pronouns: string | null;
  age: number | null;
  profile_image: string | null;
  created_at: string;
  is_deleted: boolean;
  is_banned: boolean;
  aura: number;
};

export type PostRecord = {
  id: string;
  title: string;
  content: string;
  image_url: string | null;
  tags: string[];
  place: string;
  category: string;
  created_at: string;
  vote_score: number;
  comment_count: number;
  bookmark_count: number;
  report_count: number;
  viewer_vote: -1 | 1 | null;
  viewer_bookmarked: boolean;
  author: UserSummary;
};

export type CommentRecord = {
  id: string;
  post_id: string;
  reply_to_id: string | null;
  reply_to_author: string | null;
  content: string;
  media_url: string | null;
  created_at: string;
  deleted_at: string | null;
  vote_score: number;
  report_count: number;
  viewer_vote: -1 | 1 | null;
  author: UserSummary;
};

export type FeedResponse = {
  posts: PostRecord[];
  filters: {
    categories: string[];
    places: string[];
    top_tags: Array<{ name: string; count: number }>;
  };
  spotlight: UserSummary | null;
  stats: {
    total_posts: number;
    total_places: number;
    total_tags: number;
  };
};

export type PostDetailResponse = {
  post: PostRecord;
  comments: CommentRecord[];
  related_posts: PostRecord[];
};

export type ProfileResponse = {
  viewer: UserSummary;
  can_edit: boolean;
  stats: {
    posts: number;
    comments: number;
    bookmarks: number;
    aura: number;
    blocks: number;
  };
  posts: PostRecord[];
  bookmarks: PostRecord[];
  aura_history: Array<{
    id: string;
    target_id: string;
    target_type: string;
    change: number;
    reason: string;
    created_at: string;
  }>;
  blocked_users: UserSummary[];
};

type RequestOptions = Omit<RequestInit, 'body'> & {
  body?: unknown;
  viewerId?: string | null;
};

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers = new Headers(options.headers);

  if (options.body !== undefined) {
    headers.set('Content-Type', 'application/json');
  }

  if (options.viewerId) {
    headers.set('X-Viewer-Id', options.viewerId);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
    cache: 'no-store',
  });

  if (!response.ok) {
    let message = 'Request failed.';
    try {
      const payload = await response.json();
      message = payload.detail || payload.error || message;
    } catch {}
    throw new Error(message);
  }

  return (await response.json()) as T;
}

export function readViewerId(): string | null {
  if (typeof window === 'undefined') {
    return null;
  }
  return window.localStorage.getItem(VIEWER_STORAGE_KEY);
}

export function storeViewerId(viewerId: string) {
  if (typeof window === 'undefined') {
    return;
  }
  window.localStorage.setItem(VIEWER_STORAGE_KEY, viewerId);
}

export function clearViewerId() {
  if (typeof window === 'undefined') {
    return;
  }
  window.localStorage.removeItem(VIEWER_STORAGE_KEY);
}

export async function bootstrapViewer(existingViewerId?: string | null) {
  return request<{ viewer: UserSummary }>('/users/bootstrap', {
    method: 'POST',
    viewerId: existingViewerId,
  });
}

export async function fetchFeed(
  params: {
    search?: string;
    category?: string;
    place?: string;
    sort?: string;
    limit?: number;
  },
  viewerId?: string | null,
) {
  const searchParams = new URLSearchParams();
  if (params.search) searchParams.set('search', params.search);
  if (params.category) searchParams.set('category', params.category);
  if (params.place) searchParams.set('place', params.place);
  if (params.sort) searchParams.set('sort', params.sort);
  if (params.limit) searchParams.set('limit', String(params.limit));
  const suffix = searchParams.toString() ? `?${searchParams.toString()}` : '';
  return request<FeedResponse>(`/feed${suffix}`, { viewerId });
}

export async function fetchPostDetail(postId: string, viewerId?: string | null) {
  return request<PostDetailResponse>(`/posts/${postId}`, { viewerId });
}

export async function createPost(
  payload: {
    title: string;
    content: string;
    place: string;
    category: string;
    tags: string[];
    image_url?: string | null;
  },
  viewerId?: string | null,
) {
  return request<{ post: PostRecord; viewer: { id: string } }>('/posts', {
    method: 'POST',
    body: payload,
    viewerId,
  });
}

export async function submitComment(
  postId: string,
  payload: { content: string; reply_to_id?: string | null; media_url?: string | null },
  viewerId?: string | null,
) {
  return request<{ comment: CommentRecord; post: PostRecord }>(`/posts/${postId}/comments`, {
    method: 'POST',
    body: payload,
    viewerId,
  });
}

export async function castVote(
  payload: { target_type: 'post' | 'comment'; target_id: string; value: -1 | 1 },
  viewerId?: string | null,
) {
  return request<{ target: PostRecord | CommentRecord; viewer_vote: -1 | 0 | 1 }>('/votes', {
    method: 'POST',
    body: payload,
    viewerId,
  });
}

export async function toggleBookmark(postId: string, viewerId?: string | null) {
  return request<{ saved: boolean; post: PostRecord }>('/bookmarks', {
    method: 'POST',
    body: { post_id: postId },
    viewerId,
  });
}

export async function reportContent(
  payload: { target_type: 'user' | 'post' | 'comment'; target_id: string; description: string },
  viewerId?: string | null,
) {
  return request<{ status: string }>('/reports', {
    method: 'POST',
    body: payload,
    viewerId,
  });
}

export async function toggleBlock(blockedId: string, viewerId?: string | null) {
  return request<{ blocked: boolean; blocked_user: UserSummary }>('/blocks', {
    method: 'POST',
    body: { blocked_id: blockedId },
    viewerId,
  });
}

export async function fetchProfile(userId: string, viewerId?: string | null) {
  return request<ProfileResponse>(`/users/${userId}/profile`, { viewerId });
}

export async function updateProfile(
  userId: string,
  payload: {
    username?: string;
    anonymous_name?: string;
    bio?: string;
    pronouns?: string;
    age?: number | null;
    profile_image?: string;
  },
) {
  return request<{ viewer: UserSummary }>(`/users/${userId}`, {
    method: 'PATCH',
    body: payload,
    viewerId: userId,
  });
}

export function formatRelativeTime(timestamp: string) {
  const date = new Date(timestamp);
  const diffMinutes = Math.floor((Date.now() - date.getTime()) / 60000);

  if (diffMinutes < 1) return 'just now';
  if (diffMinutes < 60) return `${diffMinutes}m ago`;

  const diffHours = Math.floor(diffMinutes / 60);
  if (diffHours < 24) return `${diffHours}h ago`;

  const diffDays = Math.floor(diffHours / 24);
  if (diffDays < 7) return `${diffDays}d ago`;

  return date.toLocaleDateString('en-IN', {
    day: 'numeric',
    month: 'short',
  });
}
