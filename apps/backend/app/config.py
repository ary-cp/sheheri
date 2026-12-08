from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Sheheri API"
    active_db_target: str = "local"
    database_url: str | None = None
    local_database_url: str = "sqlite:///./sheheri.db"
    supabase_db_url: str | None = None
    neon_db_url: str | None = None
    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    # Demo posts and a demo admin account on an empty database. "auto" (the
    # default) seeds only the local SQLite database; true/false force it. A
    # production database must never get the demo admin: leave it on auto or
    # set false there.
    auto_seed_demo: str = "auto"
    db_pool_size: int = 2
    db_max_overflow: int = 1

    # ── session & auth ─────────────────────────────────────────────────
    # Used to sign the SessionMiddleware cookie (OAuth state) AND to sign JWTs.
    # No default — an unset/weak secret must fail fast at startup (see
    # get_settings). Forging JWTs is trivial if the signing key is guessable.
    session_secret: str = ""
    encryption_key: str | None = None
    # Lifetime of the sheheri_session cookie, in days. It is renewed (sliding)
    # when an active person opens the app, so it only runs out for someone who
    # stays away this long. For an anonymous account the cookie is the only
    # key: when it runs out, the alias, posts and Aura cannot be recovered.
    jwt_ttl_days: int = 90
    # Send cookies only over HTTPS. "auto" (the default): yes when
    # FRONTEND_BASE_URL is an https:// address, no for local http development.
    cookie_secure: str = "auto"
    # New anonymous accounts per IP address (POST /api/users/bootstrap). Many
    # people can share one address (a campus or office network), so this only
    # stops mass creation by a script; see the stress-test report.
    bootstrap_rate_limit: str = "60/minute;1000/hour"
    # Where the rate-limit counters live. memory:// (the default) keeps them in
    # each API process: with uvicorn --workers 4, or several servers, every
    # limit is that many times higher for anyone who opens new connections
    # (measured: 2 workers let 120 sign-ups a minute through one address
    # instead of 60). redis://host:6379/0 (Redis or Valkey, needs
    # `pip install redis`) shares them; if it becomes unreachable the limits
    # fall back to each process's memory instead of failing requests.
    rate_limit_storage_uri: str = "memory://"
    # Extra https hosts that may serve post, comment and profile images, comma
    # separated. Uploads to this server (/uploads/...) and to the configured
    # Cloudinary account are always allowed; any other address is refused, so
    # that a post cannot make every reader's browser call a stranger's server.
    media_url_hosts: str = ""
    # How many proxies in front of the API append to X-Forwarded-For (a load
    # balancer, a CDN). 0: the API is reached directly and the connection's
    # address is the person's. With 1, the address the proxy saw is used: the
    # last entry of X-Forwarded-For. Rate limits per address need this right:
    # behind a proxy with 0, everyone shares the proxy's address (one sign-up
    # limit for the whole country); uvicorn's --forwarded-allow-ips '*' instead
    # takes the first entry, which the client writes itself.
    trusted_proxy_hops: int = 0
    # PostgreSQL limits per connection. A statement still running after
    # DB_STATEMENT_TIMEOUT_MS is cancelled (the request answers 503) instead of
    # holding a connection for good; a transaction left idle for
    # DB_IDLE_TRANSACTION_TIMEOUT_MS is closed so its row locks are released.
    # 0 turns either off. Migrations and backfills lift the statement limit.
    db_statement_timeout_ms: int = 15000
    db_idle_transaction_timeout_ms: int = 60000
    # true when DATABASE_URL is a PgBouncer pool in transaction mode (Aiven's
    # "connection pools"): every transaction may get another server connection,
    # so statements are not prepared on the server (they went missing: "prepared
    # statement does not exist", about 2% of requests failed in the test).
    db_transaction_pooler: bool = False
    # The interactive API documentation (/docs, /openapi.json). "auto": only
    # for local http development, off when FRONTEND_BASE_URL is https.
    api_docs: str = "auto"
    # New conversations an account can start in a day with people who never
    # wrote to it (spam). Accounts younger than a day get a fifth of it.
    dm_new_conversations_per_day: int = 20
    # When an account is deleted, its sign-in details (alias, Google/GitHub/
    # Twitter ids, business details, SMS link) and its posts and comments that
    # moderators removed or people reported are sealed (encrypted with
    # ENCRYPTION_KEY; no route reads them) and erased after this many days.
    # India's IT Rules 2021 ask an intermediary to keep a user's registration
    # details 180 days after the account ends, and removed content 180 days for
    # investigations. 0 erases everything at once. Confirm with your lawyer.
    deleted_account_hold_days: int = 180

    # ── privacy notice, consent and legal pages (DPDP Act 2023, IT Rules 2021) ──
    # The notice people accept before an account exists. Change it when the
    # privacy notice changes: everybody is asked again, once.
    privacy_notice_version: str = "2026-10"
    # Accounts only for people of at least this age (a child's data needs a
    # parent's verifiable consent under the DPDP Act; this app asks adults only).
    minimum_age: int = 18
    # Reminders the IT Rules ask for: the rules, privacy policy and user
    # agreement at least once a year; the consequences of breaking the rules at
    # least once every three months (2026 amendment). 0 turns one off.
    privacy_reminder_days: int = 365
    rules_reminder_days: int = 90
    # Who runs the service and who answers complaints, shown on /privacy,
    # /terms and /grievance. Fill these in before launch: the pages say
    # "to be filled in" until then, and an https deployment logs a warning.
    legal_entity_name: str | None = None
    legal_address: str | None = None
    grievance_officer_name: str | None = None
    grievance_email: str | None = None
    grievance_phone: str | None = None
    # The person who answers questions about personal data (DPDP Rules, rule 9);
    # the grievance officer when not set.
    privacy_contact_email: str | None = None
    # Grievances: acknowledged at once (the ticket number), answered within
    # these limits. Sources disagree on the 2026 figures: confirm with a lawyer.
    grievance_resolve_days: int = 7
    grievance_removal_hours: int = 72
    grievance_urgent_hours: int = 2
    # ── retention: how long things are kept, then erased by the moderation sweep ──
    # (0 keeps for good.) The moderation engine counts feed views of the last
    # MODERATION_WINDOW_DAYS, so feed history must be kept at least that long.
    feed_history_days: int = 365
    # A 24-hour post disappears at once; its text, photo and place are erased
    # this many days later (unless it was reported in the last 180 days).
    expired_post_keep_days: int = 30
    notification_retention_days: int = 365
    grievance_retention_days: int = 365
    sos_event_retention_days: int = 90
    # Emergency transport is opt-in and disabled until a real SMS adapter and
    # VAPID push credentials are configured. Never accept a user id as identity.
    sos_sms_enabled: bool = False
    sos_gateway_secret: str | None = None
    sos_vapid_private_key: str | None = None
    sos_vapid_subject: str | None = None

    # ── automatic moderation: Warning → Ghost Mode → Ban ───────────────
    # The ladder runs on the share of the people who saw an author's recent
    # posts that reported them (see services/moderation.py).
    # MODERATION_AUTO_ENFORCE=false returns to review-only suggestions.
    # MODERATION_AUTO_MAX_STEP is where automation stops. The default leaves
    # every ban to an admin: reports come from anonymous accounts, and a few
    # of them are enough against an author with a small audience. A shadowban
    # ends by itself, a ban does not. Set it to "banned" to automate bans too.
    moderation_auto_enforce: bool = True
    moderation_auto_max_step: str = "ghost_mode"
    # Only posts written in this many days (and since the last step) count.
    moderation_window_days: int = 7
    # Minimum sample, in people: who saw the posts, and who reported them.
    moderation_min_views: int = 50
    moderation_min_reporters: int = 5
    moderation_warn_ratio: float = 0.05
    moderation_ghost_ratio: float = 0.10
    moderation_ban_ratio: float = 0.20
    # Minimum time an account stays on one step before the next automatic step.
    moderation_cooldown_hours: int = 24
    # An automatic shadowban is timed: after this the account is back on "warning".
    moderation_ghost_days: int = 7
    # A report or view only counts if its account was this old when it was made.
    moderation_min_account_age_hours: int = 24
    # In-process sweep for the time-based steps. 0 = off (run the worker instead).
    moderation_sweep_minutes: int = 15

    frontend_base_url: str = "http://localhost:3000"
    google_oauth_enabled: bool = False
    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str = "http://127.0.0.1:8000/api/auth/google/callback"

    github_oauth_enabled: bool = False
    github_client_id: str | None = None
    github_client_secret: str | None = None
    github_redirect_uri: str = "http://127.0.0.1:8000/api/auth/github/callback"

    # ── Cloudinary Storage ─────────────────────────────────────────────
    cloudinary_cloud_name: str | None = None
    cloudinary_api_key: str | None = None
    cloudinary_api_secret: str | None = None
    cloudinary_folder: str = "sheheri_uploads"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def resolved_database_url(self) -> str:
        target = self.active_db_target.lower()
        if target == "supabase" and self.supabase_db_url:
            return self.supabase_db_url
        if target == "neon" and self.neon_db_url:
            return self.neon_db_url
        if self.database_url:
            return self.database_url
        return self.local_database_url

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def https_frontend(self) -> bool:
        return self.frontend_base_url.strip().lower().startswith("https://")

    @property
    def secure_cookies(self) -> bool:
        return _switch(self.cookie_secure, "COOKIE_SECURE", default=self.https_frontend)

    @property
    def docs_enabled(self) -> bool:
        return _switch(self.api_docs, "API_DOCS", default=not self.https_frontend)

    @property
    def seed_demo(self) -> bool:
        return _switch(self.auto_seed_demo, "AUTO_SEED_DEMO", default=self.resolved_database_url.startswith("sqlite"))

    @property
    def extra_media_hosts(self) -> set[str]:
        return {host.strip().lower() for host in self.media_url_hosts.split(",") if host.strip()}

    @property
    def legal_details_missing(self) -> list[str]:
        """The operator details the legal pages need that are not set yet."""
        return [name.upper() for name in ("legal_entity_name", "legal_address", "grievance_officer_name", "grievance_email")
                if not (getattr(self, name) or "").strip()]

    @property
    def google_ready(self) -> bool:
        return bool(self.google_oauth_enabled and self.google_client_id and self.google_client_secret)

    @property
    def github_ready(self) -> bool:
        return bool(self.github_oauth_enabled and self.github_client_id and self.github_client_secret)

    @property
    def oauth_ready(self) -> bool:
        return self.google_ready or self.github_ready


def _switch(value, name: str, *, default: bool) -> bool:
    """true/false/auto settings. Accepts the forms people write in .env files."""
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("", "auto"):
        return default
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    raise RuntimeError(f"{name} must be true, false or auto (got {value!r}).")


# Known unsafe values we refuse to start with. The real SESSION_SECRET should
# be generated with `python -c "import secrets; print(secrets.token_hex(32))"`.
_UNSAFE_SESSION_SECRETS = {"", "dev-session-secret", "change-me", "secret"}


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    if settings.session_secret in _UNSAFE_SESSION_SECRETS:
        raise RuntimeError(
            'SESSION_SECRET is not set or is using an unsafe default.\n'
            '     Generate one with: python -c "import secrets; print(secrets.token_hex(32))"'
        )
    _check_moderation_policy(settings)
    settings.secure_cookies, settings.seed_demo, settings.docs_enabled   # a typo fails at startup, not on first use
    _check_deployment(settings)
    return settings


def _check_deployment(settings: Settings) -> None:
    if not settings.encryption_key and not settings.resolved_database_url.startswith("sqlite"):
        # Without a fixed key every API process invents its own: with two
        # workers half the messages cannot be read, and after a restart none.
        raise RuntimeError(
            "ENCRYPTION_KEY is not set. Direct messages are encrypted with it, and a PostgreSQL "
            "database outlives any single process. Generate one with: python -c "
            '"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        )
    if settings.trusted_proxy_hops < 0:
        raise RuntimeError("TRUSTED_PROXY_HOPS cannot be negative.")
    if settings.db_statement_timeout_ms < 0 or settings.db_idle_transaction_timeout_ms < 0:
        raise RuntimeError("DB_STATEMENT_TIMEOUT_MS and DB_IDLE_TRANSACTION_TIMEOUT_MS cannot be negative (0 turns one off).")
    if not 0 <= settings.deleted_account_hold_days <= 3650:
        raise RuntimeError("DELETED_ACCOUNT_HOLD_DAYS is a number of days from 0 (keep nothing) to 3650.")
    if settings.minimum_age < 18:
        raise RuntimeError("MINIMUM_AGE below 18 needs a parent's verifiable consent (DPDP Act section 9), which this app does not collect.")
    for name in ("privacy_reminder_days", "rules_reminder_days", "grievance_resolve_days", "grievance_removal_hours", "grievance_urgent_hours",
                 "feed_history_days", "expired_post_keep_days", "notification_retention_days", "grievance_retention_days", "sos_event_retention_days"):
        if getattr(settings, name) < 0:
            raise RuntimeError(f"{name.upper()} cannot be negative.")
    if 0 < settings.feed_history_days < settings.moderation_window_days:
        raise RuntimeError("FEED_HISTORY_DAYS must cover MODERATION_WINDOW_DAYS (the moderation engine counts those views), or be 0.")
    if not settings.privacy_notice_version or len(settings.privacy_notice_version) > 20:
        raise RuntimeError("PRIVACY_NOTICE_VERSION is a short label such as 2026-10.")


def _check_moderation_policy(settings: Settings) -> None:
    # A typo here would silently change who gets penalised, so refuse to start.
    if settings.moderation_auto_max_step not in ("warning", "ghost_mode", "banned"):
        raise RuntimeError("MODERATION_AUTO_MAX_STEP must be warning, ghost_mode or banned.")
    ratios = (settings.moderation_warn_ratio, settings.moderation_ghost_ratio, settings.moderation_ban_ratio)
    if not 0 < ratios[0] <= ratios[1] <= ratios[2] <= 1:
        raise RuntimeError("Moderation ratios are fractions between 0 and 1, ordered: warn <= ghost <= ban.")
    if min(settings.moderation_window_days, settings.moderation_min_views, settings.moderation_min_reporters, settings.moderation_ghost_days) < 1:
        raise RuntimeError("Moderation window, minimum views, minimum reporters and ghost days must be at least 1.")
    if min(settings.moderation_cooldown_hours, settings.moderation_min_account_age_hours, settings.moderation_sweep_minutes) < 0:
        raise RuntimeError("Moderation cooldown, account age and sweep interval cannot be negative.")
