from pydantic_settings import BaseSettings
from typing import List


class Settings(BaseSettings):
    # Which sporting code this deployment serves. Each sport runs as its own
    # operational silo (own docker services + database) built from this one
    # codebase — see docs/afl-betterstats-plan.md. The cricket entrypoint
    # (app.main) never reads this; sport-specific entrypoints (app.afl_main)
    # assert it so a mis-wired env can't run the wrong sport against a DB.
    sport: str = "cricket"  # cricket | afl
    database_url: str = "postgresql+asyncpg://cricket:cricket@db/betterstats"
    sync_database_url: str = "postgresql://cricket:cricket@db/betterstats"

    # ─── DB connection pool (the app's whole DB-concurrency ceiling) ───────────
    # SQLAlchemy's own defaults are pool_size=5 + max_overflow=10 = 15 total
    # connections for the ENTIRE process. That's far too low here: every API
    # request drops a usage breadcrumb on its own session, a public page view
    # spawns 2-3 more short-lived own-session tasks (geo enrich + CRM signal
    # check), the Usage page polls a heavy multi-query /usage/live, and the
    # scheduler jobs each open sessions too. Under real traffic the pool
    # saturates and even the tiny get_current_user lookup times out waiting for
    # a connection (the QueuePool "size 5 overflow 10 reached" 500s). betterstats
    # runs as a single uvicorn process against a dedicated Postgres (default
    # max_connections=100), so this pool is the only consumer — 20+30=50 leaves
    # comfortable headroom. All env-overridable (DB_POOL_SIZE, etc.).
    db_pool_size: int = 20
    db_max_overflow: int = 30
    # Fail a wedged checkout fast rather than hanging 30s and stacking requests.
    db_pool_timeout: int = 10
    # Recycle a connection after 30 min so a silently-dropped TCP conn (proxy /
    # DB restart) is replaced instead of erroring on next use.
    db_pool_recycle: int = 1800
    secret_key: str = "changeme-secret-key-32-chars-min"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24 * 30  # 30 days
    cookie_secure: bool = True  # set False in local dev
    playhq_base_url: str = "https://grassrootsapiproxy.cricket.com.au"
    playhq_api_key: str = ""
    anthropic_api_key: str = ""
    # Daily product update (services/product_blast.py). The changelog is read from
    # the deployed frontend, because the backend image holds no frontend source:
    # empty means {public_base_url}/changelog.json. The model is the one that
    # reads the release notes and writes the club-facing summary.
    product_blast_changelog_url: str = ""
    product_blast_model: str = "claude-sonnet-4-6"

    # ─── Support chat (Chatwoot) — services/support_chat.py ────────────────────
    # The admin app's help window is Chatwoot's website widget. Everything here is
    # off until set: an unset value hides the window and turns the bot off, and a
    # conversation with no bot goes straight to a person. Nothing is stored in
    # our database, Chatwoot keeps the conversations.
    #   chatwoot_base_url        public address of Chatwoot, e.g. https://help.betterat.cricket
    #   chatwoot_internal_url    address the backend uses to call its API (the
    #                            compose service, http://chatwoot-rails:3000). Empty = base_url.
    #   chatwoot_website_token   the website inbox's token (the widget script needs it)
    #   chatwoot_hmac_token      the inbox's "identity validation" secret. The widget
    #                            only trusts who a person is when we sign it.
    #   chatwoot_account_id      the Chatwoot account number (1 on a fresh install)
    #   chatwoot_bot_token       the agent bot's access token (replies and hand-offs)
    #   chatwoot_webhook_secret  random string in the bot's webhook URL path
    #   chatwoot_mentions        optional "Jack:3,Elton:4" (name:agent id). A hand-off
    #                            note @mentions each, which pings them in Chatwoot.
    chatwoot_base_url: str = ""
    chatwoot_internal_url: str = ""
    chatwoot_website_token: str = ""
    chatwoot_hmac_token: str = ""
    chatwoot_account_id: str = ""
    chatwoot_bot_token: str = ""
    chatwoot_webhook_secret: str = ""
    chatwoot_mentions: str = ""
    support_chat_model: str = "claude-sonnet-4-6"
    cors_origins: str = "http://localhost:3000"

    # ─── KlubPro → BetterStats migration tooling (super-admin onboarding only) ──
    # Connection to the *separate* KlubPro Postgres holding the staged migration
    # data (the `klubpro_migration` schema). Empty in normal operation — the
    # migration admin page returns a clear "not configured" error until an
    # operator sets it. On the box both DBs live in the same Docker project, so
    # this resolves over the internal network, e.g.:
    #   postgresql+asyncpg://klubpro_admin:<pw>@klubpro-postgres:5432/klubpro
    # NEVER hardcode the password — supply it via the .env / Docker secret.
    klubpro_database_url: str = ""

    # ─── BetterComms — outbound email (part of the BetterAdmin module) ─────────
    # Provider-pluggable so the platform runs zero-cost on a provider's free tier
    # and can switch later with no code change. "console" only logs (the dev
    # default — never sends). Going live = pick a provider, set the API key, and
    # verify the sending domain's SPF/DKIM/DMARC so mail isn't flagged as spam.
    #   brevo  — free 300 emails/day (~9k/mo), best free burst volume
    #   resend — free 3k/mo (100/day), cleanest API
    #   smtp   — any SMTP host: Amazon SES (high volume, ~$0.10/1k, no daily cap),
    #            a self-hosted MTA (Postal/Listmonk), or a club's own Workspace.
    email_provider: str = "console"  # console | brevo | resend | smtp
    email_api_key: str = ""
    # email_provider defaults to console, so nothing sends until a provider is set.
    # A dedicated system-notifications identity, deliberately separate from the
    # human-monitored support inbox (email_reply_to below) — system mail (e.g.
    # the self-serve trial OTP) sends FROM here, but replies still land in the
    # real inbox. On betteratcricket-comms.work (== ses_marketing_domain below),
    # already a verified SES domain — chosen specifically to avoid new SES/DNS
    # setup, unlike bettersports.com.au which isn't verified in SES.
    email_from_address: str = "notifications@betteratcricket-comms.work"
    email_from_name: str = "BetterCricket"
    email_reply_to: str = "support@bettersports.com.au"  # global default; per-club reply-to overrides
    # Public origin used to build the (mandatory) one-click unsubscribe link.
    # nginx strips the /api prefix, so the public route resolves at
    # {public_base_url}/api/public/comms/unsubscribe/{token}.
    public_base_url: str = "https://betterat.cricket"
    # Comma-separated club slugs kept off the public "Trusted by clubs at" strip
    # even when they hold an active BetterStats subscription (env:
    # TRUSTED_CLUBS_EXCLUDE). The strip lists every paying club by default.
    trusted_clubs_exclude: str = ""

    # ---- Instructional video storage ---------------------------------------
    # Video files live on the host's media volume, NOT in Postgres and NOT in
    # the `uploads` Docker volume. Two reasons, and the second is a deliberate
    # policy choice:
    #
    #   1. Size. Every other binary in this app is capped at 4-20MB; a video is
    #      capped at 512MB. A bytea column that big is re-dumped in full by
    #      every pg_dump even though the file never changes after upload.
    #   2. These are EXCLUDED FROM THE REGULAR BACKUP BY DESIGN. The originals
    #      live wherever they were recorded, so re-encrypting gigabytes into
    #      every dated bundle buys nothing. ops/backup/backup.sh says the same
    #      thing at the point where it would otherwise be tempting to add them.
    #
    # An explicit host path rather than a Docker named volume, because a named
    # volume can be orphaned by a compose project rename — the exact failure
    # that caused the June 2026 outage. Override in dev, where /mnt/media does
    # not exist.
    video_storage_dir: str = "/mnt/media/bettercricket/internal/videos"

    # Rendered teaser images (the club snapshot card used in emails, share
    # previews and ads). Same rules as the video directory above: an explicit
    # host path, outside the regular backup, because every file can be
    # re-rendered from its snapshot. Override in dev and in tests.
    teaser_image_dir: str = "/mnt/media/bettercricket/internal/teasers"
    # The site the renderer opens to take its pictures. Blank means
    # public_base_url; set it to the frontend container's address to keep the
    # renderer off the public internet.
    teaser_render_base_url: str = ""
    # Chromium for the renderer. Blank lets Playwright find its own; the
    # backend image installs the distro's and points this at it.
    teaser_chromium_path: str = ""

    # nginx internal location used to hand byte-serving off to nginx via
    # X-Accel-Redirect. OFF BY DEFAULT, and that default is deliberate.
    #
    # Handing off to nginx requires the video directory to be mounted into the
    # FRONTEND container as well as the backend, because nginx is the one
    # opening the file. Miss that second mount and every video 404s from nginx
    # while the API cheerfully reports file_present: true — which is exactly
    # what happened on the first deploy, and it is invisible until somebody
    # presses play. Serving from the backend needs one mount, not two, and the
    # backend is the process that wrote the file, so it always has it.
    #
    # Turn it on (video_accel_location=/_internal_videos/) once BOTH containers
    # are confirmed to mount the directory. The nginx location already exists
    # in frontend/nginx.conf.
    video_accel_location: str = ""
    # SMTP (used when email_provider == "smtp"). SES example:
    #   smtp_host = email-smtp.ap-southeast-2.amazonaws.com  smtp_port = 587
    # Port 465 → implicit TLS; anything else → STARTTLS.
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""

    # ─── BetterMerch — Square POS integration (canteen/bar stock + sales) ──────
    # A club connects its own Square account via OAuth. Register ONE Square
    # application (developer.squareup.com), then set the application ID + secret
    # here and add the redirect URL (square_oauth_redirect below) to the app's
    # OAuth settings. Blank app id/secret = the Square page shows "not configured"
    # and nothing connects. square_api_version is optional — left blank, Square
    # uses the application's pinned default version.
    square_app_id: str = ""
    square_app_secret: str = ""
    square_environment: str = "production"  # 'sandbox' | 'production'
    square_api_version: str = ""

    # ─── Backup system — "Run backup now" via the backup-agent sidecar ─────────
    # The backend itself has no Docker socket / host filesystem access (by
    # design — see CLAUDE.md's container-safety rules), so a Super Admin's
    # "Run backup now" button proxies to a small dedicated
    # betterstats-backup-agent container instead, which DOES have that
    # access (see ops/backup/agent/). Blank url = the button is disabled with
    # "not configured yet" rather than failing at click time. Restore is
    # deliberately NOT exposed this way — it needs the age PRIVATE key, which
    # docs/backup-system.md says to keep offline; restore stays SSH-only.
    backup_agent_url: str = ""       # e.g. http://betterstats-backup-agent:8080
    backup_agent_secret: str = ""    # shared secret, same value as BACKUP_AGENT_SECRET on the agent

    # ─── BetterFees — Xero bank transaction import (reconciliation only) ───────
    # A club connects its own Xero organisation via OAuth. Register ONE Xero
    # app (developer.xero.com/app/manage) as a "Web app" (NOT a Custom
    # Connection — those are pinned to a single Xero org, and this needs to
    # work for every club), then set the client id + secret here and add the
    # redirect URL (xero_oauth_redirect below) to the app's OAuth 2.0 redirect
    # URIs. Blank id/secret = the Xero page shows "not configured" and nothing
    # connects. Read-only scope only (accounting.transactions.read) — nothing
    # here ever writes to Xero.
    xero_client_id: str = ""
    xero_client_secret: str = ""

    # ─── BetterFantasyCricket running scores ───────────────────────────────────
    # The scheduled live pass (services/fantasy_live.py) re-reads the games of a round being
    # played every few minutes. This is the platform-wide stop: set FANTASY_LIVE_SYNC_ENABLED=false
    # in the server .env to halt it everywhere (a season can also switch itself off in its rules).
    fantasy_live_sync_enabled: bool = True

    # ─── Marketing club directory crawl (BetterCricket outreach, super-admin) ──
    # Walks the CA/grassroots org graph to build the national club list for our
    # own outreach. Politeness is deliberate: low concurrency + a jittered delay
    # between requests + a nightly cap, run off-peak, so we stay a quiet API
    # citizen. Disabled by default — the scheduler only runs the nightly batch
    # when marketing_crawl_enabled is true (flip it in the server .env once the
    # tables exist and you want collection to begin).
    marketing_crawl_enabled: bool = False
    marketing_crawl_nightly_limit: int = 300  # max clubs association-enriched per nightly batch
    # Per-request gap (jittered, applied before every PlayHQ call). 15-40s reads as
    # organic browsing rather than a scraper; see docs/marketing-club-directory.md.
    marketing_crawl_min_delay: float = 15.0   # min seconds between requests
    marketing_crawl_max_delay: float = 40.0   # max seconds between requests (jitter)
    # Continuous mode: a long-lived background runner that walks the whole backfill
    # within a daily active window, with occasional longer breaks, instead of one
    # capped nightly batch. Opt-in; when on, the nightly cron is skipped.
    marketing_crawl_continuous: bool = False
    marketing_crawl_tz: str = "Australia/Perth"      # window timezone
    marketing_crawl_window_start: str = "04:30"      # active window start (HH:MM)
    marketing_crawl_window_end: str = "23:30"        # active window end (HH:MM, same day)
    marketing_crawl_break_after_min: int = 30        # take a long break after this many clubs…
    marketing_crawl_break_after_max: int = 60        # …to this many (random)
    marketing_crawl_break_min: float = 120.0         # long break length, min seconds (2 min)
    marketing_crawl_break_max: float = 180.0         # long break length, max seconds (3 min)
    marketing_crawl_refresh_daemon: bool = True      # after backfill, re-discover daily for new clubs
    # How long a club's stored associations stay current before the enrichment
    # pass re-reads them (migration 298). A club changes association between
    # seasons at most, so this is deliberately slow: a shorter window would spend
    # the crawl's whole daily budget re-asking questions whose answer has not
    # changed, and starve the clubs that have never been enriched at all. 0
    # switches refreshing off entirely and restores the pre-298 behaviour, where
    # a club's associations were fetched once and then never again.
    marketing_association_refresh_days: int = 90
    # PlayHQ public discovery endpoints (no API key — read the same as playhq.com).
    # Search enumerates every cricket club + its committee; the main graph maps a
    # club to the association(s) it plays in (needs the tenant header below).
    playhq_search_url: str = "https://search.playhq.com/graphql"
    playhq_graph_url: str = "https://api.playhq.com/graphql"
    playhq_tenant: str = "cricket-australia"
    # Org that owns the outreach campaigns in BetterComms (export target). Set to
    # the platform marketing org's slug; blank = the export endpoint requires an
    # explicit organisation_id. Lets BetterCricket reuse the per-club comms
    # pipeline (and a separate SES-verified sending domain) for its own sends.
    marketing_outreach_org_slug: str = ""

    # BetterComms — SES inbound event webhook (SNS → /public/ses/events). Verify
    # the SNS message signature by default; the suppression list is forgeable
    # otherwise. An optional shared token on the path adds defence in depth.
    ses_sns_verify_signatures: bool = True
    ses_event_token: str = ""

    # BetterComms — Amazon SES sending provider (SESv2 API, SigV4-signed). Set
    # email_provider=ses to use it. Per-club From sits on the verified per-silo
    # domains with a per-club local-part (no per-club AWS setup); the
    # configuration set routes events to the webhook and isolates reputation.
    ses_region: str = "ap-southeast-2"            # Sydney — closest AU region
    ses_access_key_id: str = ""
    ses_secret_access_key: str = ""
    ses_configuration_set: str = ""               # campaign stream (carries the event destination)
    ses_configuration_set_transactional: str = ""  # transactional stream, kept apart
    ses_club_domain: str = "betteradmin-comms.work"
    ses_marketing_domain: str = "betteratcricket-comms.work"
    # Config-set-by-context (Jun 2026): a normal club's member email sends on the
    # transactional stream; BetterCricket's own cold outreach sends on the campaign
    # stream. Both config sets carry an SNS event destination so bounces/complaints
    # feed the suppression list + breaker either way. See _config_set_for in comms.

    # ─── BetterComms — SES per-club tenants (multi-tenancy) ────────────────────
    # Each club is an SES tenant so its sending reputation is isolated and can be
    # paused independently. Tenants are auto-provisioned (services/ses_tenants) via
    # a SEPARATE admin credential (send stays on ses_access_key_id). Provisioning
    # associates the shared sending identity + the club's context config set with
    # the tenant. Sending "as" the tenant is gated behind ses_tenant_sends_enabled
    # so it can be verified before it touches live sends.
    ses_account_id: str = ""                       # AWS account id, for building resource ARNs
    ses_provision_access_key_id: str = ""          # provisioning-only IAM key (ses:CreateTenant …)
    ses_provision_secret_access_key: str = ""
    ses_reputation_policy: str = ""                # optional named reputation policy (blank = SES default)
    ses_marketing_tenant_name: str = "bettercricket-marketing"  # fixed tenant for the outreach org
    ses_tenant_sends_enabled: bool = False         # include the tenant on each send (flip after verifying)

    # ─── BetterComms — send-rate + quota guards (keep us inside the AWS grant) ──
    # AWS granted this account 14 messages/second and 50,000/day. We pace every
    # send through a process-global token bucket set a touch under the ceiling, so
    # ALL campaigns (every club + the marketing org + any future transactional
    # send) share one account-wide rate. Single uvicorn worker ⇒ the in-process
    # bucket bounds the whole account; if the box ever runs multiple workers,
    # divide ses_max_send_rate by the worker count (or move the bucket to Redis).
    # AWS's granted maximum send rate (per second). Stored here as the seed
    # default; a super admin manages the live value from the BetterComms limits
    # page (platform_settings), so an AWS increase is a settings change, not a
    # redeploy. Raise this only when AWS raises your account's rate.
    ses_aws_max_send_rate: int = 14
    # Our pacing rate — always kept strictly BELOW the AWS ceiling. Seed default;
    # the live value is the super-admin-managed platform setting.
    ses_max_send_rate: int = 13                    # per second, under AWS's 14/s
    # Daily send quota. Both values are super-admin managed from the BetterComms
    # limits page (platform_settings); these are the seed defaults.
    #   ses_daily_quota      — AWS's granted daily ceiling (50,000 today).
    #   ses_daily_send_limit — the practical daily max we hold ourselves to
    #                          (e.g. 40,000), always ≤ the AWS ceiling. Overflow
    #                          past this defers to the next day.
    ses_daily_quota: int = 50000
    ses_daily_send_limit: int = 45000
    ses_daily_quota_headroom: int = 5000           # deprecated (superseded by ses_daily_send_limit)

    # ─── BetterComms — per-club sending tiers (AWS-sandbox-style onboarding) ────
    # A new club starts in 'sandbox' with a low daily cap; once it has sent
    # cleanly it requests a lift to 'production' (a super admin approves). A club
    # whose bounce/complaint rate crosses the AWS danger line is auto-moved to
    # 'suspended' (cap 0) until a super admin reinstates it. These are the global
    # defaults; a club can carry its own per-tier override in
    # organisations.comms_sandbox_cap / comms_production_cap (set by a super admin
    # when onboarding the club on BetterAdmin), which wins over these.
    comms_sandbox_daily_cap: int = 50
    comms_production_daily_cap: int = 2000
    # A per-club monthly ceiling on top of the daily cap — a second guard rail so a
    # club can't churn through a huge volume across a month even while staying under
    # the daily cap each day. Single default for every club; a club can carry its
    # own override in organisations.comms_monthly_cap. 0/None on both = no monthly
    # limit. Counted over a rolling 30-day window.
    comms_monthly_send_default: int = 10000
    # Bounce/complaint circuit breaker. AWS reviews accounts over ~5% bounce or
    # ~0.1% complaint; we trip below that to stay safe, but only once a club has
    # sent enough to judge (min_sample) over the trailing window (days).
    comms_bounce_rate_threshold: float = 0.05
    comms_complaint_rate_threshold: float = 0.001
    comms_metrics_window_days: int = 30
    comms_metrics_min_sample: int = 50

    # ─── Meta Ads dashboard (super-admin HQ — BetterCricket's own ad spend) ────
    # System-user token (ads_read + read_insights) for the Meta Marketing API,
    # read-only against one campaign in the platform's own ad account. Blank
    # token = the HQ page shows a friendly "configure token" state, not a crash.
    # See docs handed to Jack for how to generate the token (Business Settings >
    # Users > System users > Assign assets > Generate new token).
    meta_access_token: str = ""
    meta_ad_account_id: str = "1030195476512456"
    meta_campaign_id: str = "120251284365570121"  # BC_AU_Trial_CBO_Sep2026, renamed in Meta to "November 2026 Trial Campaign" on 10 Nov 2026 (prev BC_AU_Trials_CBO_Aug2026: 120250149119070121; BC_AU_SelfServe_Aug2026: 120249890918010121; early-bird: 120249237210710121). Only the default: a campaign picked in the HQ dropdown is stored in platform_settings and wins.
    meta_api_version: str = "v21.0"

    # Read-only token for the Meta Ads HQ phone widget's feed (routers/hq_widget.py), sent
    # as the X-Widget-Token header by the hourly task that refreshes the widget. Blank, or
    # under 32 characters, and the feed answers 404 to everyone. Reads that one feed only.
    hq_widget_token: str = ""

    @property
    def meta_ads_configured(self) -> bool:
        return bool(self.meta_access_token and self.meta_ad_account_id)

    # ─── Meta Conversions API (CAPI) — server-side event redundancy ────────────
    # Sends key events (Lead first) to Meta server-side alongside the browser
    # pixel, sharing an event_id so Meta dedupes the pair into one event. Catches
    # leads the browser pixel misses (ad blockers, iOS ITP, page-load failures).
    # Blank token = CAPI calls are skipped (logged, never blocks the form — the
    # browser pixel keeps working either way). This token is DIFFERENT from
    # meta_access_token above (that one is ads_read for the HQ dashboard; this one
    # needs write access to the dataset's events). Generate via Events Manager >
    # BetterCricket Web dataset > Settings > Conversions API > Generate access
    # token (or the existing Conversions API System User). NEVER commit it.
    meta_dataset_id: str = "1317878090534903"
    meta_capi_access_token: str = ""
    meta_graph_version: str = "v21.0"
    meta_test_event_code: str = ""  # Events Manager > Test Events; leave blank in prod

    @property
    def meta_capi_configured(self) -> bool:
        return bool(self.meta_dataset_id and self.meta_capi_access_token)

    @property
    def square_api_base(self) -> str:
        return (
            "https://connect.squareupsandbox.com"
            if self.square_environment == "sandbox"
            else "https://connect.squareup.com"
        )

    @property
    def square_oauth_redirect(self) -> str:
        # nginx strips the /api prefix, so this resolves at the public callback.
        return f"{self.public_base_url}/api/public/square/callback"

    @property
    def square_configured(self) -> bool:
        return bool(self.square_app_id and self.square_app_secret)

    # ─── Billing — Stripe Checkout (recurring subscriptions) ───────────────────
    # Platform-owned Stripe account (not per-club OAuth, unlike Square) — one
    # BetterCricket Stripe account bills every club. A club's selected modules
    # become subscription line items priced from services/billing_pricing.py
    # (mirrors the public pricing model in frontend/src/data/pricing.js), so no
    # per-module Stripe Price objects need to be pre-created in the dashboard.
    # Blank secret/publishable key = "not configured"; the real block regardless
    # is platform_settings.billing_checkout_enabled (off by default — see
    # CLAUDE.md "Billing checkout — feature-flagged while it's built"), so this
    # can be safely populated well before the flag is switched on.
    stripe_publishable_key: str = ""
    stripe_secret_key: str = ""
    # Signing secret for the /public/stripe/webhook endpoint (Stripe dashboard →
    # Webhooks → this endpoint's "Signing secret"). Blank = the webhook route
    # rejects every event (fails closed — never trust an unverified event).
    stripe_webhook_secret: str = ""
    stripe_currency: str = "aud"
    # ─── Stripe Connect — club-to-member fee payments (migration 178) ─────────
    # A SEPARATE integration from the platform-billing keys above: same Stripe
    # account/keys (Connect calls just pass stripe_account=<connected acct id>
    # per call, see services/stripe_connect_client.py), but Connect webhook
    # events are signed with their OWN endpoint secret in the Stripe dashboard
    # (Connect → Webhooks), not stripe_webhook_secret. Blank = the Connect
    # webhook route rejects every event (fails closed).
    stripe_connect_webhook_secret: str = ""
    # The platform's Connect "client id" (ca_...), from Stripe Dashboard > Settings > Connect > Settings. It
    # lets a club log in to its OWN Stripe account and link it (OAuth); nothing is created under the platform
    # account. The redirect (stripe_connect_oauth_redirect below) must be listed under the same page's
    # Redirects. Blank = Connect Stripe on the Card payments screen says it is unavailable.
    stripe_connect_client_id: str = ""

    @property
    def stripe_oauth_configured(self) -> bool:
        return bool(self.stripe_secret_key and self.stripe_connect_client_id)

    @property
    def stripe_connect_oauth_redirect(self) -> str:
        # nginx strips the /api prefix, so this resolves at the public callback.
        return f"{self.public_base_url}/api/public/stripe-connect/oauth/callback"

    @property
    def stripe_configured(self) -> bool:
        return bool(self.stripe_secret_key and self.stripe_publishable_key)

    @property
    def stripe_checkout_success_url(self) -> str:
        # {CHECKOUT_SESSION_ID} is a literal Stripe template placeholder, not an
        # f-string substitution — the doubled braces below render it verbatim.
        return f"{self.public_base_url}/admin/account?checkout=success&session_id={{CHECKOUT_SESSION_ID}}"

    @property
    def stripe_checkout_cancel_url(self) -> str:
        return f"{self.public_base_url}/admin/account?checkout=cancelled"

    @property
    def stripe_connect_return_url(self) -> str:
        return f"{self.public_base_url}/admin/member-portal?connect=return"

    @property
    def stripe_connect_refresh_url(self) -> str:
        return f"{self.public_base_url}/admin/member-portal?connect=refresh"

    @property
    def xero_oauth_redirect(self) -> str:
        # nginx strips the /api prefix, so this resolves at the public callback.
        return f"{self.public_base_url}/api/public/xero/callback"

    @property
    def xero_configured(self) -> bool:
        return bool(self.xero_client_id and self.xero_client_secret)

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",")]

    class Config:
        env_file = ".env"


settings = Settings()
