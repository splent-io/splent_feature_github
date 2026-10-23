from splent_framework.assets.asset_registry import register_asset
from splent_framework.blueprints.base_blueprint import create_blueprint

from splent_io.splent_feature_github.services import register_github

github_bp = create_blueprint(__name__)


def init_feature(app):
    from splent_io.splent_feature_github.config import inject_config

    inject_config(app)
    # GitHub on identities' registry: identities runs the sign-in, the
    # callback, the connect and the opening of new accounts.
    register_github(app)
    # GitHub's colours on its button and its profile row, for the public
    # shell. The app shell gets the same file through layout.head.css.
    register_asset(
        "css", "github.assets", order=100, subfolder="css", filename="github.css"
    )


def inject_context_vars(app):
    return {}
