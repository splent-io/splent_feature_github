"""HTTP tests for GitHub sign-in and the connect flow.

The OAuth boundary is mocked: GithubService.github_client is replaced by a
fake client and get_github_user_info returns the userinfo the test chooses.
"""

import re
from types import SimpleNamespace
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from flask import redirect, render_template, url_for
from splent_framework.assets.asset_registry import get_assets
from splent_framework.hooks.template_hooks import get_template_hooks

from splent_io.splent_feature_auth.repositories import UserRepository
from splent_io.splent_feature_github.services import GithubService
from splent_io.splent_feature_identities.repositories import (
    ExternalIdentityRepository,
)
from splent_io.splent_feature_profile.repositories import UserProfileRepository

EMAIL = "grace@example.com"
PASSWORD = "secret-123456"
GITHUB_INFO = {
    "id": 707070,
    "login": "gracehopper",
    "name": "Grace Hopper",
    "email": EMAIL,
}


def _fake_client(token_error=None):
    client = MagicMock()
    client.authorize_redirect.return_value = redirect(
        "https://github.com/login/oauth/authorize"
    )
    if token_error:
        client.authorize_access_token.side_effect = token_error
    else:
        client.authorize_access_token.return_value = {"access_token": "token123"}
    return client


def _patch_client(client=None):
    return patch.object(
        GithubService,
        "github_client",
        new_callable=PropertyMock,
        return_value=client or _fake_client(),
    )


def _logged_in_user_id(test_client):
    with test_client.session_transaction() as sess:
        return sess.get("_user_id")


def _signup_with_email(test_client):
    with test_client.application.app_context():
        user = UserRepository().create(email=EMAIL, password=PASSWORD, active=True)
        UserProfileRepository().create(user_id=user.id, name="Grace", surname="Hopper")
        return user.id


def _login(test_client):
    test_client.post("/login", data={"email": EMAIL, "password": PASSWORD})


def _github_authorize(test_client, user_info, *, session_updates=None, error=None):
    with test_client.session_transaction() as sess:
        for key, value in (session_updates or {}).items():
            sess[key] = value
    with (
        _patch_client(),
        patch.object(
            GithubService, "get_github_user_info", return_value=(user_info, error)
        ),
    ):
        return test_client.get("/github/authorize?code=x&state=y")


def _count_users(test_client):
    with test_client.application.app_context():
        return UserRepository().count()


def _providers(test_client, user_id):
    with test_client.application.app_context():
        return {
            i.provider for i in ExternalIdentityRepository().get_all_by_user(user_id)
        }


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
    if "/orcid/login-email" in block:
        assert block.index("/github/login") < block.index("/orcid/login-email")


def test_signup_page_offers_github_after_the_form(test_client):
    html = _signup_page(test_client)

    block = _providers_block(html, "signup-providers")
    assert "/github/login" in block
    assert "btn-github" in block
    assert html.index("</form>", html.index('name="submit"')) < html.index("btn-github")
    if "/orcid/login-email" in block:
        assert block.index("/github/login") < block.index("/orcid/login-email")


def test_the_buttons_keep_where_the_reader_was_heading(test_client):
    login = test_client.get("/login?next=/team").get_data(as_text=True)
    signup = _signup_page(test_client, "?next=/team")

    assert _heading_to_team(_providers_block(login, "login-providers"))
    assert _heading_to_team(_providers_block(signup, "signup-providers"))


def test_github_login_redirects_to_github(test_client):
    with _patch_client():
        response = test_client.get("/github/login")

    assert response.status_code == 302
    assert response.location.startswith("https://github.com/login/oauth/authorize")


def test_github_login_stores_next_url_in_session(test_client):
    with _patch_client():
        test_client.get("/github/login?next=/team")

    with test_client.session_transaction() as sess:
        assert sess["github_next_url"] == "/team"


# --- the callback -------------------------------------------------------


def test_authorize_handles_access_token_exception(test_client):
    with _patch_client(_fake_client(token_error=Exception("bad state"))):
        response = test_client.get("/github/authorize?code=x&state=y")

    assert response.status_code == 302
    assert "/login" in response.location
    assert _count_users(test_client) == 0


def test_authorize_handles_userinfo_error(test_client):
    response = _github_authorize(test_client, None, error="GitHub is down")

    assert response.status_code == 302
    assert "/login" in response.location
    assert _count_users(test_client) == 0


def test_authorize_creates_the_account_and_logs_in(test_client):
    response = _github_authorize(test_client, GITHUB_INFO)

    assert response.status_code == 302
    assert _count_users(test_client) == 1
    assert _logged_in_user_id(test_client) is not None


def test_authorize_returns_existing_user_on_second_login(test_client):
    _github_authorize(test_client, GITHUB_INFO)
    first = _logged_in_user_id(test_client)
    test_client.get("/logout")

    _github_authorize(test_client, GITHUB_INFO)

    assert _logged_in_user_id(test_client) == first
    assert _count_users(test_client) == 1


def test_authorize_redirects_to_next_url_when_safe(test_client):
    response = _github_authorize(
        test_client, GITHUB_INFO, session_updates={"github_next_url": "/team"}
    )

    assert response.location.endswith("/team")


def test_authorize_ignores_unsafe_next_url(test_client):
    response = _github_authorize(
        test_client,
        GITHUB_INFO,
        session_updates={"github_next_url": "https://evil.example/"},
    )

    assert "evil.example" not in response.location


def test_github_callback_with_the_email_of_an_existing_account_is_refused(
    test_client,
):
    account_id = _signup_with_email(test_client)

    response = _github_authorize(test_client, GITHUB_INFO)

    assert "/login" in response.location
    assert _logged_in_user_id(test_client) is None
    assert _count_users(test_client) == 1
    assert _providers(test_client, account_id) == set()


def test_github_callback_without_any_email_does_not_create_an_orphan_account(
    test_client,
):
    response = _github_authorize(
        test_client, {"id": 121212, "login": "noemail", "name": "No Email"}
    )

    assert "/login" in response.location
    assert _count_users(test_client) == 0


# --- connect flow -------------------------------------------------------


def test_connect_github_while_logged_in_with_email(test_client):
    account_id = _signup_with_email(test_client)
    _login(test_client)

    with _patch_client():
        test_client.get("/account/connect/github")
    with test_client.session_transaction() as sess:
        assert sess.get("github_connect_mode") is True
    response = _github_authorize(test_client, GITHUB_INFO)

    assert response.location.endswith("/profile/edit")
    assert _providers(test_client, account_id) == {"github"}
    with test_client.application.app_context():
        profile = UserRepository().get_by_id(account_id).profile
        assert profile.get_github() == GITHUB_INFO["login"]


# --- edit profile -------------------------------------------------------


def test_profile_edit_after_github_login_shows_editable_fields_and_the_other_providers(
    test_client,
):
    _github_authorize(test_client, GITHUB_INFO)  # logs the new user in

    response = test_client.get("/profile/edit")

    assert response.status_code == 200
    body = response.data.decode()
    # name pre-filled from GitHub, surname left blank for the user to complete
    assert 'name="name"' in body and "Grace Hopper" in body
    assert 'name="surname"' in body
    sections = _sections(body)
    assert 'data-provider="github"' in sections
    assert "gracehopper" in sections
    assert "/account/connect/github" not in body
    if "/orcid/login-email" in test_client.get("/login").data.decode():
        # ORCID is not linked yet, so its connect entry point is offered,
        # after GitHub's row
        assert "/account/connect/orcid" in sections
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


def _flashes(test_client):
    with test_client.session_transaction() as sess:
        return [message for _category, message in sess.get("_flashes", [])]


def test_with_signup_an_unlinked_github_account_opens_an_account(test_client, test_app):
    if "signup" not in test_app.blueprints:
        pytest.skip("the product does not install signup")

    _github_authorize(test_client, GITHUB_INFO)

    assert _count_users(test_client) == 1
    assert _logged_in_user_id(test_client) is not None


def test_without_signup_an_unlinked_github_account_opens_no_account(
    test_client, without_signup
):
    response = _github_authorize(test_client, GITHUB_INFO)

    assert response.status_code == 302
    assert response.location.endswith("/login")
    assert _count_users(test_client) == 0
    assert _logged_in_user_id(test_client) is None
    assert any("Ask an administrator for access" in m for m in _flashes(test_client))


def test_without_signup_a_github_account_without_email_hears_the_same(
    test_client, without_signup
):
    """Asking for a verified email would promise an account it cannot have."""
    _github_authorize(test_client, {"id": 121212, "login": "noemail", "name": "N"})

    flashes = _flashes(test_client)
    assert any("Ask an administrator for access" in m for m in flashes)
    assert not any("verified email" in m for m in flashes)


def test_without_signup_the_refusal_speaks_spanish(
    test_client, test_app, monkeypatch, without_signup
):
    supported = list(test_app.config.get("BABEL_SUPPORTED_LOCALES") or ["en"])
    if "es" not in supported:
        monkeypatch.setitem(
            test_app.config, "BABEL_SUPPORTED_LOCALES", [*supported, "es"]
        )
    with test_client.session_transaction() as sess:
        sess["locale"] = "es"

    _github_authorize(test_client, GITHUB_INFO)

    assert any("Pide acceso a un administrador" in m for m in _flashes(test_client))


def test_without_signup_a_linked_github_account_still_signs_in(
    test_client, without_signup
):
    account_id = _signup_with_email(test_client)
    _login(test_client)
    _github_authorize(
        test_client, GITHUB_INFO, session_updates={"github_connect_mode": True}
    )
    test_client.get("/logout")

    response = _github_authorize(test_client, GITHUB_INFO)

    assert response.status_code == 302
    assert _logged_in_user_id(test_client) == str(account_id)


def test_without_signup_github_can_still_be_connected(test_client, without_signup):
    account_id = _signup_with_email(test_client)
    _login(test_client)
    with _patch_client():
        test_client.get("/account/connect/github")

    response = _github_authorize(test_client, GITHUB_INFO)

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


@pytest.mark.parametrize("linked", [False, True])
def test_the_profile_row_carries_no_inline_style(test_app, linked):
    identity = (
        SimpleNamespace(provider_id="707070", provider_username="gracehopper")
        if linked
        else None
    )

    with test_app.test_request_context():
        html = render_template("hooks/github_profile_row.html", identity=identity)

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
