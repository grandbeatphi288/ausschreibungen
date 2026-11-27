"""Dashboard (Phase 11, GOAL.md Abschnitt 11).

* ``laufprotokoll.herkunft`` / ``herkunft_id``: Läufe, die das Notebook übergibt (``raw/incoming/
  _logs/laeufe.jsonl``), mit Rechnername und Lauf-ID des Notebooks; eindeutig, damit ein erneut
  übergebener Lauf (z. B. erst „laeuft“, später „ok“) aktualisiert statt verdoppelt wird.
* ``warnung.bezugstag``, ``erwartet``, ``tatsaechlich``, ``grund``: Angaben jeder Warnung (Datum,
  erwarteter und tatsächlicher Wert, Auslösegrund); ``schluessel`` macht die Warnungsprüfung
  wiederholbar (dieselbe Warnung entsteht nur einmal).

Revision: 0007
Vorgänger: 0006
Erstellt: 2026-11-11
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("laufprotokoll") as batch:
        batch.add_column(sa.Column("herkunft", sa.String(63), nullable=True))
        batch.add_column(sa.Column("herkunft_id", sa.Integer(), nullable=True))
        batch.create_unique_constraint("uq_laufprotokoll_herkunft", ["herkunft", "herkunft_id"])
    with op.batch_alter_table("warnung") as batch:
        batch.add_column(sa.Column("bezugstag", sa.Date(), nullable=True))
        batch.add_column(sa.Column("erwartet", sa.String(64), nullable=True))
        batch.add_column(sa.Column("tatsaechlich", sa.String(64), nullable=True))
        batch.add_column(sa.Column("grund", sa.Text(), nullable=True))
        batch.add_column(sa.Column("schluessel", sa.String(255), nullable=True))
        batch.create_unique_constraint("uq_warnung_schluessel", ["schluessel"])


def downgrade() -> None:
    with op.batch_alter_table("warnung") as batch:
        batch.drop_constraint("uq_warnung_schluessel", type_="unique")
        for spalte in ("schluessel", "grund", "tatsaechlich", "erwartet", "bezugstag"):
            batch.drop_column(spalte)
    with op.batch_alter_table("laufprotokoll") as batch:
        batch.drop_constraint("uq_laufprotokoll_herkunft", type_="unique")
        batch.drop_column("herkunft_id")
        batch.drop_column("herkunft")
