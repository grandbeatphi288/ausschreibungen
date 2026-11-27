"""Spalte teilnahmefrist (BT-1311) auf bekanntmachung: Frist für Teilnahmeanträge bei Verfahren
mit Teilnahmewettbewerb; die Kernfeld-Prüfung wertet sie neben der Angebotsfrist (Nacharbeit
Phase 7, Entscheidung 9.11.2026). Bestehende Zeilen bleiben leer, bis ``reparse`` sie füllt.

Revision: 0003
Vorgänger: 0002
Erstellt: 2026-11-09
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.add_column(sa.Column("teilnahmefrist", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.drop_column("teilnahmefrist")
