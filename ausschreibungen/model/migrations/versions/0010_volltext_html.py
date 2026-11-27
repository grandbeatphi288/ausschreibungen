"""Spalte volltext_html auf bekanntmachung: Anzeigefassung des Bekanntmachungs-PDFs mit angekreuzten und
nicht angekreuzten Optionen, Formularwerten und Tabellen (``importer/pdf_struktur.py``, Datenprüfung
26.11.2026). Nur für Volltexte der Herkunft ``pdf``; bestehende Zeilen füllt ``reparse``.

Revision: 0010
Vorgänger: 0009
Erstellt: 2026-11-27
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.add_column(sa.Column("volltext_html", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.drop_column("volltext_html")
