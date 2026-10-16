"""
github feature configuration.

The OAuth app registered at https://github.com/settings/developers.
Without both values GitHub sign-in is disabled (the redirect fails and the
user is sent back to the login page with a message).
"""

import os


def inject_config(app):
    app.config.update(
        {
            "GITHUB_CLIENT_ID": os.getenv("GITHUB_CLIENT_ID", ""),
            "GITHUB_CLIENT_SECRET": os.getenv("GITHUB_CLIENT_SECRET", ""),
        }
    )
