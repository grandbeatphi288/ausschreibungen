"""Grundschema: bekanntmachung, bekanntmachungsgruppe, laufprotokoll, warnung (Phase 2).

Revision: 0001
Vorgänger: keiner
Erstellt: 2026-11-08
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

JsonSpalte = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "bekanntmachungsgruppe",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("schluessel", sa.String(512), nullable=False),
        sa.Column("schluessel_art", sa.String(16), nullable=False),
        sa.Column("erstellt_am", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("schluessel", name="uq_bekanntmachungsgruppe_schluessel"),
    )

    op.create_table(
        "laufprotokoll",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("art", sa.String(16), nullable=False),
        sa.Column("quelle", sa.String(63), nullable=True),
        sa.Column("modus", sa.String(32), nullable=True),
        sa.Column("gestartet_am", sa.DateTime(timezone=True), nullable=False),
        sa.Column("beendet_am", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="laeuft"),
        sa.Column("verarbeitet", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("neu", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("geaendert", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("verknuepft", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fehler", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("details", JsonSpalte, nullable=True),
    )
    op.create_index("ix_laufprotokoll_art_quelle_start", "laufprotokoll", ["art", "quelle", "gestartet_am"])

    op.create_table(
        "bekanntmachung",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("quelle", sa.String(63), nullable=False),
        sa.Column("quell_id", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("quell_url", sa.Text(), nullable=False),
        sa.Column("abgerufen_am", sa.DateTime(timezone=True), nullable=False),
        sa.Column("inhalts_hash", sa.String(64), nullable=False),
        sa.Column("bekanntmachungsart", sa.String(32), nullable=False),
        sa.Column("titel", sa.Text(), nullable=False),
        sa.Column("auftraggeber_name", sa.Text(), nullable=False),
        sa.Column("sprache", sa.String(2), nullable=False),
        sa.Column("eu", sa.Boolean(), nullable=True),
        sa.Column("ted_nummer", sa.String(32), nullable=True),
        sa.Column("original_nr", sa.String(255), nullable=True),
        sa.Column("referenznummer", sa.String(255), nullable=True),
        sa.Column("eforms_notice_type", sa.String(32), nullable=True),
        sa.Column("auftraggeber_ort", sa.String(255), nullable=True),
        sa.Column("auftraggeber_plz", sa.String(16), nullable=True),
        sa.Column("verfahrensart", sa.String(255), nullable=True),
        sa.Column("verfahrensart_eforms", sa.String(16), nullable=True),
        sa.Column("vergabeordnung", sa.String(16), nullable=True),
        sa.Column("kurzbeschreibung", sa.Text(), nullable=True),
        sa.Column("langbeschreibung", sa.Text(), nullable=True),
        sa.Column("cpv_haupt", sa.String(10), nullable=True),
        sa.Column("cpv_codes", JsonSpalte, nullable=True),
        sa.Column("nuts_codes", JsonSpalte, nullable=True),
        sa.Column("ausfuehrungsorte", JsonSpalte, nullable=True),
        sa.Column("aufteilung_in_lose", sa.Boolean(), nullable=True),
        sa.Column("lose", JsonSpalte, nullable=True),
        sa.Column("ausfuehrungsbeginn", sa.Date(), nullable=True),
        sa.Column("ausfuehrungsende", sa.Date(), nullable=True),
        sa.Column("vergabeunterlagen_url", sa.Text(), nullable=True),
        sa.Column("angebotsfrist", sa.DateTime(timezone=True), nullable=True),
        sa.Column("bindefrist", sa.Date(), nullable=True),
        sa.Column("eroeffnungstermin", sa.DateTime(timezone=True), nullable=True),
        sa.Column("veroeffentlicht_am", sa.DateTime(timezone=True), nullable=True),
        sa.Column("auftragswert", sa.Float(), nullable=True),
        sa.Column("auftragsart", sa.String(16), nullable=False, server_default="unbekannt"),
        sa.Column("kategorien", JsonSpalte, nullable=True),
        sa.Column("bundesland", sa.String(2), nullable=True),
        sa.Column("land", sa.String(2), nullable=False, server_default="DE"),
        sa.Column("felder", JsonSpalte, nullable=False),
        sa.Column(
            "gruppe_id",
            sa.Integer(),
            sa.ForeignKey("bekanntmachungsgruppe.id", ondelete="SET NULL", name="fk_bekanntmachung_gruppe"),
            nullable=True,
        ),
        sa.Column("importiert_am", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("quelle", "quell_id", "version", name="uq_bekanntmachung_quelle_id_version"),
    )
    op.create_index("ix_bekanntmachung_quelle_quell_id", "bekanntmachung", ["quelle", "quell_id"])
    op.create_index("ix_bekanntmachung_angebotsfrist", "bekanntmachung", ["angebotsfrist"])
    op.create_index("ix_bekanntmachung_veroeffentlicht_am", "bekanntmachung", ["veroeffentlicht_am"])
    op.create_index("ix_bekanntmachung_referenznummer", "bekanntmachung", ["referenznummer"])
    op.create_index("ix_bekanntmachung_gruppe_id", "bekanntmachung", ["gruppe_id"])

    op.create_table(
        "warnung",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("erstellt_am", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stufe", sa.String(8), nullable=False),
        sa.Column("art", sa.String(32), nullable=False),
        sa.Column("quelle", sa.String(63), nullable=True),
        sa.Column("nachricht", sa.Text(), nullable=False),
        sa.Column(
            "lauf_id",
            sa.Integer(),
            sa.ForeignKey("laufprotokoll.id", ondelete="SET NULL", name="fk_warnung_lauf"),
            nullable=True,
        ),
        sa.Column("erledigt_am", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_warnung_offen", "warnung", ["erledigt_am", "stufe"])


def downgrade() -> None:
    op.drop_index("ix_warnung_offen", table_name="warnung")
    op.drop_table("warnung")
    for name in (
        "ix_bekanntmachung_gruppe_id",
        "ix_bekanntmachung_referenznummer",
        "ix_bekanntmachung_veroeffentlicht_am",
        "ix_bekanntmachung_angebotsfrist",
        "ix_bekanntmachung_quelle_quell_id",
    ):
        op.drop_index(name, table_name="bekanntmachung")
    op.drop_table("bekanntmachung")
    op.drop_index("ix_laufprotokoll_art_quelle_start", table_name="laufprotokoll")
    op.drop_table("laufprotokoll")
    op.drop_table("bekanntmachungsgruppe")
