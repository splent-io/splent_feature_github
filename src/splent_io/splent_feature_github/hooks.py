"""Template hooks for splent_feature_github.

uvlhub offers GitHub first on the login page, and shows the linked account
or a "Connect GitHub" link first on the edit-profile page.
"""

from flask import render_template, request
from flask_login import current_user

from splent_framework.hooks.template_hooks import register_template_hook


def github_login_button():
    from splent_io.splent_feature_auth.routes import safe_next_url

    next_url = safe_next_url(request.form.get("next") or request.args.get("next"))
    return render_template("hooks/github_login_button.html", next_url=next_url)


def github_profile_row():
    from splent_io.splent_feature_identities.services import IdentitiesService

    identity = next(
        (
            i
            for i in IdentitiesService().identities_of(current_user.id)
            if i.provider == "github"
        ),
        None,
    )
    return render_template("hooks/github_profile_row.html", identity=identity)


register_template_hook("auth.login.providers", github_login_button, order=10)
register_template_hook("profile.edit.identities", github_profile_row, order=10)
