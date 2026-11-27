"""Mehrere Schlüssel je Dubletten-Gruppe und Verfahrensketten (Auswertung 27.11.2026,
docs/dubletten-und-verfahrensketten-2026-11-27.md):

* ``gruppenschluessel``: alle Schlüssel einer Gruppe (vorher nur einer in ``bekanntmachungsgruppe.schluessel``)
* ``verfahren`` und ``verfahrensschluessel``: Vorinformation → Ausschreibung → Vergabe
* ``bekanntmachung.verfahrenskennung`` (eForms BT-04), ``vorgaenger_bekanntmachungen`` (BT-125), ``verfahren_id``

Die neuen Spalten füllt ``reparse`` (eForms-Quellen), Gruppen und Verfahren baut danach
``ausschreibungen gruppen neu`` für den ganzen Bestand auf.

Revision: 0011
Vorgänger: 0010
Erstellt: 2026-11-27
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "gruppenschluessel",
        sa.Column("schluessel", sa.String(512), primary_key=True),
        sa.Column("art", sa.String(24), nullable=False),
        sa.Column("gruppe_id", sa.Integer(), sa.ForeignKey("bekanntmachungsgruppe.id", ondelete="CASCADE"), nullable=False),
    )
    op.create_index("ix_gruppenschluessel_gruppe_id", "gruppenschluessel", ["gruppe_id"])
    op.create_table(
        "verfahren",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("erstellt_am", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "verfahrensschluessel",
        sa.Column("schluessel", sa.String(512), primary_key=True),
        sa.Column("art", sa.String(24), nullable=False),
        sa.Column("verfahren_id", sa.Integer(), sa.ForeignKey("verfahren.id", ondelete="CASCADE"), nullable=False),
    )
    op.create_index("ix_verfahrensschluessel_verfahren_id", "verfahrensschluessel", ["verfahren_id"])
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.add_column(sa.Column("verfahrenskennung", sa.String(255), nullable=True))
        batch.add_column(sa.Column("vorgaenger_bekanntmachungen", JSON, nullable=True))
        batch.add_column(sa.Column("verfahren_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_bekanntmachung_verfahren", "verfahren", ["verfahren_id"], ["id"], ondelete="SET NULL")
        batch.create_index("ix_bekanntmachung_verfahren_id", ["verfahren_id"])
    # Bestehende Gruppen behalten ihren bisherigen Schlüssel, bis ``gruppen neu`` sie neu aufbaut
    op.execute("insert into gruppenschluessel (schluessel, art, gruppe_id) select schluessel, schluessel_art, id from bekanntmachungsgruppe")


def downgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.drop_index("ix_bekanntmachung_verfahren_id")
        batch.drop_constraint("fk_bekanntmachung_verfahren", type_="foreignkey")
        batch.drop_column("verfahren_id")
        batch.drop_column("vorgaenger_bekanntmachungen")
        batch.drop_column("verfahrenskennung")
    op.drop_table("verfahrensschluessel")
    op.drop_table("verfahren")
    op.drop_table("gruppenschluessel")
