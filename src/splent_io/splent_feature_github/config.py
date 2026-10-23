"""
github feature configuration.

The OAuth app registered at https://github.com/settings/developers.
Without both values GitHub sign-in is off: the app logs a warning at start,
and whoever tries is told it is not available.
"""

import os

from splent_io.splent_feature_github.services import DEFAULT_SCOPE


def inject_config(app):
    app.config.update(
        {
            "GITHUB_CLIENT_ID": os.getenv("GITHUB_CLIENT_ID", ""),
            "GITHUB_CLIENT_SECRET": os.getenv("GITHUB_CLIENT_SECRET", ""),
            "GITHUB_SCOPE": os.getenv("GITHUB_SCOPE", "").strip() or DEFAULT_SCOPE,
        }
    )
