"""github feature configuration.

The OAuth app registered at https://github.com/settings/developers.
Without both values GitHub sign-in is off: the app logs a warning at start,
and whoever tries is told it is not available.

[tool.splent.config_schema] in pyproject.toml declares every key, the
secret among them, and the framework resolves each one into app.config,
typed, right after inject_config: the default, the product's
[tool.splent.config], then the environment.
"""


def inject_config(app):
    """Nothing to derive: the framework resolves every declared key."""
