"""Integration checks against a real PostgreSQL database prepared with create_schema."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.db import Session, engine, session_dep
from app.main import BASE, app
from app.models import Application
from app.states import ApiError

client = TestClient(app)


def headers(role="seller", actor="QA"):
    return {"X-Role": role, "X-Actor": actor}


def payload(**updates):
    return {
        "seller_name": "Demo seller",
        "tax_id": "00" + f"{uuid4().int % 10**8:08d}",
        "email": "seller@example.test",
        "documents_confirmed": True,
        "claimed_monthly_turnover": "1000.25",
        "payout_account": "DEMO-27",
        **updates,
    }


def create(**updates):
    r = client.post(BASE, headers=headers(), json=payload(**updates))
    assert r.status_code == 201, r.text
    return r.json()


def call(item, action, role, **data):
    return client.post(f"{BASE}/{item}/actions/{action}", headers=headers(role), json=data)


def actions(item, role):
    r = client.get(f"{BASE}/{item}/actions", headers=headers(role))
    assert r.status_code == 200
    return r.json()


def history(item):
    r = client.get(f"{BASE}/{item}/history")
    assert r.status_code == 200
    return r.json()


def state(item):
    return client.get(f"{BASE}/{item}").json()["status"]


def advance(item, action, role, expected, **data):
    r = call(item, action, role, **data)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == expected
    return r.json()


def to_checks():
    item = create()["id"]
    advance(item, "submit", "seller", "moderation")
    advance(item, "start_checks", "moderator", "checks")
    return item


def is_error(r, status, code=None):
    assert r.status_code == status, r.text
    body = r.json()
    assert set(body) == {"error", "detail"}
    assert isinstance(body["detail"], str) and body["detail"]
    assert isinstance(body["error"], str) and body["error"]
    if code:
        assert body["error"] == code


def test_health_uses_real_db():
    assert client.get("/health").json() == {"status": "ok", "db": "ok"}
    with engine.connect() as conn:
        assert 160000 <= int(conn.scalar(text("SHOW server_version_num"))) < 170000


def test_health_database_down(monkeypatch):
    class Down:
        def execute(self, *_):
            raise OperationalError("SELECT 1", {}, OSError("Unreachable"))

    monkeypatch.setitem(app.dependency_overrides, session_dep, lambda: Down())
    is_error(client.get("/health"), 503, "database_unavailable")


def test_create_and_fetch_records_creation_history():
    obj = create()
    assert obj["status"] == "draft" and obj["number"].startswith("SA-")
    assert obj["security_result"] is None and obj["finance_result"] is None
    assert obj["created_at"] and obj["updated_at"]
    assert client.get(f"{BASE}/{obj['id']}").json() == obj
    [event] = history(obj["id"])
    assert (event["action"], event["from_status"], event["to_status"],
            event["actor_role"], event["actor"]) == ("create", None, "draft", "seller", "QA")


def test_only_seller_creates():
    is_error(client.post(BASE, headers=headers("finance"), json=payload()), 403)


def test_list_existing_action_ignores_business_guard():
    obj = create(documents_confirmed=False)
    assert "submit" in actions(obj["id"], "seller")
    assert actions(obj["id"], "finance") == []
    is_error(call(obj["id"], "submit", "seller"), 422, "condition_failed")
    assert len(history(obj["id"])) == 1


def test_errors_have_distinct_codes():
    item = create()["id"]
    is_error(call(item, "submit", "finance"), 403, "role_forbidden")
    is_error(call(item, "start_checks", "moderator"), 409, "action_unavailable")
    is_error(call(str(uuid4()), "submit", "seller"), 404, "not_found")
    is_error(call(item, "submit", "other"), 403)
    is_error(client.post(BASE, headers={"X-Role": "seller"}, json=payload()), 422)
    is_error(client.get(f"{BASE}/not-a-uuid"), 422)
    is_error(client.get("/unmapped"), 404)


def test_revision_resubmission_and_start_guard():
    item = create(claimed_monthly_turnover="0.00", payout_account=None)["id"]
    advance(item, "submit", "seller", "moderation")
    is_error(call(item, "start_checks", "moderator"), 422)
    updated = advance(item, "request_revision", "moderator", "draft")
    assert updated["documents_confirmed"] is False and updated["revision_pending"] is True
    is_error(call(item, "submit", "seller"), 422)
    advance(item, "update_details", "seller", "draft", documents_confirmed=True,
            claimed_monthly_turnover="100.00", payout_account="DEMO NEW")
    advance(item, "submit", "seller", "moderation")
    advance(item, "start_checks", "moderator", "checks")
    assert [e["action"] for e in history(item)] == [
        "create", "submit", "request_revision", "update_details", "submit", "start_checks",
    ]


def test_start_checks_rejects_zero_turnover_with_account():
    item = create(claimed_monthly_turnover="0.00", payout_account="DEMO-27")["id"]
    advance(item, "submit", "seller", "moderation")
    is_error(call(item, "start_checks", "moderator"), 422, "condition_failed")
    assert state(item) == "moderation"
    assert [event["action"] for event in history(item)] == ["create", "submit"]


@pytest.mark.parametrize(("security", "finance", "first"),
                         list(product(("passed", "failed"), ("passed", "failed"), ("security", "finance"))))
def test_parallel_join_in_both_orders(security, finance, first):
    item = to_checks()
    values = {"security": security, "finance": finance}
    second = "finance" if first == "security" else "security"
    for role, expected in [(first, "checks"), (second, "approved" if security == finance == "passed" else "rejected")]:
        result = advance(item, "record_" + role, role, expected, **{role + "_result": values[role]})
        assert result[role + "_result"] == values[role]
    assert actions(item, "moderator") == [] and actions(item, "seller") == []
    events = history(item)
    assert [e["from_status"] for e in events[-2:]] == ["checks", "checks"]
    assert [e["to_status"] for e in events[-2:]] == ["checks", expected]


def test_simultaneous_branches_do_not_lose_an_update():
    item = to_checks()

    simultaneous_start = Barrier(2)

    def mark(role):
        with TestClient(app) as c:
            simultaneous_start.wait(timeout=10)
            r = c.post(f"{BASE}/{item}/actions/record_{role}", headers=headers(role),
                       json={role + "_result": "passed"})
        assert r.status_code == 200
        return r.json()["status"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert set(pool.map(mark, ["security", "finance"])) == {"checks", "approved"}
    assert state(item) == "approved"
    assert len(history(item)) == 5


def test_duplicate_parallel_result_refused_and_wrong_branch_fields_refused():
    item = to_checks()
    is_error(call(item, "record_security", "security", finance_result="passed"), 422)
    advance(item, "record_security", "security", "checks", security_result="failed")
    assert "record_security" in actions(item, "security")  # structural, not guard-filtered
    is_error(call(item, "record_security", "security", security_result="passed"), 422)
    assert len(history(item)) == 4


def test_atomic_rollback_if_history_cannot_be_recorded():
    item = create()["id"]
    with patch("app.service.add_event", side_effect=ApiError(422, "test_failure", "Test injection.")):
        is_error(call(item, "submit", "seller"), 422)
    assert state(item) == "draft"
    assert len(history(item)) == 1


@pytest.mark.parametrize("final", ["cancelled", "rejected", "expired"])
def test_negative_outcomes_have_no_exits(final):
    item = create()["id"]
    advance(item, "submit", "seller", "moderation")
    if final == "rejected":
        advance(item, "reject", "moderator", final)
    elif final == "expired":
        advance(item, "request_revision", "moderator", "draft")
        advance(item, "expire", "system", final, comment="48 h elapsed in scenario")
    else:
        advance(item, "cancel", "seller", final)
    for role in ["seller", "moderator", "security", "finance", "system"]:
        assert not actions(item, role)
    is_error(call(item, "submit", "seller"), 409)


@pytest.mark.parametrize("prior", ["initial", "returned"])
def test_cancel_available_before_and_after_request_for_revision(prior):
    item = create()["id"]
    if prior == "returned":
        advance(item, "submit", "seller", "moderation")
        advance(item, "request_revision", "moderator", "draft")
    advance(item, "cancel", "seller", "cancelled")


def test_paging_and_filter_combinations():
    a = create()
    b = create(tax_id=a["tax_id"])
    c = create(tax_id=a["tax_id"])
    advance(a["id"], "cancel", "seller", "cancelled")
    advance(b["id"], "submit", "seller", "moderation")
    params = [("tax_id", a["tax_id"]), ("status", "draft"), ("status", "moderation")]
    page = client.get(BASE, params=[*params, ("limit", 1)]).json()
    assert page["total"] == 2 and [x["id"] for x in page["items"]] == [c["id"]]
    page2 = client.get(BASE, params=[*params, ("offset", 1)]).json()
    assert page2["total"] == 2 and [x["id"] for x in page2["items"]] == [b["id"]]
    empty = client.get(BASE, params=[*params, ("offset", 10)]).json()
    assert empty == {"items": [], "total": 2}
    exact = client.get(BASE, params={"tax_id": a["tax_id"], "created_from": b["created_at"],
                                     "created_to": b["created_at"]}).json()
    assert exact["total"] == 1 and exact["items"][0]["id"] == b["id"]
    for bad in [{"limit": 101}, {"status": "nonexistent"}, {"offset": -1},
                {"created_from": "2026-02-01T00:00:00Z", "created_to": "2026-01-01T00:00:00Z"}]:
        is_error(client.get(BASE, params=bad), 422)


@pytest.mark.parametrize("values", [{"claimed_monthly_turnover": "-1"}, {"tax_id": "ABC"},
                                    {"documents_confirmed": "false"}, {"status": "approved"}])
def test_bad_creation_payload(values):
    is_error(client.post(BASE, headers=headers(), json=payload(**values)), 422)


def test_extra_action_fields_and_null_are_not_silently_accepted():
    item = create()["id"]
    for values in [{}, {"claimed_monthly_turnover": None}, {"unrecognized": 2},
                   {"security_result": "passed"}, {"status": "approved"}]:
        is_error(call(item, "update_details", "seller", **values), 422)
    assert len(history(item)) == 1


def test_database_constraints_and_append_only_history():
    item = create()["id"]
    with Session() as db:
        with pytest.raises(IntegrityError), db.begin():
            db.execute(text("UPDATE seller_applications SET status='x' WHERE id=:i"), {"i": item})
        with pytest.raises(IntegrityError), db.begin():
            db.execute(text("UPDATE application_history SET actor='changed' WHERE application_id=:i"),
                           {"i": item})
        with pytest.raises(IntegrityError), db.begin():
            db.execute(text("DELETE FROM application_history WHERE application_id=:i"), {"i": item})
        assert db.scalar(select(Application.status).where(Application.id == item)) == "draft"
    assert history(item)[0]["actor"] == "QA"


@pytest.mark.parametrize(("field", "value"), [
    ("seller_name", "Bad\x00Seller"),
    ("payout_account", "Demo\x00Account"),
    ("email", "ab\x00cd@example.test"),
])
def test_unstorable_postgres_text_is_422(field, value):
    is_error(client.post(BASE, headers=headers(), json=payload(**{field: value})), 422, "invalid_data")


def test_unstorable_comment_does_not_change_history_or_state():
    item = create()["id"]
    is_error(call(item, "submit", "seller", comment="Bad\x00text"), 422, "invalid_data")
    assert state(item) == "draft" and len(history(item)) == 1


def test_unstorable_actor_is_rejected_before_creation():
    is_error(client.post(BASE, headers=headers(actor="A\x00B"), json=payload()), 422, "invalid_data")


def test_initial_draft_cannot_expire_and_returns_do_not_create_new_applications():
    item = create()["id"]
    assert "expire" in actions(item, "system")  # Listing is independent of business guards.
    is_error(call(item, "expire", "system"), 422, "condition_failed")
    for _ in range(2):
        submitted = advance(item, "submit", "seller", "moderation")
        assert not submitted["revision_pending"]
        returned = advance(item, "request_revision", "moderator", "draft")
        assert returned["id"] == item and returned["revision_pending"] and not returned["documents_confirmed"]
        assert advance(item, "update_details", "seller", "draft", documents_confirmed=True)["revision_pending"]
    assert not advance(item, "expire", "system", "expired")["revision_pending"]
    assert [e["to_status"] for e in history(item)] == ["draft", "moderation", "draft", "draft",
                                                      "moderation", "draft", "draft", "expired"]


def test_rework_flag_cannot_be_set_by_seller():
    is_error(client.post(BASE, headers=headers(), json=payload(revision_pending=True)), 422)
    item = create()["id"]
    is_error(call(item, "update_details", "seller", revision_pending=True), 422)
    assert not client.get(f"{BASE}/{item}").json()["revision_pending"]


def test_database_rejects_truncate_of_history():
    item = create()["id"]
    with engine.connect() as conn:
        with pytest.raises(IntegrityError):
            conn.execute(text("TRUNCATE application_history"))
        conn.rollback()
    assert [row["action"] for row in history(item)] == ["create"]


def test_rejected_transition_leaves_dates_and_history_unchanged():
    original = create(documents_confirmed=False)
    before = history(original["id"])
    is_error(call(original["id"], "submit", "seller"), 422, "condition_failed")
    assert client.get(f"{BASE}/{original['id']}").json() == original
    assert history(original["id"]) == before


def test_history_preserves_who_returned_the_application():
    item = create()["id"]
    advance(item, "submit", "seller", "moderation")
    response = client.post(f"{BASE}/{item}/actions/request_revision",
                           headers=headers("moderator", "Marina"),
                           json={"comment": "No payout account in invoice"})
    assert response.status_code == 200 and response.json()["id"] == item
    last = history(item)[-1]
    assert (last["from_status"], last["to_status"], last["actor_role"], last["actor"], last["comment"]) == (
        "moderation", "draft", "moderator", "Marina", "No payout account in invoice")
