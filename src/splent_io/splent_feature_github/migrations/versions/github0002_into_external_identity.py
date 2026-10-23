"""Fold the github table into identities' external_identity.

Every linked GitHub account lived twice: as an external_identity row with
provider 'github', which signs people in, and as a github row keyed by
profile, which only get_github() read and nothing called. The two were
written side by side and could drift apart. external_identity is now the
only one, so each github row is carried over and the table goes.

A github row reaches its account through user_profile, and becomes the
identity whose provider_id is its numeric id as text and whose username is
its login. Carrying one over means:

- the account already has that GitHub account in external_identity: it
  stays, with the earlier of the two dates and the login as its username if
  it had none;
- the account has no GitHub identity yet: one is added.

Anything else would lose a link or give it to the wrong account, so the
migration stops before changing anything and names the rows: a github row
whose profile or account is gone, a GitHub account that external_identity
links to another account, or an account that external_identity already
links to another GitHub account.

The downgrade puts the table back with a row for every GitHub identity of
an account that has a profile, and leaves external_identity as it is.

Revision ID: github0002_into_external_identity
Revises: 7ace6050fb3f
"""

import sys

import sqlalchemy as sa
from alembic import op

revision = "github0002_into_external_identity"
down_revision = "7ace6050fb3f"
branch_labels = None
depends_on = None

PROVIDER = "github"


class FoldRefused(Exception):
    """Some github rows cannot be carried over without losing or moving a link.

    Deliberately not a RuntimeError. Flask-Migrate catches RuntimeError and
    sends it to a logger that Alembic's logging configuration disables, so
    splent db:upgrade would only report a generic failure.
    """


def plan(legacy, identities):
    """What carrying the github rows over takes.

    ``legacy`` holds (row id, GitHub id, login, date, user id or None) for
    every github row, and ``identities`` (identity id, user id, provider id,
    username, date) for every GitHub row of external_identity. Returns
    (inserts, updates, conflicts): the identities to add as dicts, the
    existing ones to touch as (identity id, values), and a line for every
    row that cannot be carried over.
    """
    by_id = {str(i[2]): i for i in identities}
    by_user = {i[1]: i for i in identities}
    inserts, updates, conflicts = [], [], []
    for row_id, github_id, login, date, user_id in legacy:
        provider_id = str(github_id)
        login = (login or "").strip() or None
        if user_id is None:
            conflicts.append(
                f"github row {row_id} ({provider_id}) belongs to no account"
            )
            continue
        linked = by_id.get(provider_id)
        if linked is not None:
            identity_id, linked_user, _id, username, created = linked
            if linked_user != user_id:
                conflicts.append(
                    f"github row {row_id}: {provider_id} is user {user_id}'s here "
                    f"and user {linked_user}'s in external_identity"
                )
                continue
            values = {}
            if not username and login:
                values["provider_username"] = login
            if date is not None and (created is None or date < created):
                values["created_at"] = date
            if values:
                updates.append((identity_id, values))
            continue
        other = by_user.get(user_id)
        if other is not None:
            conflicts.append(
                f"github row {row_id}: user {user_id} has {provider_id} here and "
                f"{other[2]} in external_identity"
            )
            continue
        inserts.append(
            {
                "user_id": user_id,
                "provider": PROVIDER,
                "provider_id": provider_id,
                "provider_username": login,
                "created_at": date,
            }
        )
        by_id[provider_id] = (None, user_id, provider_id, login, date)
        by_user[user_id] = by_id[provider_id]
    return inserts, updates, conflicts


def refusal(conflicts) -> str:
    return (
        "github0002 cannot fold the github table into external_identity without "
        "losing a link or giving it to another account:\n"
        + "\n".join(f"  {line}" for line in conflicts)
        + "\nFix these rows (delete the github row, or the external_identity row "
        "that is wrong) and run splent db:upgrade again. Nothing was changed."
    )


def _github():
    return sa.table(
        "github",
        sa.column("id", sa.Integer),
        sa.column("github_id", sa.Integer),
        sa.column("github_login", sa.String),
        sa.column("registration_date", sa.DateTime),
        sa.column("profile_id", sa.Integer),
    )


def _profiles():
    return sa.table(
        "user_profile", sa.column("id", sa.Integer), sa.column("user_id", sa.Integer)
    )


def _identities():
    return sa.table(
        "external_identity",
        sa.column("id", sa.Integer),
        sa.column("user_id", sa.Integer),
        sa.column("provider", sa.String),
        sa.column("provider_id", sa.String),
        sa.column("provider_username", sa.String),
        sa.column("created_at", sa.DateTime),
    )


def upgrade():
    connection = op.get_bind()
    if not sa.inspect(connection).has_table("github"):
        return
    github, profiles, identities = _github(), _profiles(), _identities()
    legacy = connection.execute(
        sa.select(
            github.c.id,
            github.c.github_id,
            github.c.github_login,
            github.c.registration_date,
            profiles.c.user_id,
        )
        .select_from(github.outerjoin(profiles, profiles.c.id == github.c.profile_id))
        .order_by(github.c.id)
    ).all()
    current = connection.execute(
        sa.select(
            identities.c.id,
            identities.c.user_id,
            identities.c.provider_id,
            identities.c.provider_username,
            identities.c.created_at,
        ).where(identities.c.provider == PROVIDER)
    ).all()
    inserts, updates, conflicts = plan(legacy, current)
    # Decided before anything is written: the table only goes once every
    # row has somewhere to go.
    if conflicts:
        message = refusal(conflicts)
        print(message, file=sys.stderr)
        raise FoldRefused(message)

    for identity_id, values in updates:
        connection.execute(
            identities.update().where(identities.c.id == identity_id).values(**values)
        )
    if inserts:
        connection.execute(identities.insert(), inserts)
    op.drop_table("github")
    if legacy:
        print(
            f"github0002: {len(legacy)} github row(s) folded into external_identity "
            f"({len(inserts)} added, {len(updates)} completed)."
        )


def downgrade():
    op.create_table(
        "github",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("github_id", sa.Integer(), nullable=False),
        sa.Column("github_login", sa.String(length=255), nullable=False),
        sa.Column("registration_date", sa.DateTime(), nullable=False),
        sa.Column("profile_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["profile_id"], ["user_profile.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("github_id"),
        sa.UniqueConstraint("profile_id"),
    )
    connection = op.get_bind()
    profiles, identities = _profiles(), _identities()
    rows = connection.execute(
        sa.select(
            identities.c.provider_id,
            identities.c.provider_username,
            identities.c.created_at,
            profiles.c.id,
        )
        .select_from(
            identities.join(profiles, profiles.c.user_id == identities.c.user_id)
        )
        .where(identities.c.provider == PROVIDER)
        .order_by(identities.c.id)
    ).all()
    # The github table keys GitHub's numeric id, and its login cannot be
    # empty: the id stands in for a login nobody recorded.
    restored = [
        {
            "github_id": int(provider_id),
            "github_login": (username or provider_id)[:255],
            "registration_date": created,
            "profile_id": profile_id,
        }
        for provider_id, username, created, profile_id in rows
        if provider_id and provider_id.isdigit()
    ]
    if restored:
        connection.execute(_github().insert(), restored)
    skipped = len(rows) - len(restored)
    if skipped:
        print(
            f"github0002 downgrade: {skipped} GitHub identit(ies) without a numeric "
            "id were left out of the github table; external_identity keeps them."
        )
