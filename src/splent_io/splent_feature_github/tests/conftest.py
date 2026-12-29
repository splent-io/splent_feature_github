from splent_framework.fixtures.fixtures import *  # noqa: F401,F403

import pytest
from flask import redirect

# A sign-in with GitHub opens an account only where the product installs
# signup (identities' registration_is_open), which github does not require.
# The tests that open one run with signup, and the neutral app of the
# release gate holds it because the tests import it.
try:
    from splent_io.splent_feature_signup import signup_bp  # noqa: F401
except ImportError:  # a product without signup, which skips those tests
    pass


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "opens_accounts: opens an account through the provider, skipped on a "
        "product without signup",
    )


@pytest.fixture(autouse=True)
def _signup_it_needs(request):
    if request.node.get_closest_marker("opens_accounts") is None:
        return
    if "signup" not in request.getfixturevalue("test_app").blueprints:
        pytest.skip("this product does not install signup")


#: What GitHub's /user answers, unless a test says otherwise.
USER = {"id": 707070, "login": "gracehopper", "name": "Grace Hopper", "email": None}
#: And its /user/emails: the primary address, verified.
EMAILS = [
    {"email": "grace@example.com", "primary": True, "verified": True},
    {"email": "old@example.com", "primary": False, "verified": False},
]


class _Response:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class FakeGithub:
    """GitHub as the tests make it answer, without leaving the process.

    ``user`` and ``emails`` are what /user and /user/emails return, and
    ``status`` maps a path to the HTTP status it answers with (200 unless
    said). ``token_error`` makes the token exchange fail, as a forged or
    replayed callback does. ``requests`` keeps the paths asked for.
    """

    def __init__(self):
        self.user = dict(USER)
        self.emails = [dict(e) for e in EMAILS]
        self.status = {}
        self.token_error = None
        self.requests = []
        self.redirect_uri = None

    def client(self):
        fake = self

        class Client:
            def authorize_redirect(self, redirect_uri):
                fake.redirect_uri = redirect_uri
                return redirect("https://github.com/login/oauth/authorize")

            def authorize_access_token(self):
                if fake.token_error is not None:
                    raise fake.token_error
                return {"access_token": "token", "token_type": "bearer"}

            def get(self, path, token=None):
                fake.requests.append(path)
                payload = fake.user if path == "user" else fake.emails
                return _Response(fake.status.get(path, 200), payload)

        return Client()


@pytest.fixture
def github(test_app, monkeypatch):
    """GitHub configured, and simulated: the flow's OAuth client is the
    fake one for the length of the test."""
    fake = FakeGithub()
    monkeypatch.setitem(test_app.config, "GITHUB_CLIENT_ID", "client-id")
    monkeypatch.setitem(test_app.config, "GITHUB_CLIENT_SECRET", "secret")
    monkeypatch.setattr(
        "splent_io.splent_feature_identities.flow.oauth_client",
        lambda name, app=None: fake.client(),
    )
    return fake


class Mailbox(list):
    def to(self, address):
        return [mail for mail in self if mail[0] == address]


@pytest.fixture
def mailbox(test_app, monkeypatch):
    """The product's MailService, replaced by one that keeps what it is
    asked to send instead of reaching an SMTP server."""
    sent = Mailbox()

    class KeepingMailService:
        def send(self, to, subject, body, reply_to=None):
            sent.append((to, subject, body))
            return True

    monkeypatch.setitem(test_app.splent_services, "MailService", KeepingMailService)
    return sent
