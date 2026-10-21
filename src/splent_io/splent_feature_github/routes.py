from flask import current_app, flash, redirect, request, session, url_for
from flask_login import current_user, login_user
from splent_framework.services.service_locator import service_proxy

from splent_io.splent_feature_auth.decorators import login_required
from splent_io.splent_feature_auth.routes import landing_url, safe_next_url
from splent_io.splent_feature_github import github_bp

github_service = service_proxy("GithubService")


def _back_to_login(next_url):
    return redirect(
        url_for("auth.login", next=next_url) if next_url else url_for("auth.login")
    )


@github_bp.route("/github/login")
def login():
    next_url = safe_next_url(request.form.get("next") or request.args.get("next"))
    if next_url:
        session["github_next_url"] = next_url
    else:
        session.pop("github_next_url", None)

    redirect_uri = url_for("github.authorize", _external=True)

    try:
        return github_service.github_client.authorize_redirect(redirect_uri)
    except Exception as exc:
        current_app.logger.exception("GitHub authorize_redirect failed: %s", exc)
        flash("GitHub login failed. Please try again.", "danger")
        return _back_to_login(next_url)


@github_bp.route("/github/authorize")
def authorize():
    next_url = safe_next_url(session.pop("github_next_url", None))
    connect_mode = session.pop("github_connect_mode", False)

    # One instance for the whole callback: the proxy builds a new one on
    # every attribute access.
    service = github_service._get_current_object()

    try:
        token = service.github_client.authorize_access_token()
    except Exception as exc:
        current_app.logger.exception("GitHub authorize_access_token failed: %s", exc)
        flash(
            "GitHub authorization failed (invalid session or provider error). Please try again.",
            "danger",
        )
        return _back_to_login(next_url)

    user_info, err = service.get_github_user_info(token)
    if err:
        flash(err, "danger")
        return _back_to_login(next_url)

    if connect_mode:
        if not current_user.is_authenticated:
            flash("You must be logged in to connect GitHub.", "danger")
            return redirect(url_for("auth.login"))

        _, err = service.link_identity(current_user, user_info)
        if err:
            flash(err, "danger")
            return redirect(url_for("profile.edit_profile"))

        flash("GitHub account connected successfully", "success")
        return redirect(url_for("profile.edit_profile"))

    github_id = user_info.get("id")
    if not service.identities.get_identity("github", github_id):
        # Linked to nobody, so this sign-in would open an account. A product
        # without signup refuses it here, whatever GitHub shared.
        refusal = service.new_account_refusal()
        if refusal:
            flash(refusal, "danger")
            return _back_to_login(next_url)

        # get_github_user_info already falls back to the verified primary
        # email; if GitHub still gave us nothing, bounce to login rather than
        # create an account without an email.
        if not user_info.get("email"):
            flash(
                "GitHub did not share a verified email, so we could not create your account. "
                "Make a primary email verified on GitHub, or sign in with email or ORCID.",
                "danger",
            )
            return _back_to_login(next_url)

    user, err = service.get_or_create_user(user_info)
    if err:
        flash(err, "danger")
        return _back_to_login(next_url)

    login_user(user)
    flash("Signed in with GitHub.", "success")
    return redirect(next_url or landing_url())


# ── Connecting GitHub to the signed-in account ───────────────────────────────


@github_bp.route("/account/connect/github")
@login_required
def connect_github():
    session["github_connect_mode"] = True
    return redirect(url_for("github.login"))
