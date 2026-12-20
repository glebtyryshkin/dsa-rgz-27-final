from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException

from app import service
from app.db import session_dep
from app.models import ROLES
from app.schemas import (
    ActionData,
    ActorName,
    ApplicationOut,
    ApplicationPage,
    CreateApplication,
    ErrorBody,
    Health,
    HistoryOut,
    Status,
    TaxId,
)
from app.states import STATES, ApiError

BASE = "/api/v1/seller-applications"
app = FastAPI(title="Заявки продавцов", version="1.0", responses={
    s: {"model": ErrorBody} for s in (403, 404, 409, 422, 500, 503)
})
Db = Annotated[Session, Depends(session_dep)]
Actor = Annotated[ActorName, Header(alias="X-Actor")]


def error(status: int, code: str, detail: str):
    return JSONResponse({"error": code, "detail": detail}, status_code=status)


@app.exception_handler(ApiError)
async def workflow_error(_: Request, exc: ApiError):
    return error(exc.status, exc.code, exc.detail)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    parts = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
    return error(422, "invalid_data", "; ".join(parts))


@app.exception_handler(HTTPException)
async def http_error(_: Request, exc: HTTPException):
    return error(exc.status_code, "http_error", str(exc.detail))


@app.exception_handler(OperationalError)
async def db_error(_: Request, __: OperationalError):
    return error(503, "database_unavailable", "Нет соединения с PostgreSQL.")


@app.exception_handler(Exception)
async def server_error(_: Request, __: Exception):
    return error(500, "internal_error", "Внутренняя ошибка сервиса.")


def role_header(x_role: Annotated[str, Header(alias="X-Role")]):
    if x_role not in ROLES:
        raise ApiError(403, "role_forbidden", "Неизвестная роль.")
    return x_role


Role = Annotated[str, Depends(role_header)]


@app.get("/health", response_model=Health)
def health(db: Db):
    db.execute(text("SELECT 1")).scalar_one()
    return {"status": "ok", "db": "ok"}


@app.post(BASE, response_model=ApplicationOut, status_code=201)
def create(data: CreateApplication, role: Role, actor: Actor, db: Db):
    return service.create(db, data, role, actor)


@app.get(BASE, response_model=ApplicationPage)
def search(db: Db, status: Annotated[list[Status] | None, Query()] = None,
           created_from: datetime | None = None, created_to: datetime | None = None,
           tax_id: TaxId | None = None, limit: Annotated[int, Query(ge=1, le=100)] = 25,
           offset: Annotated[int, Query(ge=0)] = 0):
    return service.list_applications(db, status, created_from, created_to, tax_id, limit, offset)


@app.get(BASE + "/{application_id}", response_model=ApplicationOut)
def get(application_id: UUID, db: Db):
    return service.get_application(db, application_id)


@app.get(BASE + "/{application_id}/actions", response_model=list[str])
def actions(application_id: UUID, role: Role, db: Db):
    item = service.get_application(db, application_id)
    return STATES[item.status].actions_for(role)


@app.post(BASE + "/{application_id}/actions/{action}", response_model=ApplicationOut)
def act(application_id: UUID, action: str, data: ActionData, role: Role, actor: Actor, db: Db):
    return service.act(db, application_id, action, data, role, actor)


@app.get(BASE + "/{application_id}/history", response_model=list[HistoryOut])
def history(application_id: UUID, db: Db):
    return service.events(db, application_id)
