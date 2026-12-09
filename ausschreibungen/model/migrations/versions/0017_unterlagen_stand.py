"""Abholstand der Vergabeunterlagen (9.12.2026, Wunsch des Nutzers vom 08.12.): Tabelle ``unterlagen_stand``, je Verfahren
(Familie, Schlüssel) der letzte Versuch des Unterlagen-Laufs mit Ergebnis und Grund. Der Lauf auf dem Notebook überträgt seinen
Stand bei jeder Übergabe ganz (``_stand.jsonl``), ``ausschreibungen unterlagen eintragen`` ersetzt die Tabelle.

Revision: 0017
Vorgänger: 0016
Erstellt: 2026-12-09
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "unterlagen_stand",
        sa.Column("familie", sa.String(8), primary_key=True),
        sa.Column("schluessel", sa.String(255), primary_key=True),
        sa.Column("quelle", sa.String(63), nullable=False),
        sa.Column("quell_id", sa.String(255), nullable=False),
        sa.Column("zustand", sa.String(20), nullable=False),
        sa.Column("hinweis", sa.Text(), nullable=True),
        sa.Column("versucht_am", sa.DateTime(timezone=True), nullable=True),
        sa.Column("versuche", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_unterlagen_stand_quell_id", "unterlagen_stand", ["quell_id"])


def downgrade() -> None:
    op.drop_index("ix_unterlagen_stand_quell_id", table_name="unterlagen_stand")
    op.drop_table("unterlagen_stand")
