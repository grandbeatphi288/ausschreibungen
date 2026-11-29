"""Getrennte Felder für Eingang und Veröffentlichung (28.11.2026): ``eingang_am`` (erster Abruf der Bekanntmachung bei
uns) und ``veroeffentlicht_herkunft`` (seite, liste, abruftag), siehe ``ausschreibungen.importer.datum``. Die Migration
legt nur die Spalten an; den Bestand füllt ``ausschreibungen datum``.

Revision: 0013
Vorgänger: 0012
Erstellt: 2026-11-28
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bekanntmachung", sa.Column("eingang_am", sa.DateTime(timezone=True), nullable=True))
    op.add_column("bekanntmachung", sa.Column("veroeffentlicht_herkunft", sa.String(16), nullable=True))
    op.create_index("ix_bekanntmachung_eingang_am", "bekanntmachung", ["eingang_am"])


def downgrade() -> None:
    op.drop_index("ix_bekanntmachung_eingang_am", table_name="bekanntmachung")
    op.drop_column("bekanntmachung", "veroeffentlicht_herkunft")
    op.drop_column("bekanntmachung", "eingang_am")
