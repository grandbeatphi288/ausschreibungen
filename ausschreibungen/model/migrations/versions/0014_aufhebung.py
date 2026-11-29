"""Aufhebung (29.11.2026): ``aufhebung`` (``ganz``, ``teilweise``, NULL) und ``aufhebung_herkunft`` (quelle, eforms, titel, kopf,
text), siehe ``ausschreibungen.model.aufhebung``. Die Bekanntmachungsart bleibt unverändert. Den Bestand füllt
``ausschreibungen aufhebung --schreiben``.

Revision: 0014
Vorgänger: 0013
Erstellt: 2026-11-29
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bekanntmachung", sa.Column("aufhebung", sa.String(10), nullable=True))
    op.add_column("bekanntmachung", sa.Column("aufhebung_herkunft", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("bekanntmachung", "aufhebung_herkunft")
    op.drop_column("bekanntmachung", "aufhebung")
