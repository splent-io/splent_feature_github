"""GitHub's addresses, on identities' one OAuth flow.

/github/authorize is the callback registered with GitHub, so it keeps its
address and endpoint whatever the flow does (uvlhub's frozen URLs list it).
"""

from splent_io.splent_feature_auth.decorators import login_required
from splent_io.splent_feature_github import github_bp
from splent_io.splent_feature_github.services import PROVIDER
from splent_io.splent_feature_identities.flow import (
    begin_connect,
    begin_sign_in,
    finish,
)


@github_bp.route("/github/login")
def login():
    return begin_sign_in(PROVIDER)


@github_bp.route("/github/authorize")
def authorize():
    return finish(PROVIDER)


@github_bp.route("/account/connect/github")
@login_required
def connect_github():
    return begin_connect(PROVIDER)
