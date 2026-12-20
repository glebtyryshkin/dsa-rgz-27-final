from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Numeric,
    Sequence,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

STATUSES = ("draft", "moderation", "checks", "approved", "rejected", "expired", "cancelled")
ROLES = ("seller", "moderator", "security", "finance", "system")
Sequence("seller_application_number_seq", metadata=Base.metadata)


class Application(Base):
    __tablename__ = "seller_applications"
    __table_args__ = (
        CheckConstraint(f"status IN {STATUSES!r}", name="application_status_valid"),
        CheckConstraint("NOT revision_pending OR status = 'draft'", name="revision_only_in_draft"),
        CheckConstraint("claimed_monthly_turnover >= 0", name="turnover_nonnegative"),
        CheckConstraint("security_result IN ('passed', 'failed')", name="security_result_valid"),
        CheckConstraint("finance_result IN ('passed', 'failed')", name="finance_result_valid"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    number: Mapped[str] = mapped_column(
        String(32), unique=True, server_default=text("'SA-' || nextval('seller_application_number_seq')::text"),
    )
    status: Mapped[str] = mapped_column(String(20), index=True, default="draft")
    revision_pending: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    seller_name: Mapped[str] = mapped_column(String(150))
    tax_id: Mapped[str] = mapped_column(String(12), index=True)
    email: Mapped[str] = mapped_column(String(254))
    claimed_monthly_turnover: Mapped[Decimal] = mapped_column(Numeric(16, 2))
    payout_account: Mapped[str | None] = mapped_column(String(80))
    documents_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    security_result: Mapped[str | None] = mapped_column(String(6))
    finance_result: Mapped[str | None] = mapped_column(String(6))


class History(Base):
    __tablename__ = "application_history"
    __table_args__ = (
        CheckConstraint(f"from_status IN {STATUSES!r}", name="history_from_valid"),
        CheckConstraint(f"to_status IN {STATUSES!r}", name="history_to_valid"),
        CheckConstraint(f"actor_role IN {ROLES!r}", name="history_role_valid"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    application_id: Mapped[UUID] = mapped_column(ForeignKey("seller_applications.id"), index=True)
    action: Mapped[str] = mapped_column(String(40))
    from_status: Mapped[str | None] = mapped_column(String(20))
    to_status: Mapped[str] = mapped_column(String(20))
    actor_role: Mapped[str] = mapped_column(String(20))
    actor: Mapped[str] = mapped_column(String(100))
    comment: Mapped[str | None] = mapped_column(Text)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.clock_timestamp())
