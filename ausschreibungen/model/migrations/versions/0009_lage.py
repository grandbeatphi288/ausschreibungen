"""Lage für die Umkreissuche (25.11.2026).

* ``bekanntmachung.breite``, ``laenge``: Mittelpunkt von PLZ oder Ort aus dem Ortsverzeichnis
  (GeoNames, ``ausschreibungen.geo``); ``ort_herkunft``: ``ausfuehrungsort`` oder ``auftraggeber``.
* Index über (breite, laenge) für die Vorauswahl im Rechteck um den Mittelpunkt.

Bestehende Zeilen füllt ``ausschreibungen geo`` nach dem Ausrollen; neue Zeilen setzt der Import.

Revision: 0009
Vorgänger: 0008
Erstellt: 2026-11-25
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as tabelle:
        tabelle.add_column(sa.Column("breite", sa.Float(), nullable=True))
        tabelle.add_column(sa.Column("laenge", sa.Float(), nullable=True))
        tabelle.add_column(sa.Column("ort_herkunft", sa.String(16), nullable=True))
    op.create_index("ix_bekanntmachung_breite_laenge", "bekanntmachung", ["breite", "laenge"])


def downgrade() -> None:
    op.drop_index("ix_bekanntmachung_breite_laenge", table_name="bekanntmachung")
    with op.batch_alter_table("bekanntmachung") as tabelle:
        tabelle.drop_column("ort_herkunft")
        tabelle.drop_column("laenge")
        tabelle.drop_column("breite")
