"""저장소에 들어 있는 가상 샘플 데이터(sample/)로 핵심 흐름을 확인한다.

원본 CSV가 없어도 돌아가므로, 저장소를 새로 받은 사람도 이 테스트는 통과한다.
sample/ 은 scripts/make_sample_data.py 가 만든다. 숫자는 모두 가상 값이다.
"""
from pathlib import Path

import pytest

from app.cases import (RECALL_AUTHORITY, approve_recall, get_audit, open_case)
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.lots import apply_lot_trace
from app.policy_evidence import policy_evidence
from app.policy_rag import load_chunks
from app.rules import DECISION_RECALL, judge_all, judge_batch, recall_targets
from app.tasks import create_followup_tasks

SAMPLE = Path(__file__).resolve().parent.parent / "sample"
DATA = SAMPLE / "data"
POLICY = SAMPLE / "policy"

pytestmark = pytest.mark.skipif(not DATA.exists(),
                                reason="sample/ 이 없습니다. python -m scripts.make_sample_data 로 만드세요")


def _data():
    return load_batches(DATA), load_claims(DATA), load_shipments(DATA)


def test_sample_has_exactly_two_recall_targets():
    b, c, s = _data()
    targets = recall_targets(judge_all(b, c, s))
    assert {t.batch_id for t in targets} == {"B-02-2602-01", "B-02-2603-01"}


def test_sample_rates():
    b, c, s = _data()
    a = judge_batch("B-02-2602-01", b, c, s)
    assert a.decision == DECISION_RECALL
    assert round(a.rate_produced * 100, 2) == 11.08
    assert a.confirmed_qty == 14400 and a.unconfirmed_qty == 1300


def test_unconfirmed_only_batch_is_not_recall():
    b, c, s = _data()
    j = judge_batch("B-02-2604-02", b, c, s)
    assert j.decision != DECISION_RECALL and j.confirmed_qty == 0 and j.unconfirmed_qty == 300


def test_sample_flow_lot_trace_and_followups():
    b, c, s = _data()
    conn = connect(":memory:")
    init_db(conn)
    case_id = open_case(conn, judge_batch("B-02-2602-01", b, c, s))
    approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)
    task_ids = create_followup_tasks(conn, case_id, s, c)
    assert len(task_ids) == 6                      # 영업 4 + 생산 1 + 물류 1 (C-105는 출하 기록 없음)
    lots = apply_lot_trace(conn, case_id, b, c, s)
    assert [x[0] for x in lots["recall_cases"]] == ["B-02-2603-01"]
    assert lots["watch"] == ["B-02-2602-02", "B-02-2602-03"]
    assert any(a["event"] == "로트 추적" for a in get_audit(conn, case_id))


def test_sample_policy_evidence_without_network():
    def broken_embed(*args, **kwargs):
        raise RuntimeError("네트워크 없음")

    chunks = load_chunks(POLICY)
    found = policy_evidence("승인 대기", chunks, embed=broken_embed)
    assert [e["topic"] for e in found] == ["승인 권한", "회수 기준", "불량률 계산"]
    assert all(e["found_by"].startswith("지정 조각") for e in found)