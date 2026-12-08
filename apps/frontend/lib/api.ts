// Trailing slashes removed: "…/api/" used to produce "/api//users/me", a 404 on
// every call. An empty value falls back to the local default.
export const API_BASE_URL =
  (process.env.NEXT_PUBLIC_API_BASE_URL || 'http://localhost:8000/api').trim().replace(/\/+$/, '');
export const GOOGLE_MAPS_API_KEY = process.env.NEXT_PUBLIC_GOOGLE_MAPS_API_KEY ?? '';
export const BACKEND_ORIGIN = API_BASE_URL.replace(/\/api$/, '');

// Hosts images may come from besides this backend: Cloudinary (uploads), the
// demo seed's Unsplash photos, and any listed in NEXT_PUBLIC_MEDIA_HOSTS
// (comma separated; keep it in step with the backend's MEDIA_URL_HOSTS).
const MEDIA_HOSTS = new Set([
  'res.cloudinary.com',
  'images.unsplash.com',
  ...(process.env.NEXT_PUBLIC_MEDIA_HOSTS ?? '').split(',').map(host => host.trim().toLowerCase()).filter(Boolean),
]);

/**
 * Resolves an image URL: a relative path (/uploads/...) is served by the
 * backend; a full URL is used only on the backend's own origin or an allowed
 * media host. Anything else (another server, javascript:, data:) returns
 * undefined and is not shown: an image from a server the author chose tells
 * that server who read the post and when.
 */
export function resolveImageUrl(url: string | null | undefined): string | undefined {
  if (!url) return undefined;
  if (/^\/uploads\/[A-Za-z0-9][A-Za-z0-9._-]*$/.test(url)) return `${BACKEND_ORIGIN}${url}`;
  try {
    const parsed = new URL(url);
    if (parsed.origin === BACKEND_ORIGIN && parsed.pathname.startsWith('/uploads/')) return parsed.href;
    if (parsed.protocol === 'https:' && MEDIA_HOSTS.has(parsed.hostname.toLowerCase())) return parsed.href;
  } catch {}
  return undefined;
}

/** A failed API call, with the HTTP status (0: no answer, e.g. offline or blocked). */
export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(message: string, status: number, detail?: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export function errorStatus(error: unknown): number | null {
  return error instanceof ApiError ? error.status : null;
}

// The phone's clock can be wrong (set by hand, or a cheap phone that lost
// it): with the clock three days ahead every new post said "3d ago". Relative
// times are worked out against the server's clock, from GET /users/me.
let clockSkewMs = 0;
export function setServerClock(serverIso: string | null | undefined) {
  const server = serverIso ? Date.parse(serverIso) : NaN;
  if (!Number.isFinite(server)) return;
  const skew = server - Date.now();
  clockSkewMs = Math.abs(skew) > 120_000 ? skew : 0;     // under two minutes is network delay, not a wrong clock
}
export function serverNow() {
  return Date.now() + clockSkewMs;
}

/** Told to the viewer context by any request: the account's session ended
 * (deleted on another device, expired) or the account was suspended meanwhile.
 * Before, the page only showed "User unavailable." or "Account is banned."
 * under a form, and kept looking signed in. */
export const SESSION_ENDED_EVENT = 'sheheri:session-ended';
export const SUSPENDED_EVENT = 'sheheri:suspended';
const OWN_SESSION_PATHS = ['/users/me', '/users/bootstrap', '/auth/'];
function announce(path: string, status: number, detail: unknown) {
  if (typeof window === 'undefined') return;
  if (status === 401 && !OWN_SESSION_PATHS.some(own => path.startsWith(own))) window.dispatchEvent(new Event(SESSION_ENDED_EVENT));
  if (status === 403 && detail === 'Account is banned.') window.dispatchEvent(new Event(SUSPENDED_EVENT));
}

// The backend keeps where an unlisted post was written only to this grid
// (about 250-280 m); the app rounds the same way before sending, so the phone's
// exact position never leaves it.
export const LOCATION_GRID_DEGREES = 0.0025;
export function coarseLocation(lat: number, lng: number) {
  const snap = (value: number) => Math.round(Math.floor(value / LOCATION_GRID_DEGREES + 0.5) * LOCATION_GRID_DEGREES * 1e6) / 1e6;
  return { lat: snap(lat), lng: snap(lng) };
}

/** "350 m" / "1.2 km"; "~" when the post's position is approximate (no listed place). */
export function formatDistance(meters: number | null | undefined, approximate: boolean): string | null {
  if (meters == null) return null;
  const text = meters < 1000 ? `${Math.round(meters)} m` : `${(meters / 1000).toFixed(1)} km`;
  return approximate ? `~${text}` : text;
}

// NOTE: Identity is carried by an httpOnly session cookie (set by the backend
// after /users/bootstrap or Google OAuth callback). The frontend never reads the
// user id out of storage or a header anymore — we just always `credentials: 'include'`.

export type UserSummary = {
  is_admin?: boolean;
  id: string;
  /** Only in the viewer's own record (/users/me), never on other people. */
  username?: string | null;
  anonymous_name: string;
  bio: string | null;
  pronouns: string | null;
  /** Only in the viewer's own record. */
  age?: number | null;
  /** Only in the viewer's own record: which sign-ins can recover this account. */
  google_linked?: boolean;
  github_linked?: boolean;
  profile_image: string | null;
  created_at: string;
  is_deleted: boolean;
  is_banned: boolean;
  aura: number;
  aura_badge: string;
  is_verified_business?: boolean;
  business_name?: string | null;
  business_category?: string | null;
  /** Only in the viewer's own record: the privacy notice this account accepted,
   * and whether it must accept a new one or be reminded of it. */
  consent?: ConsentState;
};

export type ConsentState = {
  notice_version: string;
  accepted_version: string | null;
  accepted_at: string | null;
  /** The notice changed (or was never accepted): ask before going on. */
  required: boolean;
  /** Once a year: the privacy notice. */
  privacy_reminder_due: boolean;
  /** Every three months: the rules and what breaking them leads to. */
  rules_reminder_due: boolean;
};

export type NoticeLanguage = 'en' | 'hi';
export type ConsentInput = { notice_version: string; adult: boolean; language: NoticeLanguage };

export type PollOptionRecord = {
  id: string;
  label: string;
  vote_count: number;
  percentage: number;
};

export type PollRecord = {
  id: string;
  question: string;
  closes_at: string | null;
  is_closed: boolean;
  total_votes: number;
  viewer_vote_option: string | null;
  options: PollOptionRecord[];
};

export type PostRecord = {
  place_id?: string | null;
  distance_m?: number | null;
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
  is_ephemeral: boolean;
  expires_at: string | null;
  is_verified_location: boolean;
  latitude: number | null;
  longitude: number | null;
  poll: PollRecord | null;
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

export type PlaceMeta = {
  name: string;
  count: number;
  last_post_at: string | null;
  /** 4-tier street score: quiet | low | active | hot */
  street_score: 'quiet' | 'low' | 'active' | 'hot';
  recent_48h: number;
};

export type FeedResponse = {
  posts: PostRecord[];
  filters: {
    categories: string[];
    places: string[];
    places_meta?: PlaceMeta[];
    top_tags: Array<{ name: string; count: number }>;
  };
  spotlight: UserSummary | null;
  stats: {
    total_posts: number;
    total_places: number;
    total_tags: number;
  };
  next_cursor: string | null;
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
    discoveries: number;
    pending_places: number;
  };
  discoveries: Array<{ id: string; name: string; category: string; status: 'pending' | 'approved' | 'rejected'; show_credit: boolean; review_note: string; created_at: string }>;
  aura_rules: { policy_version: string; publish_minutes: number; display_step: number; pair_daily_cap: number; min_voters: number; author_daily_cap: number; bookmark_bonus_cap_percent: number; approved_discovery: number; casting_votes: number; views: number };
  aura_status: { policy_version: string; published_at: string | null; next_update_at: string; delayed: boolean; discussion_aura: number; discovery_aura: number; moderation_penalty: number };
  lifetime_interactions: {
    totals: { likes: number; dislikes: number; bookmarks: number };
    unique_people: { likes: number; dislikes: number; bookmarks: number };
    interaction_aura: number; discovery_aura: number; moderation_adjustment: number; calculated_aura: number;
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

export type PublicUserResponse = {
  id: string;
  anonymous_name: string;
  aura: number;
  aura_badge: string;
  bio: string | null;
  pronouns: string | null;
  profile_image: string | null;
  created_at: string;
  post_count: number;
  is_banned: boolean;
};

export type RankingEntry = {
  id: string;
  anonymous_name: string;
  aura: number;
  aura_badge: string;
  bio: string | null;
  post_count: number;
};

export type AuthConfigResponse = {
  google_oauth_enabled: boolean;
  github_oauth_enabled: boolean;
};

export type AuthMeResponse = {
  authenticated: boolean;
  viewer?: UserSummary;
  google_linked?: boolean;
  github_linked?: boolean;
};

export type NotificationRecord = {
  id: string;
  kind: string;
  source_user: UserSummary | null;
  target_type: string;
  target_id: string;
  /** The post to open: the target, or for a comment the post it belongs to. */
  post_id?: string | null;
  summary: string;
  read_at: string | null;
  created_at: string;
};

export type NotificationsResponse = {
  notifications: NotificationRecord[];
  unread_count: number;
};

export type TrendingResponse = {
  period_hours: number;
  top_places: Array<{ name: string; score: number }>;
  top_tags: Array<{ name: string; score: number }>;
  aura_leaderboard: UserSummary[];
  place_legends: Record<string, { user: UserSummary; score: number }>;
};

export type ConversationRecord = {
  id: string;
  other_user: UserSummary;
  last_message: string | null;
  last_message_at: string;
  unread_count: number;
};

export type DirectMessageRecord = {
  id: string;
  conversation_id: string;
  sender: UserSummary;
  content: string;
  created_at: string;
  read_at: string | null;
};

type RequestOptions = Omit<RequestInit, 'body'> & {
  body?: unknown;
  /** Same key on every retry of one draft: the server stores it once. */
  idempotencyKey?: string;
};

/**
 * A key for one draft (a post, a comment, a message). Retrying the same draft
 * after a lost answer reuses it, and the server answers with what it already
 * stored instead of storing it twice. A new draft needs a new key.
 */
export function newRequestKey(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  } catch {}
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}-${Math.random().toString(36).slice(2, 12)}`;
}

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { idempotencyKey, ...init } = options;
  options = init;
  const headers = new Headers(options.headers);

  if (options.body !== undefined) {
    headers.set('Content-Type', 'application/json');
  }
  if (idempotencyKey) headers.set('Idempotency-Key', idempotencyKey);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      // `credentials: 'include'` ships the sheheri_session cookie on every request,
      // which is how the backend knows who the viewer is (Task 1).
      credentials: 'include',
      body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
      cache: 'no-store',
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error;
    throw new ApiError('Could not reach Sheheri. Check your connection and try again.', 0);
  }

  if (!response.ok) {
    let message: unknown = response.status === 429 ? 'Too many requests. Please wait a minute and try again.' : 'Request failed.';
    let detail: unknown;
    try {
      const payload = await response.json();
      detail = payload.detail;
      const rawDetail = payload.detail || payload.error || message;
      if (Array.isArray(rawDetail)) {
        // FastAPI validation errors: show the reasons, not field paths.
        message = rawDetail.map(d => String(d.msg ?? '').replace(/^Value error, /, '')).filter(Boolean).join(' ') || 'Please check what you entered.';
      } else if (typeof rawDetail === 'object') {
        message = rawDetail.message ?? 'Could not complete this request. Please try again.';
      } else {
        message = rawDetail;
      }
    } catch {}
    announce(path, response.status, detail);
    throw new ApiError(String(message), response.status, detail);
  }

  return (await response.json()) as T;
}

// ── Auth / Viewer ─────────────────────────────────────────────────────────────

/**
 * Make the anonymous account, once the person has accepted the privacy notice
 * (the server refuses a new account without it: 428, 409 when the notice
 * changed meanwhile). With a valid cookie it answers with that account.
 */
export async function bootstrapViewer(consent: ConsentInput) {
  return request<{ viewer: UserSummary }>('/users/bootstrap', { method: 'POST', body: { consent } });
}

/** An existing account accepts the current notice (it changed, or predates it). */
export const acceptNotice = (consent: ConsentInput) => request<{ viewer: UserSummary }>('/users/me/consent', { method: 'POST', body: consent });

/** A reminder was shown: the rules (every three months) or the privacy notice (yearly). */
export const markNoticeShown = (kind: 'privacy' | 'rules') => request<{ consent: ConsentState }>('/users/me/notices', { method: 'POST', body: { kind } });

/** Also for a suspended account: which account this cookie belongs to. */
export const fetchAccountStatus = () => request<{ id: string; alias: string; status: string; banned: boolean }>('/users/me/account-status');

/** Fetch the currently authenticated viewer (or 401), with the server's clock. */
export async function fetchCurrentUser() {
  return request<{ viewer: UserSummary; server_time?: string }>('/users/me');
}

export async function fetchAuthConfig() {
  return request<AuthConfigResponse>('/auth/config');
}

export async function fetchAuthMe() {
  return request<AuthMeResponse>('/auth/me');
}

export async function logoutAuth() {
  return request<{ success: boolean }>('/auth/logout', { method: 'POST' });
}

// ── Legal pages and grievances ────────────────────────────────────────────────

export type LegalDetails = {
  notice_version: string;
  minimum_age: number;
  operator: { name: string | null; address: string | null };
  grievance_officer: { name: string | null; email: string | null; phone: string | null };
  privacy_contact: { email: string | null };
  grievance_timelines: { urgent_hours: number; removal_hours: number; resolve_days: number };
  retention: {
    feed_history_days: number; expired_post_keep_days: number; notification_days: number; grievance_days: number;
    deleted_account_hold_days: number; sos_event_days: number; request_receipt_days: number;
  };
  reminders: { privacy_days: number; rules_days: number };
  /** Settings the operator has not filled in yet (the pages say so). */
  missing: string[];
};

let legalCache: Promise<LegalDetails> | null = null;
/** Who runs Sheheri, the grievance officer, time limits and retention, as the server applies them. */
export function fetchLegal(fresh = false): Promise<LegalDetails> {
  if (fresh || !legalCache) {
    legalCache = request<LegalDetails>('/legal');
    legalCache.catch(() => { legalCache = null; });
  }
  return legalCache;
}

export type GrievanceCategory = 'intimate_image' | 'impersonation' | 'content' | 'account' | 'privacy' | 'other';
export type GrievanceStatus = 'open' | 'in_progress' | 'resolved' | 'rejected';
export type GrievanceRecord = {
  id: string; category: GrievanceCategory; status: GrievanceStatus;
  created_at: string; acknowledged_at: string; due_at: string;
  response: string | null; responded_at: string | null; closed_at: string | null;
  /** Only once, to someone without an account: with the ticket number it shows the status later. */
  access_key?: string;
};
export type OfficerGrievance = GrievanceRecord & {
  description: string; target: string | null; contact: string | null; language: NoticeLanguage;
  user_id: string | null; handled_by: string | null; overdue: boolean;
};
export const fileGrievance = (body: { category: GrievanceCategory; description: string; target?: string; contact?: string; language: NoticeLanguage }, idempotencyKey?: string) =>
  request<{ grievance: GrievanceRecord }>('/grievances', { method: 'POST', body, idempotencyKey });
export const fetchMyGrievances = () => request<{ grievances: GrievanceRecord[] }>('/grievances/mine');
/** A ticket filed without an account: the key goes in a header, never in the address (servers log addresses). */
export const fetchGrievanceStatus = (id: string, key: string) =>
  request<{ grievance: GrievanceRecord }>(`/grievances/${encodeURIComponent(id)}`, { headers: { 'X-Ticket-Key': key } });
export const fetchGrievanceQueue = (status: 'open' | 'closed' | 'all' = 'open') =>
  request<{ grievances: OfficerGrievance[] }>(`/admin/grievances?status=${status}`);
export const answerGrievance = (id: string, body: { status: 'in_progress' | 'resolved' | 'rejected'; response?: string }) =>
  request<{ grievance: OfficerGrievance }>(`/admin/grievances/${encodeURIComponent(id)}`, { method: 'POST', body });

// ── Feed & Posts ──────────────────────────────────────────────────────────────

/**
 * The search text to send, or undefined while it is too short to search: the
 * server needs three letters or digits in a row ("चाय" counts: vowel signs are
 * part of the word). Shorter input would read every post on the server.
 */
export function searchable(text: string | null | undefined): string | undefined {
  const value = (text ?? '').trim();
  return /[\p{L}\p{N}\p{M}]{3,}/u.test(value) ? value : undefined;
}

export async function fetchFeed(params: {
  search?: string;
  category?: string;
  place?: string;
  sort?: string;
  limit?: number;
  cursor?: string;
  user_lat?: number;
  user_lng?: number;
  radius_m?: number;
  place_id?: string;
  signal?: AbortSignal;
}) {
  const searchParams = new URLSearchParams();
  if (params.search) searchParams.set('search', params.search);
  if (params.category) searchParams.set('category', params.category);
  if (params.place) searchParams.set('place', params.place);
  if (params.sort) searchParams.set('sort', params.sort);
  if (params.limit) searchParams.set('limit', String(params.limit));
  if (params.cursor) searchParams.set('cursor', params.cursor);
  // About 100 m is enough for a nearby feed, and the exact position of the
  // phone then never appears in a URL (server, proxy and CDN logs keep URLs).
  if (params.user_lat != null) searchParams.set('user_lat', params.user_lat.toFixed(3));
  if (params.user_lng != null) searchParams.set('user_lng', params.user_lng.toFixed(3));
  if (params.radius_m != null) searchParams.set('radius_m', String(params.radius_m));
  if (params.place_id) searchParams.set('place_id', params.place_id);
  const suffix = searchParams.toString() ? `?${searchParams.toString()}` : '';
  return request<FeedResponse>(`/feed${suffix}`, { signal: params.signal });
}

export async function fetchPostDetail(postId: string) {
  return request<PostDetailResponse>(`/posts/${postId}`);
}

export async function createPost(payload: {
  place_id?: string;
  title: string;
  content: string;
  place: string;
  category: string;
  tags: string[];
  image_url?: string | null;
  is_ephemeral?: boolean;
  latitude?: number | null;
  longitude?: number | null;
  poll_question?: string | null;
  poll_options?: string[];
}, idempotencyKey?: string) {
  return request<{ post: PostRecord; viewer: { id: string } }>('/posts', {
    method: 'POST',
    body: payload,
    idempotencyKey,
  });
}

export async function submitComment(
  postId: string,
  payload: { content: string; reply_to_id?: string | null; media_url?: string | null },
  idempotencyKey?: string,
) {
  return request<{ comment: CommentRecord; post: PostRecord }>(`/posts/${postId}/comments`, {
    method: 'POST',
    body: payload,
    idempotencyKey,
  });
}

/** The author removes their own post: hidden from everyone at once. */
export const deletePost = (postId: string) => request<{ id: string; deleted: boolean }>(`/posts/${encodeURIComponent(postId)}`, { method: 'DELETE' });
export const deleteComment = (commentId: string) => request<{ id: string; post_id: string; deleted: boolean }>(`/comments/${encodeURIComponent(commentId)}`, { method: 'DELETE' });

export async function castVote(payload: {
  target_type: 'post' | 'comment';
  target_id: string;
  value: -1 | 0 | 1;
}) {
  return request<{ target: PostRecord | CommentRecord; viewer_vote: -1 | 0 | 1 }>('/votes', {
    method: 'POST',
    body: payload,
  });
}

/** `saved` asks for a state instead of flipping it, so a retry cannot undo the tap. */
export async function toggleBookmark(postId: string, saved?: boolean) {
  return request<{ saved: boolean; post: PostRecord }>('/bookmarks', {
    method: 'POST',
    body: saved === undefined ? { post_id: postId } : { post_id: postId, saved },
  });
}

export async function reportContent(payload: {
  target_type: 'user' | 'post' | 'comment';
  target_id: string;
  description: string;
}) {
  return request<{ status: string }>('/reports', { method: 'POST', body: payload });
}

export async function toggleBlock(blockedId: string) {
  return request<{ blocked: boolean; blocked_user: UserSummary }>('/blocks', {
    method: 'POST',
    body: { blocked_id: blockedId },
  });
}

// ── Profiles & Rankings ───────────────────────────────────────────────────────

export async function fetchProfile(userId: string) {
  return request<ProfileResponse>(`/users/${userId}/profile`);
}

/** Public-facing user card for /profile/[userId]. Safe fields only. */
export async function fetchPublicUser(userId: string) {
  return request<PublicUserResponse>(`/users/${userId}`);
}

export async function fetchRankings() {
  return request<{ rankings: RankingEntry[] }>('/users/rankings');
}

export async function updateProfile(payload: {
  username?: string;
  anonymous_name?: string;
  bio?: string;
  pronouns?: string;
  age?: number | null;
  profile_image?: string;
}) {
  return request<{ viewer: UserSummary }>('/users/me', {
    method: 'PATCH',
    body: payload,
  });
}

/** Delete the account for good; the person types their alias to confirm. */
export const deleteAccount = (confirm: string) => request<{ deleted: boolean }>('/users/me', { method: 'DELETE', body: { confirm } });

/** Everything the app keeps about the viewer, saved as a JSON file. */
export async function downloadMyData() {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}/users/me/export`, { credentials: 'include', cache: 'no-store' });
  } catch {
    throw new ApiError('Could not reach Sheheri. Check your connection and try again.', 0);
  }
  if (!response.ok) {
    let message = response.status === 429 ? 'You can download your data a few times an hour. Try again later.' : 'Could not prepare your data.';
    try { const payload = await response.json(); if (typeof payload.detail === 'string') message = payload.detail; } catch {}
    throw new ApiError(message, response.status);
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'sheheri-my-data.json';
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

// ── Notifications ─────────────────────────────────────────────────────────────

export async function fetchNotifications(unreadOnly = false) {
  const suffix = unreadOnly ? '?unread_only=true' : '';
  return request<NotificationsResponse>(`/notifications${suffix}`);
}

export async function markAllNotificationsRead() {
  return request<{ marked: number }>('/notifications/read-all', { method: 'POST' });
}

export async function markNotificationRead(notificationId: string) {
  return request<{ ok: boolean }>(`/notifications/${notificationId}/read`, { method: 'POST' });
}

export async function fetchUnreadCount() {
  return request<{ unread_count: number }>('/notifications/count');
}

// ── Trending ──────────────────────────────────────────────────────────────────

export async function fetchTrending(hours = 24) {
  return request<TrendingResponse>(`/trending?hours=${hours}`);
}

// ── Polls ─────────────────────────────────────────────────────────────────────

export async function castPollVote(pollId: string, optionId: string) {
  return request<{ poll: PollRecord }>('/polls/vote', {
    method: 'POST',
    body: { poll_id: pollId, option_id: optionId },
  });
}

// ── Direct Messages ───────────────────────────────────────────────────────────

export async function fetchConversations() {
  return request<{ conversations: ConversationRecord[] }>('/messages/conversations');
}

export async function startConversation(recipientId: string, content: string, idempotencyKey?: string) {
  return request<{ conversation: ConversationRecord; message: DirectMessageRecord }>(
    '/messages/conversations',
    { method: 'POST', body: { recipient_id: recipientId, content }, idempotencyKey },
  );
}

export async function fetchMessages(conversationId: string) {
  return request<{ conversation: ConversationRecord; messages: DirectMessageRecord[] }>(
    `/messages/conversations/${conversationId}`,
  );
}

export async function sendMessage(conversationId: string, content: string, idempotencyKey?: string) {
  return request<{ message: DirectMessageRecord }>(
    `/messages/conversations/${conversationId}`,
    { method: 'POST', body: { content }, idempotencyKey },
  );
}

// ── Helpers ───────────────────────────────────────────────────────────────────

export function buildGoogleAuthUrl() {
  // No viewer_id query param — the backend reads the cookie for itself.
  return `${BACKEND_ORIGIN}/api/auth/google`;
}

export function buildGithubAuthUrl() {
  return `${BACKEND_ORIGIN}/api/auth/github`;
}

export function buildGoogleMapsNavigationUrl(place: string) {
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(place)}`;
}

/** A server time: most come in UTC without a zone ("2026-10-21T18:40:00"),
 * which a browser would read as its own local time (5.5 hours off in India). */
export function serverDate(timestamp: string) {
  return new Date(/(?:Z|[+-]\d{2}:?\d{2})$/.test(timestamp) ? timestamp : timestamp + 'Z');
}

export function formatRelativeTime(timestamp: string) {
  const date = serverDate(timestamp);
  const diffMinutes = Math.floor((serverNow() - date.getTime()) / 60000);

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

export type CommunityPlace = {
  id: string; name: string; category: string; description: string; aliases: string[];
  latitude: number; longitude: number; status: 'pending' | 'approved' | 'rejected' | 'withdrawn';
  post_count: number; distance_m: number | null; is_owner: boolean;
  show_credit: boolean | null; review_note: string | null; created_at: string;
  discoverer: { id: string | null; alias: string } | null;
  business?: BusinessSummary | null;
};
export type PlaceInput = { name: string; category: string; description: string; aliases: string[]; latitude: number; longitude: number; show_credit: boolean };
/** About 100 m: enough to find what is nearby. A position from the phone's GPS
 * then never appears in a URL (server, proxy and CDN logs keep URLs), as the
 * privacy notice says. */
function roughly(value: number): string {
  return value.toFixed(3);
}

export function fetchPlaces(params: { lat: number; lng: number; radius_m?: number; search?: string }, signal?: AbortSignal) {
  const query = new URLSearchParams(Object.entries(params).map(([k, v]) => [k, k === 'lat' || k === 'lng' ? roughly(Number(v)) : String(v)]));
  return request<{ places: CommunityPlace[]; has_more: boolean }>(`/places?${query}`, { signal });
}
export const fetchCommunityPlace = (id: string) => request<{ place: CommunityPlace }>(`/places/${encodeURIComponent(id)}`);
export const checkPlace = (body: PlaceInput) => request<{ candidates: CommunityPlace[] }>('/places/check', { method: 'POST', body });
export const submitPlace = (body: PlaceInput) => request<{ place: CommunityPlace; candidates: CommunityPlace[] }>('/places', { method: 'POST', body });
/** Duplicate-checked submission: 409 with `detail.candidates` when a similar place is within 50 m. */
export const submitPlaceChecked = (body: PlaceInput & { confirmed_distinct: boolean }) => request<{ place: CommunityPlace; candidates: CommunityPlace[]; created: boolean }>('/places/submit', { method: 'POST', body });
export const editPendingPlace = (id: string, body: PlaceInput) => request<{ place: CommunityPlace }>(`/places/${id}`, { method: 'PATCH', body });
export const withdrawPlace = (id: string) => request<{ status: string }>(`/places/${id}/withdraw`, { method: 'POST' });
export const setPlaceCredit = (id: string, show_credit: boolean) => request<{ place: CommunityPlace }>(`/places/${id}/credit`, { method: 'PATCH', body: { show_credit } });
export const fetchPlaceReviewQueue = () => request<{ places: CommunityPlace[] }>('/admin/places');
export const reviewPlace = (id: string, action: 'approve' | 'reject', reason = '', confirmed_distinct = false) => request<{ place: CommunityPlace; rewarded: boolean }>(`/admin/places/${id}/review`, { method: 'POST', body: { action, reason, confirmed_distinct } });

export const suggestPlaceEdit = (id: string, body: PlaceInput) => request<{ edit_id: string; status: string }>(`/places/${id}/edits`, { method: 'POST', body });
export const fetchPlaceEditQueue = () => request<{ edits: { id: string; place_id: string; proposed: PlaceInput }[] }>('/admin/place-edits');
export const reviewPlaceEdit = (id: string, action: 'approve' | 'reject', reason = '', confirmed_distinct = false) => request<{ status: string }>(`/admin/place-edits/${id}/review`, { method: 'POST', body: { action, reason, confirmed_distinct } });

export const recordPostView = (id: string) => request<{ recorded: boolean }>(`/posts/${id}/view`, { method: 'POST' });

export type BusinessSummary = { id: string; business_name: string | null; business_category: string | null; is_verified_business: boolean };
export type BusinessProfile = BusinessSummary & { business_phone: string | null; business_address: string | null; created_at: string };
export type BusinessRegistration = { business_name: string; business_category: string; business_phone: string; business_address: string };
export type FlashOffer = {
  id: string; business_id: string; place_id: string | null; title: string; description: string;
  discount_tag: string; created_at: string; expires_at: string; is_active: boolean; distance_m: number | null;
  business: BusinessSummary; place: { id: string; name: string; latitude: number; longitude: number };
};
export type BusinessResponse = { business: BusinessProfile; places: { id: string; name: string }[]; offers: FlashOffer[] };
export const registerBusiness = (body: BusinessRegistration) => request<{ business: BusinessProfile; status: 'pending' | 'verified' }>('/business/register', { method: 'POST', body });
export const fetchBusiness = (id: string) => request<BusinessResponse>(`/business/${encodeURIComponent(id)}`);
export const createFlashOffer = (body: { place_id: string; title: string; description: string; discount_tag: string; expires_at?: string }) => request<{ offer: FlashOffer }>('/business/offers', { method: 'POST', body });
export const endFlashOffer = (id: string) => request<{ id: string; is_active: false }>(`/business/offers/${encodeURIComponent(id)}/end`, { method: 'PATCH' });
export function fetchFlashOffers(params: { lat?: number; lng?: number; radius_m?: number; place_id?: string; limit?: number }, signal?: AbortSignal) {
  const query = new URLSearchParams(Object.entries(params).filter(([, value]) => value !== undefined).map(([key, value]) => [key, key === 'lat' || key === 'lng' ? roughly(Number(value)) : String(value)]));
  return request<{ offers: FlashOffer[]; has_more: boolean; server_time: string }>(`/business/offers/nearby?${query}`, { signal });
}
export const fetchBusinessReviewQueue = (verified = false) => request<{ businesses: BusinessProfile[] }>(`/admin/businesses?verified=${verified}`);
export const verifyBusiness = (id: string, body: { action: 'approve' | 'revoke'; place_id?: string; reason: string }) => request<{ business: BusinessProfile }>(`/admin/businesses/${encodeURIComponent(id)}/verify`, { method: 'POST', body });

// ── Admin: reports and account standing ──────────────────────────────────────
export type ReportPreview = {
  title: string | null; text: string | null; removed: boolean; created_at: string | null; post_id: string | null;
  author: { id: string; alias: string; status: string | null; is_banned: boolean };
};
export type AdminReport = {
  id: string; target_type: 'post' | 'comment' | 'user'; target_id: string; reporter_id: string; reporter_alias: string | null;
  description: string; status: string; created_at: string; target: ReportPreview | null; open_reports_on_target: number;
};
export type ReportDecision = 'dismiss' | 'warn' | 'delete_content' | 'ban_user';
export type AccountAction = 'active' | 'warning' | 'ghost_mode' | 'banned';
export type ModerationCandidate = {
  user_id: string; alias: string; status: string | null; reports: number; unique_reporters: number; views: number;
  ratio: number | null; suggested_tier: number; requires_review: boolean;
};
export type RestrictedAccount = { user_id: string; alias: string; status: string; set_by: string; since: string | null; ends_at: string | null };
export type ReportedItem = {
  target_type: 'post' | 'comment' | 'user'; target_id: string; open_reports: number; latest_report_at: string; report_id: string | null;
  reasons: Array<{ text: string; by: string | null; at: string }>; target: ReportPreview | null;
};
export const fetchAdminReports = (status = 'open', offset = 0) =>
  request<{ reports: AdminReport[]; next_offset: number | null }>(`/admin/reports?status=${encodeURIComponent(status)}&offset=${offset}&limit=30`);
/** Open reports, one entry per reported item. */
export const fetchReportedItems = (offset = 0) =>
  request<{ items: ReportedItem[]; next_offset: number | null }>(`/admin/reports/items?offset=${offset}&limit=30`);
/** One decision for the item: every open report on it is closed with it. */
export const decideReport = (id: string, action: ReportDecision, reason: string) =>
  request<{ report_id: string; status: string; action: string; closed: number }>(`/admin/reports/${encodeURIComponent(id)}/action`, { method: 'POST', body: { action, reason, close_all: true } });
export const fetchModerationEvidence = (offset = 0) =>
  request<{ candidates: ModerationCandidate[]; candidates_total: number; next_offset: number | null; restricted: RestrictedAccount[] }>(`/admin/moderation?limit=25&offset=${offset}`);
export const setAccountStanding = (userId: string, action: AccountAction, reason: string) =>
  request<{ status: string; changed: boolean }>(`/admin/users/${encodeURIComponent(userId)}/moderation`, { method: 'POST', body: { action, reason } });
