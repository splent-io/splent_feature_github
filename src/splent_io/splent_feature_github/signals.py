"""Signal handlers for splent_feature_github."""

from splent_framework.signals.signal_utils import connect_signal


@connect_signal("identity-disconnected", "splent_feature_github")
def on_identity_disconnected(sender, user, provider, provider_id, **kwargs):
    # Drop the profile's GitHub row too, or a later sign-in with the same
    # account would still resolve this user through it.
    if provider != "github" or not str(provider_id).isdigit():
        return
    from splent_io.splent_feature_github.services import GithubService

    GithubService().forget(user, int(provider_id))
