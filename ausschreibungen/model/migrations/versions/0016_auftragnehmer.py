"""Beauftragte Unternehmen (7.12.2026, Arbeitsplan Punkt 2): Spalte ``bekanntmachung.auftragnehmer`` (JSON-Liste wie
``Auftragnehmer`` im Modell). Gefüllt beim Import (eForms-Gewinner, beschriftete Angaben im Text) bzw. für den Bestand über
``ausschreibungen felder fuellen`` und den Neu-Import der eForms-Vergaben.

Revision: 0016
Vorgänger: 0015
Erstellt: 2026-12-07
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.add_column(sa.Column("auftragnehmer", sa.JSON().with_variant(postgresql.JSONB(), "postgresql"), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.drop_column("auftragnehmer")
