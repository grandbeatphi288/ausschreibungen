"""Spalten volltext und volltext_quelle auf bekanntmachung: vollständiger, aufbereiteter
Bekanntmachungstext und seine Herkunft (seite, pdf, eforms; Entscheidung 10.11.2026, GOAL.md
Abschnitt 7). Bestehende Zeilen bleiben leer, bis ``reparse`` sie füllt.

Revision: 0004
Vorgänger: 0003
Erstellt: 2026-11-10
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.add_column(sa.Column("volltext", sa.Text(), nullable=True))
        batch.add_column(sa.Column("volltext_quelle", sa.String(8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.drop_column("volltext_quelle")
        batch.drop_column("volltext")
