"""Suche (Phase 10, GOAL.md Abschnitt 10): Spalte ``rohdatei`` (Pfad der Rohdatei relativ zu
``raw/archive``, für die Ansicht der Rohdatei) und, nur unter PostgreSQL, der Suchindex.

Suchindex: berechnete Spalte ``suchvektor`` (tsvector, deutsches Wörterbuch) mit Gewichten
A Titel, B Leistungstext und Kurzbeschreibung, C Auftraggeber, Ort und Referenznummer, D Volltext
(die ersten 200.000 Zeichen; ein tsvector darf 1 MB nicht überschreiten), GIN-Index darauf;
Trigramm-Index (pg_trgm) auf ``titel`` für unscharfe Treffer; GIN-Index auf ``kategorien``.
Die Spalte ist nicht im SQLAlchemy-Modell, damit Import und Reparse sie nie schreiben; die
Suche (``web/suche.py``) liest sie über SQL. SQLite (Tests) bekommt nur ``rohdatei``.

Bestehende Zeilen: ``suchvektor`` berechnet PostgreSQL sofort; ``rohdatei`` füllt
``ausschreibungen rohdateien`` (oder ``reparse``).

Revision: 0006
Vorgänger: 0005
Erstellt: 2026-11-10
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

SUCHVEKTOR = """
    setweight(to_tsvector('german'::regconfig, coalesce(titel, '')), 'A')
    || setweight(to_tsvector('german'::regconfig, coalesce(leistungstext, '') || ' ' || coalesce(kurzbeschreibung, '')), 'B')
    || setweight(to_tsvector('german'::regconfig, coalesce(auftraggeber_name, '') || ' ' || coalesce(auftraggeber_ort, '')
                 || ' ' || coalesce(auftraggeber_plz, '') || ' ' || coalesce(referenznummer, '')), 'C')
    || setweight(to_tsvector('german'::regconfig, left(coalesce(volltext, ''), 200000)), 'D')
"""


def upgrade() -> None:
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.add_column(sa.Column("rohdatei", sa.String(512), nullable=True))
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(f"ALTER TABLE bekanntmachung ADD COLUMN suchvektor tsvector GENERATED ALWAYS AS ({SUCHVEKTOR}) STORED")
    op.execute("CREATE INDEX ix_bekanntmachung_suchvektor ON bekanntmachung USING gin (suchvektor)")
    op.execute("CREATE INDEX ix_bekanntmachung_titel_trgm ON bekanntmachung USING gin (titel gin_trgm_ops)")
    op.execute("CREATE INDEX ix_bekanntmachung_kategorien ON bekanntmachung USING gin (kategorien)")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_bekanntmachung_kategorien")
        op.execute("DROP INDEX IF EXISTS ix_bekanntmachung_titel_trgm")
        op.execute("DROP INDEX IF EXISTS ix_bekanntmachung_suchvektor")
        op.execute("ALTER TABLE bekanntmachung DROP COLUMN IF EXISTS suchvektor")
    with op.batch_alter_table("bekanntmachung") as batch:
        batch.drop_column("rohdatei")
