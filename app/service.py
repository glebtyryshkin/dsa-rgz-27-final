from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import Application, History
from app.schemas import ActionData, ApplicationOut, CreateApplication
from app.states import STATES, ApiError


def get_application(db: Session, item_id: UUID, *, lock=False) -> Application:
    stmt = select(Application).where(Application.id == item_id)
    row = db.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise ApiError(404, "not_found", "Заявка не найдена.")
    return row


def add_event(db, item, action, previous, role, actor, comment=None):
    db.add(History(application_id=item.id, action=action, from_status=previous,
                   to_status=item.status, actor_role=role, actor=actor, comment=comment))


def create(db: Session, data: CreateApplication, role: str, actor: str):
    if role != "seller":
        raise ApiError(403, "role_forbidden", "Только продавец может создать заявку.")
    with db.begin():
        item = Application(**data.model_dump())
        db.add(item)
        db.flush()
        add_event(db, item, "create", None, role, actor)
        return ApplicationOut.model_validate(item)


def act(db: Session, item_id: UUID, action: str, data: ActionData, role: str, actor: str):
    with db.begin():
        # Обе проверки могут прийти одновременно: вторая читает результат первой после блокировки.
        item = get_application(db, item_id, lock=True)
        previous = item.status
        changes = STATES[previous].changes(item, action, role, data)
        for field, value in changes.items():
            setattr(item, field, value)
        item.updated_at = db.scalar(select(func.clock_timestamp()))
        add_event(db, item, action, previous, role, actor, data.comment)
        db.flush()
        return ApplicationOut.model_validate(item)


def time_utc(t: datetime | None):
    return t.replace(tzinfo=UTC) if t and t.tzinfo is None else t


def list_applications(db, statuses, created_from, created_to, tax_id, limit, offset):
    since, until = time_utc(created_from), time_utc(created_to)
    if since and until and since > until:
        raise ApiError(422, "invalid_data", "Конец периода раньше начала.")
    filters = []
    if statuses:
        filters.append(Application.status.in_(statuses))
    if since:
        filters.append(Application.created_at >= since)
    if until:
        filters.append(Application.created_at <= until)
    if tax_id:
        filters.append(Application.tax_id == tax_id)
    # Общее число и записи страницы относятся к одному снимку данных.
    db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    total = db.scalar(select(func.count()).select_from(Application).where(*filters))
    rows = (select(Application).where(*filters)
            .order_by(Application.created_at.desc(), Application.id.desc())
            .limit(limit).offset(offset))
    return {"items": list(db.scalars(rows)), "total": total}


def events(db, item_id):
    get_application(db, item_id)
    query = select(History).where(History.application_id == item_id).order_by(History.id)
    return list(db.scalars(query))
