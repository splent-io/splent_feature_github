import secrets

from flask import current_app
from splent_framework.services.BaseService import BaseService
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from splent_io.splent_feature_auth.models import User
from splent_io.splent_feature_auth.repositories import UserRepository
from splent_io.splent_feature_github.repositories import GithubRepository
from splent_io.splent_feature_identities.oauth import oauth_for
from splent_io.splent_feature_identities.services import IdentitiesService
from splent_io.splent_feature_profile.repositories import UserProfileRepository

PROVIDER = "github"


def register_github_client(app):
    """Register GitHub on the product's Authlib registry, once per app."""
    oauth_for(app).register(
        name=PROVIDER,
        client_id=app.config.get("GITHUB_CLIENT_ID") or None,
        client_secret=app.config.get("GITHUB_CLIENT_SECRET") or None,
        access_token_url="https://github.com/login/oauth/access_token",
        authorize_url="https://github.com/login/oauth/authorize",
        client_kwargs={"scope": "user:email"},
    )
    if not app.config.get("GITHUB_CLIENT_ID") or not app.config.get(
        "GITHUB_CLIENT_SECRET"
    ):
        app.logger.warning(
            "GITHUB_CLIENT_ID/GITHUB_CLIENT_SECRET not configured; GitHub login disabled"
        )


class GithubService(BaseService):
    def __init__(self):
        super().__init__(GithubRepository())
        self.user_repository = UserRepository()
        self.user_profile_repository = UserProfileRepository()
        self.identities = IdentitiesService()

    @property
    def github_client(self):
        return oauth_for(current_app).create_client(PROVIDER)

    def get_github_user_info(self, token):
        try:
            resp = self.github_client.get("https://api.github.com/user", token=token)
        except Exception as exc:
            current_app.logger.exception("GitHub userinfo request failed: %s", exc)
            return None, "Could not reach GitHub. Please try again."

        if not resp:
            current_app.logger.error("GitHub userinfo empty response")
            return None, "GitHub did not return user information. Please try again."

        if resp.status_code != 200:
            current_app.logger.error(
                "GitHub userinfo failed (%s): %s",
                resp.status_code,
                getattr(resp, "text", None),
            )
            if resp.status_code == 429:
                return (
                    None,
                    "GitHub is rate-limiting requests. Please try again in a minute.",
                )
            return None, "GitHub user information request failed. Please try again."

        data = resp.json() or {}
        github_id = data.get("id")
        if not github_id:
            current_app.logger.error("GitHub userinfo missing 'id': %s", data)
            return None, "GitHub did not provide a user ID. Please try again."

        # A GitHub profile email is private by default, so /user often omits it.
        # Without an email there is nothing to converge an existing account on,
        # so fall back to the verified primary address from /user/emails (the
        # granted ``user:email`` scope covers this).
        if not data.get("email"):
            data["email"] = self.get_primary_verified_email(token)

        return data, None

    def get_primary_verified_email(self, token):
        try:
            resp = self.github_client.get(
                "https://api.github.com/user/emails", token=token
            )
        except Exception as exc:
            current_app.logger.warning("GitHub user/emails request failed: %s", exc)
            return None

        if not resp or resp.status_code != 200:
            current_app.logger.warning(
                "GitHub user/emails failed (%s)", getattr(resp, "status_code", None)
            )
            return None

        emails = resp.json() or []
        if not isinstance(emails, list):
            return None
        entries = [e for e in emails if isinstance(e, dict)]
        primary = next(
            (e.get("email") for e in entries if e.get("primary") and e.get("verified")),
            None,
        )
        return primary or next(
            (e.get("email") for e in entries if e.get("verified")), None
        )

    def _existing_user_for_github(self, github_id: int):
        github_record = self.repository.get_by_github_id(github_id)
        if not github_record:
            return None, github_record
        profile = self.user_profile_repository.get_by_id(github_record.profile_id)
        user = self.user_repository.get_by_id(profile.user_id) if profile else None
        return user, github_record

    def get_or_create_user(self, user_info):
        if not user_info:
            return None, "Missing GitHub user information."

        github_id = user_info.get("id")
        if not github_id:
            return None, "Missing GitHub ID."

        github_login = (user_info.get("login") or "").strip()
        name = (user_info.get("name") or "").strip()
        if not name:
            name = github_login

        email = (
            (user_info.get("email") or "").strip().lower()
            if user_info.get("email")
            else None
        )

        try:
            # 1. Check if this GitHub ID already exists
            user = self.identities.linked_user(PROVIDER, github_id)
            if user:
                return user, None

            # 2. Never link to an existing account by email. GitHub has verified
            # the address, but uvlhub never verified the account's own email (a
            # password signup or an ORCID sign-in can claim any address), so
            # linking would hand this GitHub user someone else's account, or the
            # other way round. Linking goes through the connect flow instead.
            if self.identities.email_in_use(email):
                return None, (
                    "An account with this email already exists. Sign in with your usual method "
                    "and connect GitHub from your profile."
                )

            # 3. Create new user if nothing found
            user = self.user_repository.create(
                commit=False,
                password=secrets.token_urlsafe(24),
                active=True,
                email=email,
            )
            profile = self.user_profile_repository.create(
                commit=False, user_id=user.id, name=name, surname=""
            )
            self.repository.create(
                commit=False,
                github_id=github_id,
                github_login=github_login,
                profile_id=profile.id,
            )
            # uvlhub left the username out here (only the connect flow kept it),
            # so the profile showed the numeric id after a GitHub sign-up.
            self.identities.add_identity(
                user.id,
                PROVIDER,
                github_id,
                provider_username=github_login,
                email=email,
                commit=False,
            )
            self.repository.session.commit()
            return user, None
        except IntegrityError as exc:
            current_app.logger.warning(
                "IntegrityError creating GitHub user (%s): %s", github_id, exc
            )
            self.repository.session.rollback()
            user, _ = self._existing_user_for_github(github_id)
            if user:
                return user, None
            return (
                None,
                "Could not create your account due to a concurrency issue. Please try again.",
            )

        except SQLAlchemyError as exc:
            current_app.logger.exception(
                "Database error creating GitHub user (%s): %s", github_id, exc
            )
            self.repository.session.rollback()
            return (
                None,
                "Could not create your account due to a database error. Please try again.",
            )

    def link_identity(self, user: User, user_info):
        """Attach a GitHub identity to an already-authenticated user.

        Writes both the identity row (used to resolve future logins) and the
        ``Github`` domain row (used by ``profile.get_github``), so the connect
        flow leaves the account in the same shape a GitHub login would.
        """
        github_id = user_info.get("id")
        if not github_id:
            return None, "Missing GitHub ID."

        github_login = (user_info.get("login") or "").strip()
        email = (user_info.get("email") or "").strip().lower() or None

        existing = self.identities.get_identity(PROVIDER, github_id)
        if existing and existing.user_id and existing.user_id != user.id:
            return None, "This GitHub account is already linked to another user."

        try:
            if not existing:
                self.identities.add_identity(
                    user.id,
                    PROVIDER,
                    github_id,
                    provider_username=github_login,
                    email=email,
                    commit=False,
                )
            profile = getattr(user, "profile", None)
            if profile and not self.repository.get_by_github_id(github_id):
                self.repository.create(
                    commit=False,
                    github_id=github_id,
                    github_login=github_login,
                    profile_id=profile.id,
                )
            self.repository.session.commit()
            return user, None
        except (IntegrityError, SQLAlchemyError) as exc:
            current_app.logger.warning("Could not link GitHub %s: %s", github_id, exc)
            self.repository.session.rollback()
            return None, "Could not connect GitHub. Please try again."

    def forget(self, user: User, github_id: int) -> None:
        """Drop the profile's GitHub row after the identity was disconnected."""
        record = self.repository.get_by_github_id(github_id)
        profile = getattr(user, "profile", None)
        if record and profile and record.profile_id == profile.id:
            self.repository.delete(record.id)
