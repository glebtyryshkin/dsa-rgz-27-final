from collections.abc import Callable
from typing import ClassVar

from app.models import Application
from app.schemas import ActionData


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str):
        super().__init__(detail)
        self.status, self.code, self.detail = status, code, detail


def require(condition: bool, message: str):
    if not condition:
        raise ApiError(422, "condition_failed", message)


Fields = dict[str, object]
Rule = Callable[[Application, Fields], Fields]


def move(status, **changes) -> Rule:
    def apply(record, fields):
        require(not fields, "Для этого действия можно передать только комментарий.")
        return {"status": status, **changes}
    return apply


def edit_draft(record, fields):
    editable = {"documents_confirmed", "claimed_monthly_turnover", "payout_account"}
    require(bool(fields) and fields.keys() <= editable, "Укажите изменяемые поля заявки.")
    require(all(v is not None or k == "payout_account" for k, v in fields.items()),
            "Очистить можно только счёт для выплат.")
    return fields


def submit(record, fields):
    require(record.documents_confirmed, "Сначала подтвердите документы.")
    return move("moderation", revision_pending=False)(record, fields)


def expire(record, fields):
    require(record.revision_pending, "Срок задаётся только после возврата заявки.")
    return move("expired", revision_pending=False)(record, fields)


def start_checks(record, fields):
    require(record.claimed_monthly_turnover >= 0 and bool(record.payout_account),
            "Для проверок нужны ненулевой оборот и счёт для выплат.")
    return move("checks")(record, fields)


def record_result(own, other) -> Rule:
    def apply(record, fields):
        require(set(fields) == {own} and fields[own] in {"passed", "failed"},
                "Передайте свой результат: passed или failed.")
        require(getattr(record, own) is None, "Результат этой проверки уже записан.")
        other_result = getattr(record, other)
        if other_result is None:
            return {own: fields[own]}
        passed = fields[own] == other_result == "passed"
        return {own: fields[own], "status": "approved" if passed else "rejected"}
    return apply


class State:
    rules: ClassVar[dict[str, tuple[str, Rule]]] = {}

    def actions_for(self, role: str):
        return sorted(name for name, (owner, _) in self.rules.items() if owner == role)

    def changes(self, item: Application, action: str, role: str, data: ActionData) -> Fields:
        if action not in self.rules:
            raise ApiError(409, "action_unavailable", "Действие недоступно в текущем состоянии.")
        owner, apply = self.rules[action]
        if owner != role:
            raise ApiError(403, "role_forbidden", "Недостаточно прав для действия.")
        fields = data.model_dump(exclude_unset=True, exclude={"comment"})
        return apply(item, fields)


class Draft(State):
    rules = {
        "submit": ("seller", submit),
        "update_details": ("seller", edit_draft),
        "cancel": ("seller", move("cancelled", revision_pending=False)),
        "expire": ("system", expire),
    }


class Moderation(State):
    rules = {
        "request_revision": ("moderator", move("draft", revision_pending=True, documents_confirmed=False)),
        "start_checks": ("moderator", start_checks),
        "reject": ("moderator", move("rejected")),
        "cancel": ("seller", move("cancelled")),
    }


class Checks(State):
    rules = {
        "record_security": ("security", record_result("security_result", "finance_result")),
        "record_finance": ("finance", record_result("finance_result", "security_result")),
    }


class Approved(State):
    pass


class Rejected(State):
    pass


class Expired(State):
    pass


class Cancelled(State):
    pass


STATES = {
    "draft": Draft(), "moderation": Moderation(), "checks": Checks(), "approved": Approved(),
    "rejected": Rejected(), "expired": Expired(), "cancelled": Cancelled(),
}
