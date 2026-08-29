"""retain the original uploaded catalog file for audit

Revision ID: c7a1e4f20b83
Revises: b3e7c1a94f52
Create Date: 2026-08-29

Catalog uploads were parsed and the bytes discarded, so only our normalised
reading of a supplier's file survived. That is exactly the wrong half to keep
when someone disputes a price: the answer to "what did they actually send us"
has to be the artefact, not our interpretation of it.

Three additive nullable columns on catalog_versions. Existing rows stay NULL
and read as "no source retained", which is honest -- those uploads really were
discarded and no backfill can invent them.

The bytes live in the storage seam (services/storage.py), not the database.
source_sha256 is what makes the retained file evidence rather than just a
copy: it proves the file was not swapped after the fact.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = 'c7a1e4f20b83'
down_revision: Union[str, Sequence[str], None] = 'b3e7c1a94f52'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("catalog_versions") as batch:
        batch.add_column(sa.Column("source_key", sa.String(300), nullable=True))
        batch.add_column(sa.Column("source_sha256", sa.String(64), nullable=True))
        batch.add_column(sa.Column("source_bytes", sa.Integer(), nullable=True))


def downgrade() -> None:
    # Dropping these forgets which stored objects belong to which version;
    # the files themselves are left in storage rather than deleted, because a
    # schema rollback is not a decision to destroy audit evidence.
    with op.batch_alter_table("catalog_versions") as batch:
        batch.drop_column("source_bytes")
        batch.drop_column("source_sha256")
        batch.drop_column("source_key")
