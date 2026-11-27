"""Fundstellen der Spiegel (12.11.2026).

* ``fundstelle``: eine Bekanntmachung, die eine Plattform listet, deren Rohdatei aber unter einer
  anderen Plattform derselben Spiegelgruppe liegt (``config.spiegel_von``). Eindeutig über
  (quelle, quell_id); das Notebook überträgt alle Fundstellen bei jeder Übergabe
  (``raw/incoming/_logs/fundstellen.jsonl``), die Warnungsprüfung übernimmt sie.

Revision: 0008
Vorgänger: 0007
Erstellt: 2026-11-12
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fundstelle",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("quelle", sa.String(63), nullable=False, comment="Plattform, die den Eintrag listet"),
        sa.Column("quell_id", sa.String(255), nullable=False),
        sa.Column("bekannt_bei", sa.String(63), nullable=False, comment="Plattform, unter der die Bekanntmachung geladen ist"),
        sa.Column("titel", sa.Text(), nullable=True),
        sa.Column("veroeffentlicht_am", sa.DateTime(timezone=True), nullable=True),
        sa.Column("erstmals_am", sa.DateTime(timezone=True), nullable=False),
        sa.Column("zuletzt_am", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("quelle", "quell_id", name="uq_fundstelle"),
    )
    op.create_index("ix_fundstelle_bekannt", "fundstelle", ["bekannt_bei", "quell_id"])


def downgrade() -> None:
    op.drop_index("ix_fundstelle_bekannt", table_name="fundstelle")
    op.drop_table("fundstelle")
