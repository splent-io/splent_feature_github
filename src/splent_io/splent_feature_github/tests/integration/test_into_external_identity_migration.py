"""github0002 against the test database, up and down.

Each test puts back the github table the first revision created, fills it
and external_identity the way the earlier versions of this feature did, and
runs the migration's upgrade and downgrade on them the way Alembic does.
The tables go back to what the models say when the test ends.
"""

import importlib.util
from datetime import datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from splent_framework.db import db
from splent_framework.fixtures.fixtures import _reset_db

from splent_io.splent_feature_auth.repositories import UserRepository
from splent_io.splent_feature_profile.repositories import UserProfileRepository

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
EARLY = datetime(2023, 3, 1, 9, 0, 0)
LATE = datetime(2025, 3, 1, 9, 0, 0)


def _load(filename):
    spec = importlib.util.spec_from_file_location(
        f"{filename[:-3]}_under_test", VERSIONS / filename
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FIRST = _load("7ace6050fb3f_splent_feature_github.py")
MIGRATION = _load("github0002_into_external_identity.py")


def _run(module, step):
    # The ORM session lets go of the tables first, or MariaDB makes the
    # DDL wait for it.
    db.session.remove()
    with db.engine.connect() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(module, step)()
        connection.commit()


def _has_github_table():
    return sa.inspect(db.engine).has_table("github")


def _select(sql):
    with db.engine.connect() as connection:
        return [tuple(row) for row in connection.execute(sa.text(sql))]


def _insert(table, **values):
    names = ", ".join(values)
    marks = ", ".join(f":{name}" for name in values)
    with db.engine.begin() as connection:
        connection.execute(
            sa.text(f"INSERT INTO {table} ({names}) VALUES ({marks})"), values
        )


def _legacy_row(profile_id, github_id, login, date=EARLY):
    _insert(
        "github",
        github_id=github_id,
        github_login=login,
        registration_date=date,
        profile_id=profile_id,
    )


def _identity(user_id, provider_id, username=None, date=LATE, provider="github"):
    _insert(
        "external_identity",
        user_id=user_id,
        provider=provider,
        provider_id=provider_id,
        provider_username=username,
        created_at=date,
    )


def _identities():
    return _select(
        "SELECT user_id, provider, provider_id, provider_username, created_at "
        "FROM external_identity ORDER BY id"
    )


def _drop_github_table():
    db.session.remove()
    with db.engine.begin() as connection:
        connection.execute(sa.text("DROP TABLE IF EXISTS github"))


@pytest.fixture
def legacy(test_app):
    """The github table back, and two accounts with profiles: Grace and
    Linus. Yields {name: (user id, profile id)}."""
    with test_app.app_context():
        _reset_db()
        accounts = {}
        for name in ("grace", "linus"):
            user = UserRepository().create(
                email=f"{name}@example.com", password="secret-123456", active=True
            )
            profile = UserProfileRepository().create(
                user_id=user.id, name=name, surname="x"
            )
            accounts[name] = (user.id, profile.id)
        _drop_github_table()
        _run(FIRST, "upgrade")
        yield accounts
        _drop_github_table()
        _reset_db()


def test_every_github_row_ends_up_in_external_identity(legacy):
    (grace, grace_profile), (linus, linus_profile) = legacy["grace"], legacy["linus"]
    # Only the github row knows Grace's account.
    _legacy_row(grace_profile, 707070, "gracehopper", EARLY)
    # Linus has both, the identity without its username and later.
    _legacy_row(linus_profile, 808080, "torvalds", EARLY)
    _identity(linus, "808080", username=None, date=LATE)

    _run(MIGRATION, "upgrade")

    assert not _has_github_table()
    assert sorted(_identities()) == sorted(
        [
            (grace, "github", "707070", "gracehopper", EARLY),
            (linus, "github", "808080", "torvalds", EARLY),
        ]
    )


def test_identities_of_other_providers_are_left_alone(legacy):
    (grace, grace_profile) = legacy["grace"]
    _legacy_row(grace_profile, 707070, "gracehopper")
    _identity(grace, "0000-0002-1825-0097", "0000-0002-1825-0097", provider="orcid")

    _run(MIGRATION, "upgrade")

    assert (grace, "orcid", "0000-0002-1825-0097", "0000-0002-1825-0097", LATE) in (
        _identities()
    )


def test_a_link_that_would_move_stops_the_upgrade_untouched(legacy):
    (grace, grace_profile), (linus, _profile) = legacy["grace"], legacy["linus"]
    _legacy_row(grace_profile, 707070, "gracehopper")
    _identity(linus, "707070", "gracehopper")
    before = _identities()

    with pytest.raises(MIGRATION.FoldRefused) as refusal:
        _run(MIGRATION, "upgrade")

    assert f"707070 is user {grace}'s here and user {linus}'s" in str(refusal.value)
    assert _has_github_table()
    assert _select("SELECT github_id FROM github") == [(707070,)]
    assert _identities() == before


def test_the_downgrade_puts_the_github_table_back_from_the_identities(legacy):
    grace_profile = legacy["grace"][1]
    linus, linus_profile = legacy["linus"]
    _legacy_row(grace_profile, 707070, "gracehopper", EARLY)
    _run(MIGRATION, "upgrade")
    # Linked after the upgrade, through external_identity alone, and one
    # linked before the login was kept, which the id stands in for.
    _identity(linus, "808080", username=None, date=LATE)

    _run(MIGRATION, "downgrade")

    assert _has_github_table()
    assert sorted(
        _select(
            "SELECT github_id, github_login, registration_date, profile_id FROM github"
        )
    ) == sorted(
        [
            (707070, "gracehopper", EARLY, grace_profile),
            (808080, "808080", LATE, linus_profile),
        ]
    )
    assert {row[2] for row in _identities()} == {"707070", "808080"}


def test_the_migration_runs_up_down_and_up_again(legacy):
    (grace, grace_profile) = legacy["grace"]
    _legacy_row(grace_profile, 707070, "gracehopper", EARLY)

    _run(MIGRATION, "upgrade")
    _run(MIGRATION, "downgrade")
    _run(MIGRATION, "upgrade")

    assert not _has_github_table()
    assert _identities() == [(grace, "github", "707070", "gracehopper", EARLY)]
