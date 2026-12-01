import pytest

from app.cases import RECALL_AUTHORITY, approve_recall, get_audit, open_case
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.rules import judge_batch
from app.tasks import create_followup_tasks, list_tasks


@pytest.fixture
def conn():
    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()


def _approved_case(conn, batch_id):
    j = judge_batch(batch_id, load_batches(), load_claims(), load_shipments())
    case_id = open_case(conn, j)
    approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)
    return case_id


def _customers(tasks, department):
    return {t["customer_id"] for t in tasks if t["department"] == department}


def test_tasks_need_approved_case(conn):
    j = judge_batch("B-02-2602-01", load_batches(), load_claims(), load_shipments())
    case_id = open_case(conn, j)                     # 아직 승인 대기
    with pytest.raises(ValueError):
        create_followup_tasks(conn, case_id, load_shipments(), load_claims())


def test_sales_notices_go_to_shipped_customers_not_just_claimants(conn):
    case_id = _approved_case(conn, "B-02-2602-01")
    create_followup_tasks(conn, case_id, load_shipments(), load_claims())
    tasks = list_tasks(conn, case_id)
    # 출하받은 고객: C-101, 102, 103, 104 (C-103은 클레임이 없어도 안내 대상)
    assert _customers(tasks, "영업팀") == {"C-101", "C-102", "C-103", "C-104"}


def test_claim_without_shipment_record_becomes_logistics_check(conn):
    case_id = _approved_case(conn, "B-02-2602-01")
    create_followup_tasks(conn, case_id, load_shipments(), load_claims())
    tasks = list_tasks(conn, case_id)
    assert _customers(tasks, "물류팀") == {"C-105"}   # 클레임은 있는데 출하 기록 없음
    assert "C-105" not in _customers(tasks, "영업팀")  # 확인 전에는 안내 대상으로 확정하지 않음


def test_production_task_quantity_and_assumption_label(conn):
    case_id = _approved_case(conn, "B-02-2602-01")
    create_followup_tasks(conn, case_id, load_shipments(), load_claims())
    tasks = list_tasks(conn, case_id)
    prod = [t for t in tasks if t["department"] == "생산팀"]
    assert len(prod) == 1
    assert prod[0]["qty"] == 145860 and prod[0]["origin"] == "가정"
    sales_total = sum(t["qty"] for t in tasks if t["department"] == "영업팀")
    assert sales_total == 145860


def test_second_recall_batch(conn):
    case_id = _approved_case(conn, "B-02-2603-01")
    create_followup_tasks(conn, case_id, load_shipments(), load_claims())
    tasks = list_tasks(conn, case_id)
    assert _customers(tasks, "영업팀") == {"C-101", "C-102", "C-103", "C-104", "C-108"}
    assert _customers(tasks, "물류팀") == {"C-105"}
    assert [t["qty"] for t in tasks if t["department"] == "생산팀"] == [153793]


def test_cannot_create_tasks_twice_and_audit_is_written(conn):
    case_id = _approved_case(conn, "B-02-2602-01")
    create_followup_tasks(conn, case_id, load_shipments(), load_claims())
    with pytest.raises(ValueError):
        create_followup_tasks(conn, case_id, load_shipments(), load_claims())
    assert "후속 작업 생성" in [r["event"] for r in get_audit(conn, case_id)]