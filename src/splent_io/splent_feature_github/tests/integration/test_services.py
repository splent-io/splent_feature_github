"""Service-level tests for GitHub sign-in and account linking."""

from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from sqlalchemy.exc import IntegrityError

from splent_io.splent_feature_auth.repositories import UserRepository
from splent_io.splent_feature_github.repositories import GithubRepository
from splent_io.splent_feature_github.services import GithubService
from splent_io.splent_feature_identities.repositories import (
    ExternalIdentityRepository,
)
from splent_io.splent_feature_identities.services import IdentitiesService
from splent_io.splent_feature_profile.repositories import UserProfileRepository

EMAIL = "ada@example.com"
PASSWORD = "secret-123456"
GITHUB_INFO = {
    "id": 424242,
    "login": "adalovelace",
    "name": "Ada Lovelace",
    "email": EMAIL,
}


def _providers(user_id):
    return {i.provider for i in ExternalIdentityRepository().get_all_by_user(user_id)}


def _signup_with_email(email=EMAIL):
    user = UserRepository().create(email=email, password=PASSWORD, active=True)
    UserProfileRepository().create(user_id=user.id, name="Ada", surname="Lovelace")
    return user


def _response(status_code, payload=None):
    return SimpleNamespace(status_code=status_code, json=lambda: payload, text="")


def _with_client(*responses):
    client = MagicMock()
    client.get.side_effect = list(responses)
    return patch.object(
        GithubService, "github_client", new_callable=PropertyMock, return_value=client
    )


# --- the userinfo call ----------------------------------------------------


def test_get_github_user_info_returns_data_on_success(clean_database):
    payload = {"id": 1, "login": "ada", "email": EMAIL}
    with _with_client(_response(200, payload)):
        data, err = GithubService().get_github_user_info(token={"access_token": "x"})

    assert err is None
    assert data["login"] == "ada"


def test_get_github_user_info_reports_rate_limiting(clean_database):
    with _with_client(_response(429)):
        data, err = GithubService().get_github_user_info(token={"access_token": "x"})

    assert data is None
    assert "rate-limiting" in err


def test_get_github_user_info_rejects_missing_id(clean_database):
    with _with_client(_response(200, {"login": "ada"})):
        data, err = GithubService().get_github_user_info(token={"access_token": "x"})

    assert data is None
    assert err


def test_github_user_info_backfills_the_verified_primary_email(clean_database):
    """GitHub profile emails are private by default; the service must fall back
    to the verified primary from /user/emails so the account can converge."""
    emails = [
        {"email": "old@example.com", "primary": False, "verified": True},
        {"email": EMAIL, "primary": True, "verified": True},
    ]
    with _with_client(
        _response(200, {"id": 555, "login": "ada", "name": "Ada"}),
        _response(200, emails),
    ):
        data, err = GithubService().get_github_user_info(token={"access_token": "x"})

    assert err is None
    assert data["email"] == EMAIL


# --- creating and resolving accounts -------------------------------------


def test_get_or_create_user_creates_a_new_account(clean_database):
    user, err = GithubService().get_or_create_user(GITHUB_INFO)

    assert err is None
    assert user.email == EMAIL
    assert UserRepository().count() == 1
    assert _providers(user.id) == {"github"}


def test_second_github_login_returns_the_same_user(clean_database):
    first, _ = GithubService().get_or_create_user(GITHUB_INFO)
    second, err = GithubService().get_or_create_user(GITHUB_INFO)

    assert err is None
    assert second.id == first.id
    assert UserRepository().count() == 1


def test_get_or_create_user_rejects_missing_information(clean_database):
    user, err = GithubService().get_or_create_user(None)
    assert user is None and err

    user, err = GithubService().get_or_create_user({"login": "x"})
    assert user is None and err


def test_get_or_create_user_with_empty_name_uses_login(clean_database):
    user, err = GithubService().get_or_create_user(
        {"id": 99999, "login": "mylogin", "name": ""}
    )

    assert err is None
    assert user.profile.name == "mylogin"


def test_github_login_leaves_surname_blank_for_the_user_to_complete(clean_database):
    user, _ = GithubService().get_or_create_user(GITHUB_INFO)

    assert user.profile.name == "Ada Lovelace"
    assert user.profile.surname == ""


def test_get_or_create_user_handles_integrity_error_gracefully(clean_database):
    service = GithubService()

    with patch.object(
        service.repository,
        "create",
        side_effect=IntegrityError("Duplicate key", None, None),
    ):
        user, err = service.get_or_create_user(
            {"id": 55555, "login": "concurrent_user", "name": "Concurrent"}
        )

    assert user is None
    assert "concurrency issue" in err


def test_github_login_never_joins_an_existing_account_by_email(clean_database):
    """GitHub verified the address, but nothing verified the account's."""
    account = _signup_with_email()

    user, err = GithubService().get_or_create_user(GITHUB_INFO)

    assert user is None
    assert "connect GitHub from your profile" in err
    assert UserRepository().count() == 1
    assert _providers(account.id) == set()


# --- connect flow ---------------------------------------------------------


def test_github_link_identity_writes_both_the_identity_and_the_domain_row(
    clean_database,
):
    account = _signup_with_email()

    user, err = GithubService().link_identity(account, GITHUB_INFO)

    assert err is None and user.id == account.id
    assert "github" in _providers(account.id)
    assert account.profile.get_github() == GITHUB_INFO["login"]
    again, err = GithubService().get_or_create_user(
        {"id": GITHUB_INFO["id"], "login": "x", "name": "x"}
    )
    assert err is None
    assert again.id == account.id


def test_link_identity_rejects_an_identity_owned_by_someone_else(clean_database):
    GithubService().get_or_create_user(GITHUB_INFO)
    other = _signup_with_email("other@example.com")

    user, err = GithubService().link_identity(other, GITHUB_INFO)

    assert user is None
    assert "already linked to another user" in err


def test_disconnecting_github_drops_the_profile_row(clean_database):
    account = _signup_with_email()
    GithubService().link_identity(account, GITHUB_INFO)

    IdentitiesService().disconnect(account, "github", GITHUB_INFO["id"])

    assert account.profile.get_github() is None
    assert GithubRepository().get_by_github_id(GITHUB_INFO["id"]) is None


def test_get_by_github_id(clean_database):
    user, _ = GithubService().get_or_create_user(GITHUB_INFO)

    record = GithubRepository().get_by_github_id(GITHUB_INFO["id"])
    assert record.profile_id == user.profile.id
    assert repr(record) == "Github<adalovelace>"
    assert GithubRepository().get_by_github_id(1) is None


# --- across providers -----------------------------------------------------


def test_github_login_does_not_join_an_orcid_account_with_the_same_email(
    clean_database,
):
    """An ORCID account's email was typed by hand, so a GitHub user with that
    address must not be let into it."""
    orcid = pytest.importorskip("splent_io.splent_feature_orcid.services")
    orcid_user, _ = orcid.OrcidService().get_or_create_user(
        {"sub": "0000-0002-1111-2222", "given_name": "Ada", "family_name": "L"},
        email=EMAIL,
    )

    github_user, err = GithubService().get_or_create_user(GITHUB_INFO)

    assert github_user is None and err is not None
    assert UserRepository().count() == 1
    assert _providers(orcid_user.id) == {"orcid"}


def test_email_account_connects_both_providers_and_they_resolve_to_it(
    clean_database,
):
    orcid = pytest.importorskip("splent_io.splent_feature_orcid.services")
    orcid_info = {"sub": "0000-0002-1111-2222", "given_name": "Ada"}
    account = _signup_with_email()
    orcid.OrcidService().link_identity(account, orcid_info, email=EMAIL)
    GithubService().link_identity(account, GITHUB_INFO)

    orcid_user, _ = orcid.OrcidService().get_or_create_user(orcid_info, email=None)
    github_user, _ = GithubService().get_or_create_user(GITHUB_INFO)

    assert orcid_user.id == account.id
    assert github_user.id == account.id
    assert UserRepository().count() == 1
    assert _providers(account.id) == {"orcid", "github"}
    # the original email credentials still belong to the same account
    assert UserRepository().get_by_email(EMAIL).check_password(PASSWORD) is True


# --- a product without signup opens no accounts ------------------------


@pytest.fixture
def without_signup(test_app, monkeypatch):
    """The product as if it did not install signup, which opens
    registration."""
    monkeypatch.delitem(test_app.blueprints, "signup", raising=False)


def test_with_signup_an_unlinked_github_account_opens_an_account(
    test_app, clean_database
):
    if "signup" not in test_app.blueprints:
        pytest.skip("the product does not install signup")

    user, err = GithubService().get_or_create_user(GITHUB_INFO)

    assert err is None
    assert user is not None
    assert UserRepository().count() == 1


def test_without_signup_an_unlinked_github_account_opens_no_account(
    clean_database, without_signup
):
    user, err = GithubService().get_or_create_user(GITHUB_INFO)

    assert user is None
    assert "administrator" in err
    assert "GitHub" in err
    assert UserRepository().count() == 0
    assert GithubRepository().get_by_github_id(GITHUB_INFO["id"]) is None


def test_without_signup_the_refusal_says_nothing_about_an_existing_account(
    clean_database, without_signup
):
    """The same words whether or not GitHub's email has an account here."""
    _, free = GithubService().get_or_create_user(GITHUB_INFO)
    _signup_with_email()

    _, taken = GithubService().get_or_create_user(GITHUB_INFO)

    assert taken == free


def test_without_signup_a_linked_github_account_still_signs_in(
    clean_database, without_signup
):
    account = _signup_with_email()
    GithubService().link_identity(account, GITHUB_INFO)

    user, err = GithubService().get_or_create_user(GITHUB_INFO)

    assert err is None
    assert user.id == account.id


def test_without_signup_github_can_still_be_connected(clean_database, without_signup):
    account = _signup_with_email()

    user, err = GithubService().link_identity(account, GITHUB_INFO)

    assert err is None and user.id == account.id
    assert _providers(account.id) == {"github"}
