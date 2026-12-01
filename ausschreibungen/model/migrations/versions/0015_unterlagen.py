"""Vergabeunterlagen (1.12.2026): Tabelle ``unterlagen``, eine Zeile je geladener Version; die Dateien liegen unter
``/srv/ausschreibungen/unterlagen``.

Revision: 0015
Vorgänger: 0014
Erstellt: 2026-12-01
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "unterlagen",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("familie", sa.String(8), nullable=False),
        sa.Column("schluessel", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("quelle", sa.String(63), nullable=False),
        sa.Column("quell_id", sa.String(255), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("abgerufen_am", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ordner", sa.String(255), nullable=False),
        sa.Column("bytes", sa.BigInteger(), nullable=False),
        sa.Column("dateien", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=False),
        sa.UniqueConstraint("familie", "schluessel", "version", name="uq_unterlagen"),
    )
    op.create_index("ix_unterlagen_quell_id", "unterlagen", ["quell_id"])


def downgrade() -> None:
    op.drop_index("ix_unterlagen_quell_id", table_name="unterlagen")
    op.drop_table("unterlagen")
