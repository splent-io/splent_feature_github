"""GitHub, as identities' OAuth flow sees it.

identities runs the sign-in, the callback, the connect and the opening of
a new account for every provider. What only GitHub knows is here: its
endpoints, its scope (GITHUB_SCOPE), and how to read who signed in from
its API, the verified address included.
"""

from flask import current_app
from flask_babel import gettext as _

from splent_io.splent_feature_identities.oauth import (
    OAuthProvider,
    ProviderAccount,
    ProviderError,
    fetch_json,
    register_oauth_provider,
)

PROVIDER = "github"
# The name people know the provider by, in the messages they read.
PROVIDER_NAME = "GitHub"
API = "https://api.github.com/"
#: What the sign-in asks GitHub for when GITHUB_SCOPE says nothing. user:email
#: is what lets /user/emails say which addresses GitHub verified.
DEFAULT_SCOPE = "user:email"


def verified_email(emails) -> str | None:
    """The address to open an account with, from GitHub's /user/emails.

    The primary address when GitHub verified it, else any verified one,
    else None. GitHub's /user carries the public address, which may be
    none at all, so the list is what says which addresses are verified.
    """
    if not isinstance(emails, list):
        return None
    entries = [e for e in emails if isinstance(e, dict) and e.get("verified")]
    primary = next((e.get("email") for e in entries if e.get("primary")), None)
    found = primary or next((e.get("email") for e in entries), None)
    return found.strip() if isinstance(found, str) and found.strip() else None


def fetch_github_account(client, token) -> ProviderAccount:
    """Who signed in, from GitHub's /user and /user/emails."""
    provider = github_provider()
    data = fetch_json(client, provider, "user", token) or {}
    github_id = data.get("id")
    if not isinstance(github_id, int) or isinstance(github_id, bool):
        current_app.logger.warning("GitHub /user without a numeric 'id'")
        raise ProviderError(
            _(
                "%(provider)s did not say who you are. Please try again.",
                provider=PROVIDER_NAME,
            )
        )
    login = (data.get("login") or "").strip() or None
    # Without its verified address the account is opened all the same, with
    # one the person types, which counts as not verified.
    try:
        email = verified_email(fetch_json(client, provider, "user/emails", token))
    except ProviderError:
        email = None
    name = " ".join((data.get("name") or "").split()) or login
    details = {"name": name} if name else {}
    return ProviderAccount(
        provider_id=str(github_id), username=login, email=email, details=details
    )


def github_url(identity) -> str | None:
    """Where the linked account can be seen on GitHub."""
    login = identity.provider_username
    return f"https://github.com/{login}" if login else None


def github_provider(config=None) -> OAuthProvider:
    """GitHub as a provider of identities' flow, with GITHUB_SCOPE."""
    config = config if config is not None else current_app.config
    return OAuthProvider(
        name=PROVIDER,
        label=PROVIDER_NAME,
        authorize_url="https://github.com/login/oauth/authorize",
        access_token_url="https://github.com/login/oauth/access_token",
        callback_endpoint="github.authorize",
        client_id_setting="GITHUB_CLIENT_ID",
        client_secret_setting="GITHUB_CLIENT_SECRET",
        fetch_account=fetch_github_account,
        scope=(config.get("GITHUB_SCOPE") or DEFAULT_SCOPE).strip(),
        api_base_url=API,
        account_url=github_url,
    )


def register_github(app) -> None:
    """Register GitHub on identities' registry, once per app."""
    register_oauth_provider(app, github_provider(app.config))
