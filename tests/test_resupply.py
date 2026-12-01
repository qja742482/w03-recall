import pytest

from app.cases import RECALL_AUTHORITY, approve_recall, open_case
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.resupply import build_plan, get_plan, record_production_reply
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
def case_with_tasks(conn):
    b, c, s = load_batches(), load_claims(), load_shipments()
    case_id = open_case(conn, judge_batch("B-02-2602-01", b, c, s))
    approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)
    create_followup_tasks(conn, case_id, s, c)
    return case_id


@pytest.fixture
def priority():
    return customer_priority(load_sales_shipments(), "PL-02")


def test_customer_priority_uses_product_family_revenue(priority):
    assert priority[:4] == ["C-101", "C-102", "C-103", "C-104"]


def test_build_plan_fills_in_priority_order():
    lines = build_plan({"A": 100, "B": 50, "C": 30}, 120, ["A", "B", "C"])
    assert [(l.customer_id, l.allocated_qty, l.shortfall_qty) for l in lines] == [
        ("A", 100, 0), ("B", 20, 30), ("C", 0, 30)
    ]


def test_build_plan_customers_without_history_go_last():
    lines = build_plan({"A": 10, "Z": 10, "B": 10}, 15, ["A"])
    assert [l.customer_id for l in lines] == ["A", "B", "Z"]


def test_build_plan_rejects_negative_supply():
    with pytest.raises(ValueError):
        build_plan({"A": 10}, -1, ["A"])


def test_full_supply_creates_no_schedule_tasks(conn, case_with_tasks, priority):
    r = record_production_reply(conn, case_with_tasks, 145860, priority)
    assert r["shortfall_total"] == 0
    types = [t["task_type"] for t in list_tasks(conn, case_with_tasks)]
    assert "납품 일정 조정" not in types


def test_limited_supply_shortfall_goes_to_lower_priority_customers(conn, case_with_tasks, priority):
    r = record_production_reply(conn, case_with_tasks, 100000, priority)
    plan = get_plan(conn, case_with_tasks)
    assert sum(p["allocated_qty"] for p in plan) == 100000
    assert r["shortfall_total"] == 145860 - 100000
    served = [p for p in plan if p["shortfall_qty"] == 0]
    short = [p for p in plan if p["shortfall_qty"] > 0]
    assert served and short
    assert max(p["priority_rank"] for p in served) < min(p["priority_rank"] for p in short)
    # 부족한 고객에게만 영업팀 일정 조정 작업이 생긴다
    adjust = [t for t in list_tasks(conn, case_with_tasks) if t["task_type"] == "납품 일정 조정"]
    assert {t["customer_id"] for t in adjust} == {p["customer_id"] for p in short}
    assert all(t["department"] == "영업팀" and t["status"] == "대기" for t in adjust)


def test_new_reply_replaces_plan_and_cancels_old_tasks(conn, case_with_tasks, priority):
    record_production_reply(conn, case_with_tasks, 100000, priority)
    r2 = record_production_reply(conn, case_with_tasks, 145860, priority)   # 생산팀이 증산 회신
    assert r2["version"] == 2 and r2["shortfall_total"] == 0
    assert {p["version"] for p in get_plan(conn, case_with_tasks)} == {2}
    adjust = [t for t in list_tasks(conn, case_with_tasks) if t["task_type"] == "납품 일정 조정"]
    assert adjust and all(t["status"] == "취소(계획 변경)" for t in adjust)


def test_c105_is_not_in_the_plan(conn, case_with_tasks, priority):
    # C-105는 출하 기록 확인 전이라 재공급 배분 대상이 아니다
    record_production_reply(conn, case_with_tasks, 100000, priority)
    assert "C-105" not in {p["customer_id"] for p in get_plan(conn, case_with_tasks)}


def test_requires_followup_tasks_first(conn):
    b, c, s = load_batches(), load_claims(), load_shipments()
    case_id = open_case(conn, judge_batch("B-02-2602-01", b, c, s))
    approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)
    with pytest.raises(ValueError):                  # 아직 영업팀 회수 안내 작업이 없다
        record_production_reply(conn, case_id, 1000, ["C-101"])