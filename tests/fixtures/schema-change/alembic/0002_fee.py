"""fee — the same change as ../0002_fee.sql, as an Alembic migration."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"


def upgrade():
    with op.batch_alter_table("transfers") as batch:
        batch.add_column(sa.Column("fee", sa.Numeric(12, 2), nullable=False, server_default="0"))
        batch.add_column(sa.Column("idempotency_key", sa.String(64)))
    op.create_index("transfers_idem_uq", "transfers", ["source", "idempotency_key"], unique=True)
    op.alter_column("transfers", "target", new_column_name="destination")
    op.alter_column("transfers", "amount", type_=sa.Numeric(14, 2))
    op.alter_column("accounts", "balance", server_default="10")
    op.alter_column("accounts", "owner", nullable=True)
    op.drop_index("accounts_owner_uq", table_name="accounts")
    op.drop_constraint("positive", "transfers", type_="check")
    op.create_check_constraint("no_self", "transfers", "source <> destination")
    op.execute("UPDATE transfers SET fee = 0")


def downgrade():
    pass
