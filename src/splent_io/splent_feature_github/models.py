from datetime import datetime

import pytz
from splent_framework.db import db


class Github(db.Model):
    """The GitHub account on a user's profile.

    The table keeps the name and columns of the application this feature was
    ported from, so an existing database carries over as is.
    """

    id = db.Column(db.Integer, primary_key=True)
    github_id = db.Column(db.Integer, unique=True, nullable=False)
    github_login = db.Column(db.String(255), nullable=False)
    registration_date = db.Column(
        db.DateTime, nullable=False, default=lambda: datetime.now(pytz.utc)
    )
    profile_id = db.Column(db.Integer, db.ForeignKey("user_profile.id"), unique=True)

    def __repr__(self):
        return f"Github<{self.github_login}>"


class UserProfileGithubMixin:
    """profile.get_github(), applied to profile's UserProfile."""

    def get_github(self):
        record = Github.query.filter_by(profile_id=self.id).first()
        return record.github_login if record else None
