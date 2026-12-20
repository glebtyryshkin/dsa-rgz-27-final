from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StrictBool, StringConstraints


def postgres_text(value: str) -> str:
    """Проверка строк для PostgreSQL."""
    if "\x00" in value:
        raise ValueError("Text must not contain U+0000.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("Text must be valid UTF-8.") from exc
    return value


PgText = AfterValidator(postgres_text)
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150), PgText]
ActorName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), PgText]
TaxId = Annotated[str, StringConstraints(pattern=r"^(?:[0-9]{10}|[0-9]{12})$")]
Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254,
                                         pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$"), PgText]
Turnover = Annotated[Decimal, Field(ge=0, max_digits=16, decimal_places=2, allow_inf_nan=False)]
Account = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80), PgText]
Comment = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000), PgText]
Result = Literal["passed", "failed"]
Status = Literal["draft", "moderation", "checks", "approved", "rejected", "expired", "cancelled"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreateApplication(Input):
    seller_name: Name
    tax_id: TaxId
    email: Email
    claimed_monthly_turnover: Turnover = Decimal("0.00")
    payout_account: Account | None = None
    documents_confirmed: StrictBool = False


class ActionData(Input):
    comment: Comment | None = None
    documents_confirmed: StrictBool | None = None
    claimed_monthly_turnover: Turnover | None = None
    payout_account: Account | None = None
    security_result: Result | None = None
    finance_result: Result | None = None


class ApplicationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    number: str
    status: Status
    revision_pending: bool
    created_at: datetime
    updated_at: datetime
    seller_name: str
    tax_id: str
    email: str
    claimed_monthly_turnover: Decimal
    payout_account: str | None
    documents_confirmed: bool
    security_result: Result | None
    finance_result: Result | None


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    application_id: UUID
    action: str
    from_status: Status | None
    to_status: Status
    actor_role: str
    actor: str
    comment: str | None
    occurred_at: datetime


class ApplicationPage(BaseModel):
    items: list[ApplicationOut]
    total: int


class Health(BaseModel):
    status: Literal["ok"]
    db: Literal["ok"]


class ErrorBody(BaseModel):
    error: str
    detail: str
