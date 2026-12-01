import pytest

from app.cases import RECALL_AUTHORITY, approve_recall, get_audit, open_case
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.logistics import DONE_CONFIRMED, DONE_NO_SHIPMENT, record_logistics_reply
from app.resupply import get_plan, record_production_reply
from app.rules import judge_batch
from app.sales import customer_priority, load_sales_shipments
from app.tasks import create_followup_tasks, list_tasks


@pytest.fixture
def conn():
    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def case_id(conn):
    j = judge_batch("B-02-2602-01", load_batches(), load_claims(), load_shipments())
    cid = open_case(conn, j)
    approve_recall(conn, cid, "위원장(모의)", RECALL_AUTHORITY)
    create_followup_tasks(conn, cid, load_shipments(), load_claims())
    return cid


@pytest.fixture
def priority():
    return customer_priority(load_sales_shipments(), "PL-02")


def _sales_customers(conn, cid):
    return {t["customer_id"] for t in list_tasks(conn, cid)
            if t["department"] == "영업팀" and t["task_type"] == "회수 안내"}


def test_no_shipment_closes_task_and_adds_no_notice(conn, case_id):
    r = record_logistics_reply(conn, case_id, "C-105", shipped=False)
    assert r["result"] == "출하 없음"
    check = [t for t in list_tasks(conn, case_id) if t["department"] == "물류팀"][0]
    assert check["status"] == DONE_NO_SHIPMENT
    assert "C-105" not in _sales_customers(conn, case_id)
    assert "원본 불일치" in get_audit(conn, case_id)[-1]["detail"]


def test_shipment_confirmed_adds_sales_notice_marked_as_simulated(conn, case_id):
    record_logistics_reply(conn, case_id, "C-105", shipped=True, shipped_qty=8000)
    tasks = list_tasks(conn, case_id)
    notice = [t for t in tasks if t["department"] == "영업팀" and t["customer_id"] == "C-105"][0]
    assert notice["qty"] == 8000 and notice["origin"] == "모의"
    check = [t for t in tasks if t["department"] == "물류팀"][0]
    assert check["status"] == DONE_CONFIRMED
    prod = [t for t in tasks if t["department"] == "생산팀"][0]
    assert prod["qty"] == 145860 + 8000


def test_confirmed_shipment_replans_and_unfavorable_for_supply(conn, case_id, priority):
    record_production_reply(conn, case_id, 100000, priority)
    before = sum(p["shortfall_qty"] for p in get_plan(conn, case_id))
    r = record_logistics_reply(conn, case_id, "C-105", shipped=True, shipped_qty=8000,
                               priority_order=priority)
    assert r["replanned"]
    plan = get_plan(conn, case_id)
    assert plan[0]["version"] == 2
    assert sum(p["shortfall_qty"] for p in plan) == before + 8000   # 같은 공급량에 필요량만 늘어남
    assert "C-105" in {p["customer_id"] for p in plan}


def test_replan_requires_priority_when_plan_exists(conn, case_id, priority):
    record_production_reply(conn, case_id, 100000, priority)
    with pytest.raises(ValueError):
        record_logistics_reply(conn, case_id, "C-105", shipped=True, shipped_qty=8000)


def test_confirmed_needs_quantity(conn, case_id):
    with pytest.raises(ValueError):
        record_logistics_reply(conn, case_id, "C-105", shipped=True)


def test_cannot_reply_twice_or_for_other_customers(conn, case_id):
    record_logistics_reply(conn, case_id, "C-105", shipped=False)
    with pytest.raises(ValueError):
        record_logistics_reply(conn, case_id, "C-105", shipped=False)
    with pytest.raises(ValueError):
        record_logistics_reply(conn, case_id, "C-101", shipped=False)