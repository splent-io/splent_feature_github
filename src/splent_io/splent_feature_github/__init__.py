from splent_framework.blueprints.base_blueprint import create_blueprint
from splent_framework.refinement import refine_model
from splent_framework.services.service_locator import register_service

from splent_io.splent_feature_github.models import UserProfileGithubMixin
from splent_io.splent_feature_github.services import (
    GithubService,
    register_github_client,
)

github_bp = create_blueprint(__name__)


def init_feature(app):
    from splent_io.splent_feature_github.config import inject_config

    inject_config(app)
    register_service(app, "GithubService", GithubService)
    register_github_client(app)
    refine_model("UserProfile", UserProfileGithubMixin)


def inject_context_vars(app):
    return {}
