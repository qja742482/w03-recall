import pytest

from app.cases import (
    RECALL_AUTHORITY,
    STATUS_PENDING,
    approve_recall,
    get_audit,
    get_case,
    open_case,
)
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.lots import CLASS_RECALL, CLASS_WATCH, apply_lot_trace, list_watch, trace_lot
from app.rules import judge_batch
from app.tasks import list_tasks


@pytest.fixture
def conn():
    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()


def _data():
    return load_batches(), load_claims(), load_shipments()


def _approved_case(conn, batch_id):
    b, c, s = _data()
    case_id = open_case(conn, judge_batch(batch_id, b, c, s))
    approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)
    return case_id


def test_trace_finds_three_siblings_on_shared_lot():
    b, c, s = _data()
    sibs = {x.batch_id: x for x in trace_lot("B-02-2602-01", b, c, s)}
    assert set(sibs) == {"B-02-2602-02", "B-02-2602-03", "B-02-2603-01"}
    assert sibs["B-02-2603-01"].classification == CLASS_RECALL
    assert sibs["B-02-2602-02"].classification == CLASS_WATCH
    assert sibs["B-02-2602-03"].classification == CLASS_WATCH
    assert sibs["B-02-2602-02"].shared_lots == ("LOT-B-2602-P",)


def test_apply_trace_opens_case_for_other_recall_batch_and_watches_the_rest(conn):
    b, c, s = _data()
    case_id = _approved_case(conn, "B-02-2602-01")
    result = apply_lot_trace(conn, case_id, b, c, s)

    assert [x[0] for x in result["recall_cases"]] == ["B-02-2603-01"]
    other_case_id = result["recall_cases"][0][1]
    assert other_case_id != case_id
    assert get_case(conn, other_case_id)["status"] == STATUS_PENDING   # 위원회 의결 대기

    assert set(result["watch"]) == {"B-02-2602-02", "B-02-2602-03"}
    watch = list_watch(conn)
    assert {w["batch_id"] for w in watch} == {"B-02-2602-02", "B-02-2602-03"}
    assert all(w["status"] == "모니터링" and w["origin"] == "가정" for w in watch)


def test_quality_tasks_are_created(conn):
    b, c, s = _data()
    case_id = _approved_case(conn, "B-02-2602-01")
    apply_lot_trace(conn, case_id, b, c, s)
    tasks = [t for t in list_tasks(conn, case_id) if t["task_type"] == "로트 추적"]
    assert len(tasks) == 3
    assert {t["department"] for t in tasks} == {"품질팀"}


def test_requires_approved_case(conn):
    b, c, s = _data()
    case_id = open_case(conn, judge_batch("B-02-2602-01", b, c, s))   # 아직 승인 대기
    with pytest.raises(ValueError):
        apply_lot_trace(conn, case_id, b, c, s)


def test_cannot_apply_twice(conn):
    b, c, s = _data()
    case_id = _approved_case(conn, "B-02-2602-01")
    apply_lot_trace(conn, case_id, b, c, s)
    with pytest.raises(ValueError):
        apply_lot_trace(conn, case_id, b, c, s)
    assert "로트 추적" in [r["event"] for r in get_audit(conn, case_id)]


def test_trace_from_other_recall_batch_reuses_existing_case(conn):
    b, c, s = _data()
    first = _approved_case(conn, "B-02-2602-01")
    second = _approved_case(conn, "B-02-2603-01")
    result = apply_lot_trace(conn, second, b, c, s)
    # B-02-2602-01 은 이미 케이스가 있으므로 새로 만들지 않고 기존 케이스를 가리킨다
    assert result["recall_cases"] == [("B-02-2602-01", first)]