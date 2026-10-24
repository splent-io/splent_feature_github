"""
github feature configuration.

The OAuth app registered at https://github.com/settings/developers.
Without both values GitHub sign-in is off: the app logs a warning at start,
and whoever tries is told it is not available.

[tool.splent.config_schema] in pyproject.toml declares each one's type, the
secret among them. A framework that reads it (1.22.0 and later) resolves
them itself right after inject_config, and the product's value reaches
app.config as written, so services.py reads the scope with its default. An
older one leaves them to this module.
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
