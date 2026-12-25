"""staff email unique platform-wide (sign-in is email + password)

Revision ID: b3e7c1a94f52
Revises: d8f2a61c7b90
Create Date: 2026-08-17

Sign-in used to need tenant + email + password, because email was only unique
WITHIN a tenant. Making email unique platform-wide lets the server find the
account from the email alone and read the tenant off it — one less field for
the user, and one less field for them to get wrong.

The old composite UNIQUE(tenant_id, email) is implied by the new stricter
constraint, so dropping it is tidiness rather than correctness; on SQLite it
is left in place because batch mode cannot drop an unnamed constraint, and a
redundant weaker constraint breaks nothing.

If two tenants already share an email address this migration REFUSES to run
rather than picking a winner — resolve the collision by changing one of the
addresses first.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'b3e7c1a94f52'
down_revision: Union[str, Sequence[str], None] = 'd8f2a61c7b90'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    duplicates = bind.execute(sa.text(
        "SELECT email, COUNT(*) AS n FROM users GROUP BY email HAVING COUNT(*) > 1"
    )).fetchall()
    if duplicates:
        listed = ", ".join(f"{row[0]} ({row[1]} accounts)" for row in duplicates)
        raise RuntimeError(
            "Cannot make user email unique platform-wide — these addresses exist "
            f"in more than one tenant: {listed}. Change one address per collision, "
            "then re-run the migration."
        )

    if bind.dialect.name == "postgresql":
        # Auto-generated name from the unnamed UniqueConstraint in the initial
        # schema. IF EXISTS keeps this a no-op on a database that named it
        # differently — the redundant constraint is harmless if it survives.
        op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_tenant_id_email_key")

    with op.batch_alter_table("users") as batch:
        batch.create_unique_constraint("uq_users_email", ["email"])


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("uq_users_email", type_="unique")
    if op.get_bind().dialect.name == "postgresql":
        op.create_unique_constraint(
            "users_tenant_id_email_key", "users", ["tenant_id", "email"]
        )
