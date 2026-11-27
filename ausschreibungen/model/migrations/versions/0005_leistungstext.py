"""Spalten leistungstext und leistungstext_quelle auf bekanntmachung: die Beschreibung der
Leistung, getrennt vom übrigen Bekanntmachungstext (pdf, beschreibung; Entscheidung 10.11.2026, GOAL.md
Abschnitt 7). Bestehende Zeilen bleiben leer, bis ``reparse`` sie füllt.

Revision: 0005
Vorgänger: 0004
Erstellt: 2026-11-10
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.add_column(sa.Column("leistungstext", sa.Text(), nullable=True))
        batch.add_column(sa.Column("leistungstext_quelle", sa.String(16), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.drop_column("leistungstext_quelle")
        batch.drop_column("leistungstext")
