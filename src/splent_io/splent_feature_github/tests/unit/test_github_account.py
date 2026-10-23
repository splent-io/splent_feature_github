"""Who signed in, read from GitHub's API.

GitHub is the only thing this feature knows that identities does not: its
endpoints, its scope, and which of the addresses /user/emails lists is one
GitHub verified.
"""

from types import SimpleNamespace

import pytest
from flask import Flask

from splent_io.splent_feature_github.services import (
    API,
    fetch_github_account,
    github_provider,
    github_url,
    register_github,
    verified_email,
)
from splent_io.splent_feature_identities.oauth import (
    ProviderError,
    oauth_client,
    oauth_provider,
)


def test_the_primary_address_when_github_verified_it():
    emails = [
        {"email": "old@example.com", "primary": False, "verified": True},
        {"email": " grace@example.com ", "primary": True, "verified": True},
    ]

    assert verified_email(emails) == "grace@example.com"


def test_any_verified_address_when_the_primary_one_is_not():
    emails = [
        {"email": "grace@example.com", "primary": True, "verified": False},
        {"email": "old@example.com", "primary": False, "verified": True},
    ]

    assert verified_email(emails) == "old@example.com"


@pytest.mark.parametrize(
    "emails",
    [
        [],
        [{"email": "grace@example.com", "primary": True, "verified": False}],
        [{"email": "", "primary": True, "verified": True}],
        [{"email": None, "primary": True, "verified": True}],
        ["grace@example.com"],
        {"email": "grace@example.com"},
        None,
    ],
    ids=["none", "unverified", "empty", "missing", "not objects", "not a list", "null"],
)
def test_no_verified_address_is_none(emails):
    assert verified_email(emails) is None


class _Response:
    def __init__(self, payload, status_code=200):
        self.payload, self.status_code = payload, status_code

    def json(self):
        return self.payload


class _Client:
    def __init__(self, user, emails=(), emails_status=200):
        self.answers = {
            "user": _Response(user),
            "user/emails": _Response(list(emails), emails_status),
        }
        self.asked = []

    def get(self, path, token=None):
        self.asked.append(path)
        return self.answers[path]


def _read(test_app, client):
    with test_app.test_request_context():
        return fetch_github_account(client, {"access_token": "t"})


def test_the_account_is_the_numeric_id_the_login_and_the_verified_address(test_app):
    client = _Client(
        {"id": 707070, "login": "gracehopper", "name": " Grace   Hopper "},
        [{"email": "grace@example.com", "primary": True, "verified": True}],
    )

    account = _read(test_app, client)

    assert account.provider_id == "707070"
    assert account.username == "gracehopper"
    assert account.email == "grace@example.com"
    # GitHub has one name: it starts the name, and the surname is asked.
    assert account.details == {"name": "Grace Hopper"}
    assert client.asked == ["user", "user/emails"]


def test_the_public_address_on_user_is_never_taken_for_a_verified_one(test_app):
    client = _Client(
        {"id": 1, "login": "x", "email": "public@example.com"},
        [{"email": "public@example.com", "primary": True, "verified": False}],
    )

    assert _read(test_app, client).email is None


def test_without_a_name_the_login_starts_it(test_app):
    account = _read(test_app, _Client({"id": 1, "login": "gracehopper", "name": None}))

    assert account.details == {"name": "gracehopper"}


def test_addresses_github_will_not_list_are_none(test_app):
    client = _Client({"id": 1, "login": "x"}, emails_status=403)

    assert _read(test_app, client).email is None


@pytest.mark.parametrize("value", [None, "707070", 7.5, True, False])
def test_an_answer_without_a_numeric_id_is_an_error_for_the_person(test_app, value):
    with pytest.raises(ProviderError) as error:
        _read(test_app, _Client({"id": value, "login": "x"}))

    assert str(error.value) == "GitHub did not say who you are. Please try again."


def test_the_account_links_to_its_page_by_login():
    assert github_url(SimpleNamespace(provider_username="gracehopper")) == (
        "https://github.com/gracehopper"
    )
    # Accounts linked before the login was kept have nothing to link to.
    assert github_url(SimpleNamespace(provider_username=None)) is None


def test_the_provider_github_describes():
    provider = github_provider({})

    assert provider.name == "github"
    assert provider.label == "GitHub"
    assert provider.authorize_url == "https://github.com/login/oauth/authorize"
    assert provider.access_token_url == "https://github.com/login/oauth/access_token"
    assert provider.api_base_url == API == "https://api.github.com/"
    assert provider.scope == "user:email"
    assert provider.callback_endpoint == "github.authorize"


def test_github_joins_the_products_registry():
    app = Flask(__name__)
    app.config.update(GITHUB_CLIENT_ID="client-id", GITHUB_CLIENT_SECRET="secret")

    register_github(app)

    client = oauth_client("github", app)
    assert client.client_id == "client-id"
    assert client.client_kwargs["scope"] == "user:email"
    assert client.client_kwargs["default_timeout"] > 0
    assert oauth_provider("github", app).label == "GitHub"


def test_the_scope_is_read_from_the_settings(monkeypatch):
    from splent_io.splent_feature_github.config import inject_config

    monkeypatch.delenv("GITHUB_SCOPE", raising=False)
    app = Flask(__name__)
    inject_config(app)
    assert app.config["GITHUB_SCOPE"] == "user:email"

    monkeypatch.setenv("GITHUB_SCOPE", " read:user user:email ")
    app = Flask(__name__)
    inject_config(app)
    register_github(app)

    assert oauth_client("github", app).client_kwargs["scope"] == (
        "read:user user:email"
    )
