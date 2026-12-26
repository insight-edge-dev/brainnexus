"""Mission 45 lane BRAIN (sandbox, pre-T00). Facts that arise in the system and were never kept. Additive.

* ``memory_items``: ``confidence`` (low, medium, high) with ``confidence_reason``, ``expires_at`` and ``retention_rule``.
  A person states them when adding an entry; nothing is filled in for older rows. An entry past its end date is no longer
  used (``memory.brand_memory``), and stays readable as history.
* ``brain_execution_events.kind`` also accepts ``step_leased``: a worker holds the step and has not started it yet.
* ``usage_records.provider_account_ref``: the account at the provider an order was placed with, as a reference, never a key.

Downgrade: the columns are dropped; the earlier list of kinds binds new rows only (append-only table).

Revision ID: 0066_recorded_facts
Revises: 0064_youtube_release
"""

from alembic import op

revision = "0066_recorded_facts"
down_revision = "0064_youtube_release"
branch_labels = None
depends_on = None

KINDS = "'transition','routing','policy','step','handoff','memory','approval','step_started'"
TABLE, NAME = "brain_execution_events", "brain_execution_events_kind_check"


def upgrade() -> None:
    op.execute("ALTER TABLE memory_items"
               " ADD COLUMN confidence text CHECK (confidence IN ('low','medium','high')),"
               " ADD COLUMN confidence_reason text CHECK (length(confidence_reason) BETWEEN 3 AND 500),"
               " ADD COLUMN expires_at timestamptz,"
               " ADD COLUMN retention_rule text CHECK (retention_rule IN ('until_replaced','until_end_date')),"
               " ADD CONSTRAINT memory_items_confidence_explained CHECK ((confidence IS NULL) = (confidence_reason IS NULL)),"
               " ADD CONSTRAINT memory_items_end_date_rule CHECK ((retention_rule = 'until_end_date') IS NOT TRUE"
               " OR expires_at IS NOT NULL)")
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT {NAME}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (kind IN ({KINDS},'step_leased'))")
    op.execute("ALTER TABLE usage_records ADD COLUMN provider_account_ref text"
               " CHECK (provider_account_ref ~ '^[A-Za-z0-9][A-Za-z0-9:._/-]{0,119}$')")


def downgrade() -> None:
    op.execute("ALTER TABLE usage_records DROP COLUMN provider_account_ref")
    op.execute(f"ALTER TABLE {TABLE} DROP CONSTRAINT {NAME}")
    op.execute(f"ALTER TABLE {TABLE} ADD CONSTRAINT {NAME} CHECK (kind IN ({KINDS})) NOT VALID")
    op.execute("ALTER TABLE memory_items DROP CONSTRAINT memory_items_end_date_rule,"
               " DROP CONSTRAINT memory_items_confidence_explained, DROP COLUMN retention_rule, DROP COLUMN expires_at,"
               " DROP COLUMN confidence_reason, DROP COLUMN confidence")
