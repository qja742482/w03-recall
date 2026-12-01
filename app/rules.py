"""회수 판정 규칙 (순수 계산만 한다. DB·API·AI는 쓰지 않는다).

근거
- quality_policy_cv.md : 회수 판단 단위는 생산 배치. 규격이탈 '확정'(defect_confirmed=True) 건만 센다.
                         배치 확정 불량률 10% 이상이면 회수 대상. 보류/미확정은 조사·소명 대상일 뿐이다.
- calculation_definitions.md 1.9 : 불량률 = 확정 불량 수량 / 배치 수량.
                         분모가 '생산·출하 수량'이라 두 가지를 모두 계산한다.
                         기본(판정 기준)은 생산 수량, 출하 수량 기준은 결과가 달라지는지 확인용.
"""
from dataclasses import dataclass
from typing import Optional

from app.loader import Batch, Claim, Shipment

# 회수 기준: 10% 이상. 부동소수점 오차를 피하려고 정수 비교(확정*100 >= 분모*10)를 쓴다.
RECALL_THRESHOLD_PCT = 10

DECISION_RECALL = "회수 대상"
DECISION_BELOW = "기준 미달"
DECISION_UNKNOWN = "확인 필요"


@dataclass(frozen=True)
class BatchJudgement:
    batch_id: str
    decision: str
    reason: str
    produced_qty: Optional[int]
    shipped_qty: Optional[int]
    confirmed_qty: int      # defect_confirmed=True 인 qty_affected 합
    unconfirmed_qty: int    # defect_confirmed=False (조사·소명 대상, 회수 근거 아님)
    claim_count: int
    rate_produced: Optional[float]   # 판정 기준
    rate_shipped: Optional[float]    # 민감도 확인용 (출하 기록이 없으면 None)


def _is_at_least_threshold(confirmed: int, denominator: int) -> bool:
    return confirmed * 100 >= denominator * RECALL_THRESHOLD_PCT


def judge_batch(
    batch_id: str,
    batches: list[Batch],
    claims: list[Claim],
    shipments: list[Shipment],
) -> BatchJudgement:
    batch = next((b for b in batches if b.batch_id == batch_id), None)
    batch_claims = [c for c in claims if c.batch_id == batch_id]
    confirmed = sum(c.qty_affected for c in batch_claims if c.defect_confirmed)
    unconfirmed = sum(c.qty_affected for c in batch_claims if not c.defect_confirmed)

    # 배치 기록 자체가 없으면 판정하지 않고 '확인 필요'로 멈춘다.
    if batch is None:
        return BatchJudgement(
            batch_id=batch_id,
            decision=DECISION_UNKNOWN,
            reason="생산 배치 기록에 없는 배치입니다. 배치 번호를 확인해야 합니다.",
            produced_qty=None, shipped_qty=None,
            confirmed_qty=confirmed, unconfirmed_qty=unconfirmed,
            claim_count=len(batch_claims),
            rate_produced=None, rate_shipped=None,
        )

    shipped = sum(s.shipped_qty for s in shipments if s.batch_id == batch_id)
    shipped_qty = shipped if shipped > 0 else None  # 출하 기록이 없으면 None
    rate_produced = confirmed / batch.produced_qty
    rate_shipped = (confirmed / shipped_qty) if shipped_qty else None

    if _is_at_least_threshold(confirmed, batch.produced_qty):
        decision = DECISION_RECALL
        reason = (
            f"확정 불량 {confirmed:,}개 / 생산 {batch.produced_qty:,}개 = "
            f"{rate_produced:.2%} (기준 {RECALL_THRESHOLD_PCT}% 이상). "
            "회수 실행은 품질위원회 의결이 필요합니다."
        )
    else:
        decision = DECISION_BELOW
        reason = (
            f"확정 불량 {confirmed:,}개 / 생산 {batch.produced_qty:,}개 = "
            f"{rate_produced:.2%} (기준 {RECALL_THRESHOLD_PCT}% 미만)."
        )
        if unconfirmed:
            reason += f" 미확정 {unconfirmed:,}개는 회수 근거가 아니라 조사·소명 대상입니다."

    return BatchJudgement(
        batch_id=batch_id, decision=decision, reason=reason,
        produced_qty=batch.produced_qty, shipped_qty=shipped_qty,
        confirmed_qty=confirmed, unconfirmed_qty=unconfirmed,
        claim_count=len(batch_claims),
        rate_produced=rate_produced, rate_shipped=rate_shipped,
    )


def judge_all(
    batches: list[Batch], claims: list[Claim], shipments: list[Shipment]
) -> list[BatchJudgement]:
    """클레임이 한 건이라도 있는 배치를 모두 판정한다."""
    batch_ids = sorted({c.batch_id for c in claims})
    return [judge_batch(b, batches, claims, shipments) for b in batch_ids]


def recall_targets(judgements: list[BatchJudgement]) -> list[BatchJudgement]:
    return [j for j in judgements if j.decision == DECISION_RECALL]