"""marcas de leads

What the owner did with each lead: a mark (contacted / discarded), a short
note and when it was marked. Only adds nullable columns, so existing rows
stay as they are.

Revision ID: b7c3e1a2d4f5
Revises: 9445465d1c06
Create Date: 2026-12-13 16:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7c3e1a2d4f5"
down_revision: str | Sequence[str] | None = "9445465d1c06"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("leads") as t:
        t.add_column(sa.Column("marca", sa.String(length=20), nullable=True))
        t.add_column(sa.Column("nota", sa.Text(), nullable=True))
        t.add_column(sa.Column("marcado_en", sa.DateTime(timezone=True), nullable=True))
        t.create_index(t.f("ix_leads_marca"), ["marca"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("leads") as t:
        t.drop_index(t.f("ix_leads_marca"))
        t.drop_column("marcado_en")
        t.drop_column("nota")
        t.drop_column("marca")
