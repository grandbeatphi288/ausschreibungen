"""Index (quelle, inhalts_hash) auf bekanntmachung: Import und Reparse finden eine Rohdatei über
ihren Hash, auch wenn ihre Version beim Import umnummeriert wurde (Phase 6).

Revision: 0002
Vorgänger: 0001
Erstellt: 2026-11-09
"""
from __future__ import annotations

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_bekanntmachung_quelle_hash", "bekanntmachung", ["quelle", "inhalts_hash"])


def downgrade() -> None:
    op.drop_index("ix_bekanntmachung_quelle_hash", table_name="bekanntmachung")
