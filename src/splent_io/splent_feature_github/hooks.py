"""Template hooks for splent_feature_github.

GitHub offers itself first on the login page (auth's auth.login.providers)
and on the sign-up page when the product has one (signup's
signup.providers). On the edit-profile page it shows the linked account, as a
link to it on GitHub, or a "Connect GitHub" link, first among the sections
below the form (profile's profile.edit.sections).

Every slot is filled by name, so a product without signup simply has no
sign-up page to show the button on.

GitHub's colours are in assets/css/github.css. The public shell loads it
from the asset registry (see __init__.py), and the app shell, which does not
render the registry, through its layout.head.css slot.
"""

from flask import render_template, request, url_for
from flask_login import current_user
from markupsafe import Markup

from splent_framework.hooks.template_hooks import register_template_hook

# Before ORCID, which takes 20, in every slot both of them fill.
ORDER = 10


def github_login_button():
    from splent_io.splent_feature_auth.routes import safe_next_url

    # The login and the sign-up both carry where the reader was heading, in
    # the query string and, after a failed post, in their form.
    next_url = safe_next_url(request.form.get("next") or request.args.get("next"))
    return render_template("hooks/github_login_button.html", next_url=next_url)


def github_profile_row():
    from splent_io.splent_feature_github.services import PROVIDER, github_url
    from splent_io.splent_feature_identities.services import IdentitiesService

    identities = IdentitiesService()
    identity = identities.identity_of(current_user.id, PROVIDER)
    return render_template(
        "hooks/github_profile_row.html",
        identity=identity,
        github_url=github_url(identity) if identity else None,
        # The only way the account signs in is not disconnected: the row
        # offers to set a password first.
        can_disconnect=identity is not None
        and identities.keeps_a_way_in(current_user, PROVIDER, identity.provider_id),
    )


def github_stylesheet():
    href = url_for("github.assets", subfolder="css", filename="github.css")
    return Markup(f'<link rel="stylesheet" href="{href}">')


register_template_hook("auth.login.providers", github_login_button, order=ORDER)
register_template_hook("signup.providers", github_login_button, order=ORDER)
register_template_hook("profile.edit.sections", github_profile_row, order=ORDER)
register_template_hook("layout.head.css", github_stylesheet)
