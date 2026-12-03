"""init — the same schema as ../schema.sql, as an Alembic migration."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None


def upgrade():
    op.create_table(
        "accounts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("owner", sa.String(64), nullable=False),
        sa.Column("balance", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.CheckConstraint("balance >= 0", name="non_negative"),
    )
    op.create_table(
        "transfers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("target", sa.String(36), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("memo", sa.Text(), server_default="'n/a; none'"),
        sa.CheckConstraint("amount > 0", name="positive"),
    )
    op.create_index("transfers_source_idx", "transfers", ["source"])
    op.create_index("accounts_owner_uq", "accounts", ["owner"], unique=True)


def downgrade():
    op.drop_table("transfers")
    op.drop_table("accounts")
