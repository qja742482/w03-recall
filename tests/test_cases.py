import pytest

from app.cases import (
    AS_OF_DATE,
    RECALL_AUTHORITY,
    STATUS_IN_RECALL,
    STATUS_INVESTIGATING,
    STATUS_PENDING,
    approve_recall,
    get_audit,
    get_case,
    open_case,
    reject_recall,
    resubmit,
)
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.rules import judge_batch


@pytest.fixture
def conn():
    c = connect(":memory:")     # 테스트마다 비어 있는 임시 DB
    init_db(c)
    yield c
    c.close()


@pytest.fixture
def recall_judgement():
    return judge_batch("B-02-2602-01", load_batches(), load_claims(), load_shipments())


def test_open_case_starts_pending(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement)
    case = get_case(conn, case_id)
    assert case["status"] == STATUS_PENDING
    assert case["batch_id"] == "B-02-2602-01"
    assert case["investigation_status"] == "조사 중"     # 원인 조사는 별도 트랙


def test_cannot_open_case_for_non_recall_batch(conn):
    below = judge_batch("B-02-2508-03", load_batches(), load_claims(), load_shipments())
    with pytest.raises(ValueError):
        open_case(conn, below)


def test_same_batch_does_not_create_duplicate_case(conn, recall_judgement):
    first = open_case(conn, recall_judgement)
    second = open_case(conn, recall_judgement)       # 같은 배치에 클레임이 또 들어온 상황
    assert first == second


def test_committee_approval_moves_to_in_recall(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement)
    approve_recall(conn, case_id, decided_by="위원장(모의)", authority=RECALL_AUTHORITY)
    assert get_case(conn, case_id)["status"] == STATUS_IN_RECALL
    row = conn.execute("SELECT * FROM approvals WHERE case_id=?", (case_id,)).fetchone()
    assert row["decision"] == "승인" and row["is_simulated"] == 1   # 모의 입력으로 표시


def test_non_committee_cannot_approve(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement)
    with pytest.raises(PermissionError):
        approve_recall(conn, case_id, decided_by="영업팀장", authority="영업팀")
    assert get_case(conn, case_id)["status"] == STATUS_PENDING       # 상태는 그대로


def test_cannot_approve_twice(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement)
    approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)
    with pytest.raises(ValueError):
        approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)


def test_reject_needs_reason_then_investigating_then_resubmit(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement)
    with pytest.raises(ValueError):
        reject_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY, reason="")
    reject_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY, reason="원인 추가 확인 필요")
    assert get_case(conn, case_id)["status"] == STATUS_INVESTIGATING
    resubmit(conn, case_id, reason="확정 불량률 11.87%로 기준 초과, 원인 규명과 별개로 의결 요청")
    assert get_case(conn, case_id)["status"] == STATUS_PENDING
    approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)
    assert get_case(conn, case_id)["status"] == STATUS_IN_RECALL


def test_audit_log_records_every_change_with_both_dates(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement, occurred_on="2026-03-23")
    approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY, occurred_on="2026-06-30")
    log = get_audit(conn, case_id)
    assert [r["event"] for r in log] == ["케이스 생성", "승인"]
    assert log[0]["occurred_on"] == "2026-03-23" and log[0]["applied_on"] == AS_OF_DATE
    assert log[1]["from_status"] == STATUS_PENDING and log[1]["to_status"] == STATUS_IN_RECALL



def test_denied_attempt_is_recorded_and_state_is_unchanged(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement)
    with pytest.raises(PermissionError):
        approve_recall(conn, case_id, decided_by="영업팀장", authority="영업팀")
    events = [r["event"] for r in get_audit(conn, case_id)]
    assert events == ["케이스 생성", "권한 거부"]
    denied = get_audit(conn, case_id)[-1]
    assert "영업팀장" in denied["detail"] and "승인" in denied["detail"]
    assert denied["from_status"] == denied["to_status"] == STATUS_PENDING
    assert get_case(conn, case_id)["status"] == STATUS_PENDING
    assert conn.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 0   # 승인 기록은 생기지 않음


def test_denied_attempt_is_recorded_even_when_case_is_already_in_recall(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement)
    approve_recall(conn, case_id, decided_by="위원장(모의)", authority=RECALL_AUTHORITY)
    with pytest.raises(PermissionError):                 # 상태가 맞지 않아도 권한 문제가 먼저 기록된다
        reject_recall(conn, case_id, decided_by="영업팀장", authority="영업팀", reason="x")
    assert [r["event"] for r in get_audit(conn, case_id)][-1] == "권한 거부"


def test_wrong_state_with_right_authority_is_still_a_value_error(conn, recall_judgement):
    case_id = open_case(conn, recall_judgement)
    approve_recall(conn, case_id, decided_by="위원장(모의)", authority=RECALL_AUTHORITY)
    with pytest.raises(ValueError):
        approve_recall(conn, case_id, decided_by="위원장(모의)", authority=RECALL_AUTHORITY)
    assert "권한 거부" not in [r["event"] for r in get_audit(conn, case_id)]