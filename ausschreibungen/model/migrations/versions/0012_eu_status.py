"""EU-Status (28.11.2026): ``eu_status`` (EU-weit ja/nein, abgeleitet) und ``eu_status_herkunft``
(quelle, ted, ordnung, verfahren, text), siehe ``ausschreibungen.model.eu_status``. Die Angabe der Quelle
bleibt unverändert in ``eu``. Den Bestand füllt ``ausschreibungen eu-status --alle``.

Revision: 0012
Vorgänger: 0011
Erstellt: 2026-11-28
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bekanntmachung", sa.Column("eu_status", sa.Boolean(), nullable=True))
    op.add_column("bekanntmachung", sa.Column("eu_status_herkunft", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("bekanntmachung", "eu_status_herkunft")
    op.drop_column("bekanntmachung", "eu_status")
