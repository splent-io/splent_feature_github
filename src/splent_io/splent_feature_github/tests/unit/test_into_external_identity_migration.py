"""The decisions of github0002, the migration that folds the github table
into identities' external_identity.

What it does to real tables is in
integration/test_into_external_identity_migration.py.
"""

import importlib.util
from datetime import datetime
from pathlib import Path

FEATURE = Path(__file__).resolve().parents[2]
MIGRATION = FEATURE / "migrations" / "versions" / "github0002_into_external_identity.py"

EARLY = datetime(2023, 1, 1)
LATE = datetime(2025, 1, 1)


def _load():
    spec = importlib.util.spec_from_file_location("github0002_under_test", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_follows_the_first_revision():
    m = _load()

    assert m.revision == "github0002_into_external_identity"
    assert m.down_revision == "7ace6050fb3f"


def test_a_row_without_an_identity_becomes_one_keyed_by_its_id_as_text():
    m = _load()

    inserts, updates, conflicts = m.plan([(1, 707070, " grace ", EARLY, 10)], [])

    assert inserts == [
        {
            "user_id": 10,
            "provider": "github",
            "provider_id": "707070",
            "provider_username": "grace",
            "created_at": EARLY,
        }
    ]
    assert updates == [] and conflicts == []


def test_a_row_already_an_identity_completes_it():
    m = _load()

    inserts, updates, conflicts = m.plan(
        [(1, 707070, "grace", EARLY, 10)], [(5, 10, "707070", None, LATE)]
    )

    assert inserts == [] and conflicts == []
    assert updates == [(5, {"provider_username": "grace", "created_at": EARLY})]


def test_an_identity_keeps_its_own_username():
    m = _load()

    _inserts, updates, _conflicts = m.plan(
        [(1, 707070, "old-login", LATE, 10)], [(5, 10, "707070", "new-login", EARLY)]
    )

    assert updates == []


def test_a_row_whose_account_is_gone_is_a_conflict():
    m = _load()

    _inserts, _updates, conflicts = m.plan([(3, 707070, "grace", EARLY, None)], [])

    assert conflicts == ["github row 3 (707070) belongs to no account"]


def test_a_github_account_linked_to_another_account_is_a_conflict():
    m = _load()

    _inserts, _updates, conflicts = m.plan(
        [(3, 707070, "grace", EARLY, 10)], [(5, 11, "707070", "grace", EARLY)]
    )

    assert conflicts == [
        "github row 3: 707070 is user 10's here and user 11's in external_identity"
    ]


def test_an_account_with_another_github_account_is_a_conflict():
    m = _load()

    _inserts, _updates, conflicts = m.plan(
        [(3, 707070, "grace", EARLY, 10)], [(5, 10, "808080", "other", EARLY)]
    )

    assert conflicts == [
        "github row 3: user 10 has 707070 here and 808080 in external_identity"
    ]


def test_the_refusal_is_not_a_runtime_error():
    # Flask-Migrate swallows RuntimeError into a logger that Alembic's
    # fileConfig disables, so splent db:upgrade would only print a generic line.
    m = _load()

    assert not issubclass(m.FoldRefused, RuntimeError)
    assert "Nothing was changed" in m.refusal(["github row 3: x"])
