"""add owner_id to tasks

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-15 00:00:00.000000

Cada tarefa passa a registrar quem pediu o resumo, para o histórico e as
estatísticas mostrarem só as tarefas da própria pessoa. Tarefas antigas
ficam com owner_id nulo e só aparecem para o admin.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # batch mode para compatibilidade com SQLite
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.add_column(sa.Column("owner_id", sa.String(64), nullable=True))
        batch_op.create_index("ix_tasks_owner_id", ["owner_id"])


def downgrade() -> None:
    with op.batch_alter_table("tasks") as batch_op:
        batch_op.drop_index("ix_tasks_owner_id")
        batch_op.drop_column("owner_id")
