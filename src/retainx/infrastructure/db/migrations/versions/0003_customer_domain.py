"""Customer domain & import pipeline: customers, events, import jobs, profiles.

Adds the first business-data tables and, per ADR-0003, enables PostgreSQL
row-level security on all of them (isolation layer 3). Policies key on the
transaction-local ``app.current_org`` GUC set by ``UnitOfWork.bind_org()``.
``FORCE ROW LEVEL SECURITY`` makes the policy apply even to the table owner,
which is how the application connects. ``nullif(..., '')::uuid`` fails closed:
an unset GUC matches no rows.

Revision ID: 0003
Revises: 0002
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB, "postgresql")

# Business-data tables that receive RLS org-isolation policies.
_RLS_TABLES = (
    "customers",
    "transactions",
    "usage_events",
    "support_tickets",
    "payments",
    "nps_responses",
    "import_jobs",
    "data_profiles",
)

_ORG_PREDICATE = "org_id = nullif(current_setting('app.current_org', true), '')::uuid"


def _enum(name: str, *values: str, length: int = 20) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=length)


def _timestamps() -> tuple[sa.Column[datetime], sa.Column[datetime]]:
    return (
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )


def _org_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["org_id"], ["organizations.id"], name=f"fk_{table}_org_id_organizations"
    )


def _customer_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["customer_id"], ["customers.id"], name=f"fk_{table}_customer_id_customers"
    )


def upgrade() -> None:
    _create_customers()
    _create_transactions()
    _create_usage_events()
    _create_support_tickets()
    _create_payments()
    _create_nps_responses()
    _create_import_jobs()
    _create_data_profiles()
    _enable_rls()


def _create_customers() -> None:
    op.create_table(
        "customers",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("external_customer_id", sa.String(100), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("phone", sa.String(50), nullable=True),
        sa.Column("region", sa.String(100), nullable=True),
        sa.Column("country", sa.String(100), nullable=True),
        sa.Column("product", sa.String(150), nullable=True),
        sa.Column("plan", sa.String(100), nullable=True),
        sa.Column("signup_date", sa.Date(), nullable=True),
        sa.Column("mrr", sa.Numeric(14, 2), nullable=False),
        sa.Column("contract_end_date", sa.Date(), nullable=True),
        sa.Column(
            "status",
            _enum("customer_status", "active", "churned", "paused"),
            nullable=False,
        ),
        sa.Column("churned_at", sa.Date(), nullable=True),
        sa.Column("attributes", _JSON, nullable=False),
        *_timestamps(),
        _org_fk("customers"),
        sa.UniqueConstraint("org_id", "external_customer_id", name="uq_customers_org_external_id"),
    )
    op.create_index("ix_customers_org_id", "customers", ["org_id"])
    op.create_index("ix_customers_org_status", "customers", ["org_id", "status"])
    op.create_index("ix_customers_org_region", "customers", ["org_id", "region"])


def _create_transactions() -> None:
    op.create_table(
        "transactions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "type",
            _enum(
                "transaction_type",
                "purchase",
                "renewal",
                "upgrade",
                "downgrade",
                "refund",
            ),
            nullable=False,
        ),
        sa.Column("product", sa.String(150), nullable=True),
        *_timestamps(),
        _org_fk("transactions"),
        _customer_fk("transactions"),
    )
    op.create_index("ix_transactions_org_id", "transactions", ["org_id"])
    op.create_index(
        "ix_transactions_org_cust_time", "transactions", ["org_id", "customer_id", "occurred_at"]
    )


def _create_usage_events() -> None:
    op.create_table(
        "usage_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column("quantity", sa.Numeric(12, 2), nullable=False),
        *_timestamps(),
        _org_fk("usage_events"),
        _customer_fk("usage_events"),
    )
    op.create_index("ix_usage_events_org_id", "usage_events", ["org_id"])
    op.create_index(
        "ix_usage_events_org_cust_time", "usage_events", ["org_id", "customer_id", "occurred_at"]
    )


def _create_support_tickets() -> None:
    op.create_table(
        "support_tickets",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "severity",
            _enum("ticket_severity", "low", "medium", "high", "critical"),
            nullable=True,
        ),
        sa.Column("category", sa.String(100), nullable=True),
        sa.Column(
            "sentiment",
            _enum("sentiment", "positive", "neutral", "negative"),
            nullable=True,
        ),
        sa.Column("is_complaint", sa.Boolean(), nullable=False),
        *_timestamps(),
        _org_fk("support_tickets"),
        _customer_fk("support_tickets"),
    )
    op.create_index("ix_support_tickets_org_id", "support_tickets", ["org_id"])
    op.create_index(
        "ix_support_tickets_org_cust_time",
        "support_tickets",
        ["org_id", "customer_id", "opened_at"],
    )


def _create_payments() -> None:
    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("paid_date", sa.Date(), nullable=True),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column(
            "status",
            _enum("payment_status", "paid", "late", "failed", "pending"),
            nullable=False,
        ),
        *_timestamps(),
        _org_fk("payments"),
        _customer_fk("payments"),
    )
    op.create_index("ix_payments_org_id", "payments", ["org_id"])
    op.create_index("ix_payments_org_cust_due", "payments", ["org_id", "customer_id", "due_date"])


def _create_nps_responses() -> None:
    op.create_table(
        "nps_responses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("customer_id", sa.Uuid(), nullable=False),
        sa.Column("responded_at", sa.Date(), nullable=False),
        sa.Column("score", sa.SmallInteger(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        *_timestamps(),
        _org_fk("nps_responses"),
        _customer_fk("nps_responses"),
        sa.CheckConstraint("score BETWEEN 0 AND 10", name="score_range"),
    )
    op.create_index("ix_nps_responses_org_id", "nps_responses", ["org_id"])
    op.create_index(
        "ix_nps_responses_org_cust_time",
        "nps_responses",
        ["org_id", "customer_id", "responded_at"],
    )


def _create_import_jobs() -> None:
    op.create_table(
        "import_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "entity_type",
            _enum(
                "import_entity_type",
                "customers",
                "transactions",
                "usage",
                "tickets",
                "payments",
                "nps",
                length=30,
            ),
            nullable=False,
        ),
        sa.Column("file_name", sa.String(300), nullable=False),
        sa.Column("file_hash", sa.String(64), nullable=False),
        sa.Column("stored_path", sa.String(500), nullable=False),
        sa.Column(
            "status",
            _enum(
                "import_job_status",
                "pending",
                "validating",
                "importing",
                "completed",
                "partially_completed",
                "failed",
                length=30,
            ),
            nullable=False,
        ),
        sa.Column("total_rows", sa.Integer(), nullable=True),
        sa.Column("valid_rows", sa.Integer(), nullable=True),
        sa.Column("invalid_rows", sa.Integer(), nullable=True),
        sa.Column("column_mapping", _JSON, nullable=False),
        sa.Column("error_report_path", sa.String(500), nullable=True),
        sa.Column("message", sa.String(500), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        *_timestamps(),
        _org_fk("import_jobs"),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name="fk_import_jobs_created_by_users"
        ),
    )
    op.create_index("ix_import_jobs_org_id", "import_jobs", ["org_id"])
    op.create_index("ix_import_jobs_org_created", "import_jobs", ["org_id", "created_at"])


def _create_data_profiles() -> None:
    op.create_table(
        "data_profiles",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("import_job_id", sa.Uuid(), nullable=False),
        sa.Column("profile", _JSON, nullable=False),
        *_timestamps(),
        _org_fk("data_profiles"),
        sa.ForeignKeyConstraint(
            ["import_job_id"],
            ["import_jobs.id"],
            name="fk_data_profiles_import_job_id_import_jobs",
        ),
    )
    op.create_index("ix_data_profiles_org_id", "data_profiles", ["org_id"])


def _enable_rls() -> None:
    for table in _RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY org_isolation ON {table} "
            f"USING ({_ORG_PREDICATE}) WITH CHECK ({_ORG_PREDICATE})"
        )


def downgrade() -> None:
    for table in _RLS_TABLES:
        op.execute(f"DROP POLICY IF EXISTS org_isolation ON {table}")
    op.drop_table("data_profiles")
    op.drop_table("import_jobs")
    op.drop_table("nps_responses")
    op.drop_table("payments")
    op.drop_table("support_tickets")
    op.drop_table("usage_events")
    op.drop_table("transactions")
    op.drop_table("customers")
