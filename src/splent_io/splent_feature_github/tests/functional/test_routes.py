"""HTTP tests for GitHub sign-in and the connect flow.

identities runs the round trip; these tests go through GitHub's own
addresses with GitHub simulated (conftest.py): the OAuth client the flow
gets answers the token exchange, /user and /user/emails as the test
chooses, so everything from the button to the account is exercised.
"""

import re
from types import SimpleNamespace

import pytest
from flask import render_template, url_for
from splent_framework.assets.asset_registry import get_assets
from splent_framework.hooks.template_hooks import get_template_hooks

from splent_io.splent_feature_auth.repositories import UserRepository
from splent_io.splent_feature_identities.repositories import (
    ExternalIdentityRepository,
)
from splent_io.splent_feature_profile.repositories import UserProfileRepository
from splent_io.splent_feature_profile.services import UserProfileService

# The primary address the simulated GitHub verified (conftest.py).
EMAIL = "grace@example.com"
PASSWORD = "secret-123456"
GITHUB_ID = "707070"
COMPLETE = "/account/complete-signup"


def _logged_in_user_id(test_client):
    """The id of the account the session is signed in to, or None. auth
    1.22 keeps "<id>:<session version>", and earlier ones the bare id."""
    with test_client.session_transaction() as sess:
        signed = sess.get("_user_id")
    return str(signed).split(":", 1)[0] if signed else None


def _signup_with_email(test_client, email=EMAIL):
    with test_client.application.app_context():
        user = UserRepository().create(email=email, password=PASSWORD, active=True)
        UserProfileRepository().create(user_id=user.id, name="Grace", surname="Hopper")
        return user.id


def _login(test_client, email=EMAIL):
    test_client.post("/login", data={"email": email, "password": PASSWORD})


def _github_round_trip(test_client, path="/github/login"):
    """The button, GitHub, and its callback."""
    test_client.get(path)
    return test_client.get("/github/authorize?code=x&state=y")


def _connect(test_client):
    return _github_round_trip(test_client, "/account/connect/github")


def _sign_up(test_client, **form):
    """A GitHub sign-in that opens an account, through its last step."""
    _github_round_trip(test_client)
    return test_client.post(COMPLETE, data={"surname": "Hopper", **form})


def _count_users(test_client):
    with test_client.application.app_context():
        return UserRepository().count()


def _identity(test_client, provider_id=GITHUB_ID):
    with test_client.application.app_context():
        return ExternalIdentityRepository().get_by_provider_id("github", provider_id)


def _providers(test_client, user_id):
    with test_client.application.app_context():
        return {
            i.provider for i in ExternalIdentityRepository().get_all_by_user(user_id)
        }


def _flashes(test_client):
    with test_client.session_transaction() as sess:
        return [message for _category, message in sess.get("_flashes", [])]


def _account(test_client, email=EMAIL):
    with test_client.application.app_context():
        users = UserRepository()
        return users.get_by_email(email, active=True) or users.get_by_email(
            email, active=False
        )


# --- entry points -------------------------------------------------------


def _providers_block(html, block):
    """The buttons in the providers block of the page (login-providers,
    signup-providers): the block holds a label and links, no div of its
    own, so it ends at the first closing div."""
    assert block in html, f"no {block} block on the page"
    start = html.index(block)
    return html[start : html.index("</div>", start)]


def _sections(html):
    """What profile's edit page draws below its form, to the end of the page."""
    assert "profile-sections" in html, "no sections below the profile form"
    return html[html.index("profile-sections") :]


def _signup_page(test_client, query=""):
    if "signup.show_signup_form" not in test_client.application.view_functions:
        pytest.skip("this product has no sign-up page")
    return test_client.get(f"/signup/{query}").get_data(as_text=True)


def _heading_to_team(html):
    # url_for may or may not escape the slash in a query value.
    return "/github/login?next=/team" in html or "/github/login?next=%2Fteam" in html


def test_login_page_offers_github_before_orcid(test_client):
    body = test_client.get("/login").data.decode()

    block = _providers_block(body, "login-providers")
    assert "/github/login" in block
    assert "btn-github" in block
    assert body.index('name="submit"') < body.index("btn-github")
    if "/orcid/login" in block:
        assert block.index("/github/login") < block.index("/orcid/login")


def test_signup_page_offers_github_before_the_form(test_client):
    # The quick way in, first (UXA-47).
    html = _signup_page(test_client)

    block = _providers_block(html, "signup-providers")
    assert "/github/login" in block
    assert html.index("btn-github") < html.index('name="submit"')
    if "/orcid/login" in block:
        assert block.index("/github/login") < block.index("/orcid/login")


def test_the_buttons_keep_where_the_reader_was_heading(test_client):
    login = test_client.get("/login?next=/team").get_data(as_text=True)
    signup = _signup_page(test_client, "?next=/team")

    assert _heading_to_team(_providers_block(login, "login-providers"))
    assert _heading_to_team(_providers_block(signup, "signup-providers"))


def test_github_login_redirects_to_github_with_its_callback(test_client, github):
    response = test_client.get("/github/login")

    assert response.status_code == 302
    assert response.location.startswith("https://github.com/login/oauth/authorize")
    assert github.redirect_uri.endswith("/github/authorize")


def test_without_credentials_github_is_not_available(test_client):
    response = test_client.get("/github/login")

    assert response.location.endswith("/login")
    assert _flashes(test_client) == ["Signing in with GitHub is not available here."]


# --- sign-in ------------------------------------------------------------


@pytest.mark.opens_accounts
def test_an_unlinked_account_asks_for_the_details_of_a_new_one(test_client, github):
    response = _github_round_trip(test_client)

    assert response.location.endswith(COMPLETE)
    assert _count_users(test_client) == 0
    assert github.requests == ["user", "user/emails"]

    html = test_client.get(COMPLETE).get_data(as_text=True)
    assert "You signed in with GitHub as gracehopper" in html
    # GitHub verified the address: the account takes it, nobody types one.
    assert 'name="email"' not in html
    assert f"Your account will use {EMAIL}" in html
    # The name is GitHub's; the surname is for the person to give.
    assert 'value="Grace Hopper"' in html


@pytest.mark.opens_accounts
def test_a_verified_address_opens_an_active_account_and_signs_in(
    test_client, github, mailbox
):
    response = _sign_up(test_client, name="Grace")

    account = _account(test_client)
    assert account.active is True
    assert _logged_in_user_id(test_client) == str(account.id)
    assert "/login" not in response.location
    identity = _identity(test_client)
    assert identity.user_id == account.id
    assert identity.provider_username == "gracehopper"
    assert identity.provider_email_verified == EMAIL
    with test_client.application.app_context():
        profile = UserProfileService().get_by_user_id(account.id)
        assert (profile.name, profile.surname) == ("Grace", "Hopper")


@pytest.mark.opens_accounts
def test_the_second_sign_in_returns_to_the_same_account(test_client, github, mailbox):
    _sign_up(test_client, name="Grace")
    account_id = _logged_in_user_id(test_client)
    test_client.get("/logout")

    response = _github_round_trip(test_client, "/github/login?next=/team")

    assert _logged_in_user_id(test_client) == account_id
    assert response.location.endswith("/team")
    assert _count_users(test_client) == 1


@pytest.mark.opens_accounts
def test_a_renamed_github_account_keeps_its_link(test_client, github, mailbox):
    _sign_up(test_client, name="Grace")
    test_client.get("/logout")
    github.user["login"] = "amazinggrace"

    _github_round_trip(test_client)

    assert _identity(test_client).provider_username == "amazinggrace"


@pytest.mark.opens_accounts
def test_an_offsite_next_url_is_ignored(test_client, github, mailbox):
    _sign_up(test_client, name="Grace")
    test_client.get("/logout")

    response = _github_round_trip(
        test_client, "/github/login?next=https://evil.example/"
    )

    assert "evil.example" not in response.location


@pytest.mark.opens_accounts
def test_a_verified_address_with_an_account_opens_nothing(test_client, github, mailbox):
    """GitHub verified the address, but nothing proves the account here
    is the same person's: no account is opened, and nothing is linked."""
    account_id = _signup_with_email(test_client)

    response = _sign_up(test_client, name="Grace")

    assert response.location.endswith("/login")
    assert _logged_in_user_id(test_client) is None
    assert _count_users(test_client) == 1
    assert _providers(test_client, account_id) == set()
    [message] = _flashes(test_client)
    assert message.startswith("We could not open an account with these details.")
    assert EMAIL not in message


@pytest.mark.opens_accounts
def test_without_a_verified_address_one_is_asked_for(test_client, github, mailbox):
    github.emails = [{"email": "x@example.com", "primary": True, "verified": False}]

    _github_round_trip(test_client)
    html = test_client.get(COMPLETE).get_data(as_text=True)

    assert 'name="email"' in html


@pytest.mark.opens_accounts
def test_a_typed_address_is_not_verified(test_client, test_app, github, mailbox):
    github.emails = []

    _sign_up(test_client, name="Grace", email="typed@example.com")
    # Where the product confirms addresses, the account waits for the link
    # mailed to it, and GitHub once more.
    links = [
        found.group(1)
        for _to, _subject, body in mailbox.to("typed@example.com")
        for found in [
            re.search(r"https?://[^/\s]+(/account/complete-signup/\S+)", body)
        ]
        if found
    ]
    if links:
        assert _account(test_client, "typed@example.com") is None
        # The link opens a page with a button, which goes on to GitHub.
        test_client.post(links[-1])
        test_client.get("/github/authorize?code=x&state=y")

    account = _account(test_client, "typed@example.com")
    assert account is not None
    assert _logged_in_user_id(test_client) == str(account.id)
    # Confirmed here, if at all: GitHub verified none of it.
    assert _identity(test_client).provider_email_verified is None


@pytest.mark.opens_accounts
def test_emails_github_refuses_to_list_are_none(test_client, github, mailbox):
    github.status["user/emails"] = 403

    _github_round_trip(test_client)

    assert 'name="email"' in test_client.get(COMPLETE).get_data(as_text=True)


def test_a_callback_github_does_not_confirm_signs_nobody_in(test_client, github):
    github.token_error = ValueError("bad_verification_code")

    response = _github_round_trip(test_client)

    assert response.location.endswith("/login")
    assert _flashes(test_client) == [
        "GitHub did not confirm the sign-in. Please try again."
    ]


def test_github_rate_limiting_is_told(test_client, github):
    github.status["user"] = 429

    response = _github_round_trip(test_client)

    assert response.location.endswith("/login")
    assert _flashes(test_client) == [
        "GitHub is rate limiting requests. Please try again in a minute."
    ]


@pytest.mark.parametrize("user_id", [None, "707070", True])
def test_an_answer_without_a_numeric_id_opens_nothing(test_client, github, user_id):
    github.user["id"] = user_id

    response = _github_round_trip(test_client)

    assert response.location.endswith("/login")
    assert _flashes(test_client) == [
        "GitHub did not say who you are. Please try again."
    ]


# --- connect flow -------------------------------------------------------


def test_connect_github_requires_login(test_client):
    response = test_client.get("/account/connect/github")

    assert "/login" in response.location


def test_connect_github_while_logged_in_with_email(test_client, github):
    account_id = _signup_with_email(test_client)
    _login(test_client)

    response = _connect(test_client)

    assert response.location.endswith("/profile/edit")
    assert _count_users(test_client) == 1
    assert _providers(test_client, account_id) == {"github"}
    # GitHub's verified address is the account's own: kept as its proof.
    assert _identity(test_client).provider_email_verified == EMAIL


def test_connecting_a_github_account_with_another_address_keeps_no_proof(
    test_client, github
):
    _signup_with_email(test_client, "work@example.com")
    _login(test_client, "work@example.com")

    _connect(test_client)

    assert _identity(test_client).provider_email_verified is None


@pytest.mark.opens_accounts
def test_a_github_account_linked_elsewhere_cannot_be_connected(
    test_client, github, mailbox
):
    _sign_up(test_client, name="Grace")
    test_client.get("/logout")
    other = _signup_with_email(test_client, "other@example.com")
    _login(test_client, "other@example.com")

    _connect(test_client)

    assert _providers(test_client, other) == set()
    assert any(
        "already connected to another account" in m for m in _flashes(test_client)
    )


@pytest.mark.opens_accounts
def test_disconnecting_github_stops_it_from_signing_in(test_client, github):
    account_id = _signup_with_email(test_client)
    _login(test_client)
    _connect(test_client)

    test_client.post(f"/account/disconnect/github/{GITHUB_ID}")
    test_client.get("/logout")
    response = _github_round_trip(test_client)

    assert _providers(test_client, account_id) == set()
    assert response.location.endswith(COMPLETE)


# --- edit profile -------------------------------------------------------


def test_the_profile_shows_the_linked_account_as_a_link(test_client, github):
    _signup_with_email(test_client)
    _login(test_client)
    _connect(test_client)

    body = test_client.get("/profile/edit").data.decode()

    sections = _sections(body)
    assert 'data-provider="github"' in sections
    assert 'href="https://github.com/gracehopper"' in sections
    assert "/account/connect/github" not in body
    if "/account/connect/orcid" in sections:
        # ORCID is not linked, so its connect entry is offered, after GitHub.
        assert sections.index('data-identity="github"') < sections.index(
            'data-identity="orcid"'
        )


def test_the_github_row_speaks_spanish(test_client, test_app, monkeypatch):
    supported = list(test_app.config.get("BABEL_SUPPORTED_LOCALES") or ["en"])
    if "es" not in supported:
        monkeypatch.setitem(
            test_app.config, "BABEL_SUPPORTED_LOCALES", [*supported, "es"]
        )
    _signup_with_email(test_client)
    _login(test_client)
    with test_client.session_transaction() as session:
        session["locale"] = "es"

    sections = _sections(test_client.get("/profile/edit").data.decode())

    assert "Conectar GitHub" in sections


def test_the_github_row_is_a_section_below_the_profile_form(test_client):
    _signup_with_email(test_client)
    _login(test_client)

    body = test_client.get("/profile/edit").data.decode()

    sections = _sections(body)
    assert 'data-identity="github"' in sections
    assert "/account/connect/github" in sections
    # Outside the profile form: the row has links and buttons of its own.
    profile_form_end = body.index("</form>", body.index('name="surname"'))
    assert profile_form_end < body.index('data-identity="github"')


# --- a product without signup ------------------------------------------


@pytest.fixture
def without_signup(test_app, monkeypatch):
    """The product as if it did not install signup, which opens
    registration. Its pages stay routed; only the check sees it gone."""
    monkeypatch.delitem(test_app.blueprints, "signup", raising=False)


def test_without_signup_an_unlinked_github_account_opens_no_account(
    test_client, github, without_signup
):
    response = _github_round_trip(test_client)

    assert response.location.endswith("/login")
    assert _count_users(test_client) == 0
    assert any("Ask an administrator for access" in m for m in _flashes(test_client))


def test_without_signup_the_refusal_speaks_spanish(
    test_client, test_app, monkeypatch, github, without_signup
):
    supported = list(test_app.config.get("BABEL_SUPPORTED_LOCALES") or ["en"])
    if "es" not in supported:
        monkeypatch.setitem(
            test_app.config, "BABEL_SUPPORTED_LOCALES", [*supported, "es"]
        )
    with test_client.session_transaction() as sess:
        sess["locale"] = "es"

    _github_round_trip(test_client)

    assert any("Pide acceso a un administrador" in m for m in _flashes(test_client))


def test_without_signup_a_linked_github_account_still_signs_in(
    test_client, github, without_signup
):
    account_id = _signup_with_email(test_client)
    _login(test_client)
    _connect(test_client)
    test_client.get("/logout")

    _github_round_trip(test_client)

    assert _logged_in_user_id(test_client) == str(account_id)


def test_without_signup_github_can_still_be_connected(
    test_client, github, without_signup
):
    account_id = _signup_with_email(test_client)
    _login(test_client)

    response = _connect(test_client)

    assert response.location.endswith("/profile/edit")
    assert _providers(test_client, account_id) == {"github"}


# --- GitHub's colours ---------------------------------------------------


def _tag_with_class(html, css_class):
    match = re.search(rf"<a\b[^>]*\b{css_class}\b[^>]*>", html, re.S)
    assert match, f"no element with {css_class}"
    return match.group(0)


def test_the_button_carries_no_inline_style(test_client):
    html = test_client.get("/login").get_data(as_text=True)

    assert "style=" not in _tag_with_class(html, "btn-github")


@pytest.mark.opens_accounts
def test_an_account_github_opened_sets_a_password_before_disconnecting_it(
    test_client, github, mailbox
):
    """Nobody knows its password, so GitHub is its only way in: the row
    offers a password first, and the disconnect is refused."""
    _sign_up(test_client, name="Grace")
    account = _account(test_client)
    assert account.has_usable_password is False
    assert (account.account_origin, account.email_verified_via) == (
        "github",
        "github",
    )

    page = test_client.get("/profile/edit").get_data(as_text=True)
    refused = test_client.post(f"/account/disconnect/github/{GITHUB_ID}")

    assert "data-set-password-first" in page
    assert "github-identity__disconnect" not in page
    assert refused.location.endswith("/account#password")
    assert _providers(test_client, account.id) == {"github"}


@pytest.mark.parametrize("can_disconnect", [False, True])
def test_the_row_offers_a_password_before_the_last_way_in(test_app, can_disconnect):
    with test_app.test_request_context():
        html = render_template(
            "hooks/github_profile_row.html",
            identity=SimpleNamespace(provider_id=GITHUB_ID, provider_username="g"),
            github_url="https://github.com/g",
            can_disconnect=can_disconnect,
        )

    assert ("github-identity__disconnect" in html) is can_disconnect
    assert ("data-set-password-first" in html) is not can_disconnect


@pytest.mark.parametrize("linked", [False, True])
def test_the_profile_row_carries_no_inline_style(test_app, linked):
    identity = (
        SimpleNamespace(provider_id=GITHUB_ID, provider_username="gracehopper")
        if linked
        else None
    )

    with test_app.test_request_context():
        html = render_template(
            "hooks/github_profile_row.html",
            identity=identity,
            github_url="https://github.com/gracehopper" if linked else None,
        )

    assert 'data-identity="github"' in html
    assert "style=" not in html
    assert "#212529" not in html


def test_the_stylesheet_is_registered_for_the_public_shell(test_app):
    with test_app.test_request_context():
        href = url_for("github.assets", subfolder="css", filename="github.css")

        assert any(asset.startswith(href) for asset in get_assets("css"))


def test_the_app_shell_loads_the_stylesheet(test_client):
    from splent_io.splent_feature_github.hooks import github_stylesheet

    assert github_stylesheet in get_template_hooks("layout.head.css")
    html = test_client.get("/login").get_data(as_text=True)

    assert "github.css" in html


def test_the_stylesheet_holds_githubs_grey(test_client, test_app):
    with test_app.test_request_context():
        href = url_for("github.assets", subfolder="css", filename="github.css")

    response = test_client.get(href)

    assert response.status_code == 200
    css = response.get_data(as_text=True)
    assert ".btn.btn-github" in css
    assert "#24292f" in css
