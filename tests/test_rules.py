from app.loader import Batch, Claim, load_batches, load_claims, load_shipments
from app.rules import (
    DECISION_BELOW,
    DECISION_RECALL,
    DECISION_UNKNOWN,
    judge_all,
    judge_batch,
    recall_targets,
)


def _data():
    return load_batches(), load_claims(), load_shipments()


def test_exactly_two_recall_targets():
    batches, claims, shipments = _data()
    targets = recall_targets(judge_all(batches, claims, shipments))
    assert {t.batch_id for t in targets} == {"B-02-2602-01", "B-02-2603-01"}


def test_rates_for_both_denominators():
    batches, claims, shipments = _data()
    a = judge_batch("B-02-2602-01", batches, claims, shipments)
    b = judge_batch("B-02-2603-01", batches, claims, shipments)
    assert round(a.rate_produced * 100, 2) == 11.87
    assert round(b.rate_produced * 100, 2) == 11.59
    assert round(a.rate_shipped * 100, 2) == 12.27
    assert round(b.rate_shipped * 100, 2) == 12.11


def test_same_decision_with_shipped_denominator():
    # 분모를 생산 수량 대신 출하 수량으로 바꿔도 결론이 같아야 한다.
    batches, claims, shipments = _data()
    for j in judge_all(batches, claims, shipments):
        if j.rate_shipped is not None:
            assert (j.rate_produced >= 0.10) == (j.rate_shipped >= 0.10)


def test_unknown_batch_stops_with_check_needed():
    batches, claims, shipments = _data()
    j = judge_batch("B-99-0000-00", batches, claims, shipments)
    assert j.decision == DECISION_UNKNOWN


def test_unconfirmed_claims_are_not_counted():
    batches, claims, shipments = _data()
    only_unconfirmed = [
        b for b in {c.batch_id for c in claims}
        if all(not c.defect_confirmed for c in claims if c.batch_id == b)
    ]
    assert only_unconfirmed, "미확정 클레임만 있는 배치가 있어야 이 테스트가 의미 있다"
    j = judge_batch(only_unconfirmed[0], batches, claims, shipments)
    assert j.confirmed_qty == 0
    assert j.unconfirmed_qty > 0
    assert j.decision == DECISION_BELOW


def _batch(qty):
    return Batch("B-T", "PL-X", "F1", "2026-01-01", qty, "LOT-T", "합격", "t.csv", 2)


def _claim(qty, confirmed=True):
    return Claim("QC-T", "2026-01-02", "C-1", "PL-X", "B-T", "LOT-T", "t",
                 confirmed, qty, "확정", "t.csv", 2)


def test_threshold_edge_exactly_10_percent_is_recall():
    j = judge_batch("B-T", [_batch(1000)], [_claim(100)], [])
    assert j.decision == DECISION_RECALL          # 정확히 10% -> 회수 대상(이상)


def test_threshold_edge_just_below_10_percent():
    j = judge_batch("B-T", [_batch(1000)], [_claim(99)], [])
    assert j.decision == DECISION_BELOW