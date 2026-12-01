"""나만의 확장: 원료 로트 추적.

회수가 진행되는 배치와 같은 원료 로트를 쓴 다른 배치를 찾아 범위를 넓혀 확인한다.
- 같은 로트 배치가 그 자체로 회수 기준을 넘으면  -> 별도 회수 케이스를 열어 위원회에 상정한다.
- 기준 미달(클레임 없음 포함)이면               -> '모니터링' 상태로 등록하고 품질팀 확인 작업을 만든다.

주의: '같은 로트 = 모니터링' 은 원본 규칙이 아니라 이 프로젝트의 가정이다 (origin='가정').
      회수 판단 자체는 여전히 배치별 확정 불량률 10% 이상 규칙만 따른다.
      (data_dictionary: input_lot_ids 는 로트 기준 추적의 출발점)
"""
from dataclasses import dataclass
from typing import Optional

from app.cases import STATUS_IN_RECALL, _log, _now, get_case, open_case
from app.loader import Batch, Claim, Shipment
from app.rules import DECISION_RECALL, BatchJudgement, judge_batch
from app.tasks import _insert_task

CLASS_RECALL = "회수 대상"
CLASS_WATCH = "모니터링"


@dataclass(frozen=True)
class LotSibling:
    batch_id: str
    shared_lots: tuple
    classification: str
    judgement: BatchJudgement


def _lots_of(batch: Batch) -> set:
    return {x.strip() for x in batch.input_lot_ids.split(",") if x.strip()}


def trace_lot(batch_id: str, batches: list[Batch], claims: list[Claim],
              shipments: list[Shipment]) -> list[LotSibling]:
    """같은 원료 로트를 쓴 다른 배치를 찾아 각각 분류한다 (DB는 건드리지 않는다)."""
    target = next((b for b in batches if b.batch_id == batch_id), None)
    if target is None:
        raise KeyError(f"{batch_id} 는 생산 배치 기록에 없습니다.")
    target_lots = _lots_of(target)

    siblings = []
    for b in sorted(batches, key=lambda x: x.batch_id):
        shared = target_lots & _lots_of(b)
        if b.batch_id == batch_id or not shared:
            continue
        j = judge_batch(b.batch_id, batches, claims, shipments)
        cls = CLASS_RECALL if j.decision == DECISION_RECALL else CLASS_WATCH
        siblings.append(LotSibling(b.batch_id, tuple(sorted(shared)), cls, j))
    return siblings


def list_watch(conn, batch_id: Optional[str] = None):
    if batch_id:
        return conn.execute(
            "SELECT * FROM batch_watch WHERE batch_id=? ORDER BY watch_id", (batch_id,)
        ).fetchall()
    return conn.execute("SELECT * FROM batch_watch ORDER BY watch_id").fetchall()


def apply_lot_trace(conn, case_id: int, batches: list[Batch], claims: list[Claim],
                    shipments: list[Shipment], occurred_on: Optional[str] = None) -> dict:
    case = get_case(conn, case_id)
    if case["status"] != STATUS_IN_RECALL:
        raise ValueError(
            f"로트 추적은 '{STATUS_IN_RECALL}' 상태에서만 적용합니다 (현재: {case['status']})."
        )
    already = conn.execute(
        "SELECT 1 FROM tasks WHERE case_id=? AND task_type='로트 추적' LIMIT 1", (case_id,)
    ).fetchone()
    if already:
        raise ValueError("이미 로트 추적을 적용한 케이스입니다.")

    result = {"recall_cases": [], "watch": []}
    for sib in trace_lot(case["batch_id"], batches, claims, shipments):
        lots = ", ".join(sib.shared_lots)
        if sib.classification == CLASS_RECALL:
            new_case_id = open_case(conn, sib.judgement, occurred_on)
            result["recall_cases"].append((sib.batch_id, new_case_id))
            _insert_task(
                conn, case_id, "품질팀", "로트 추적",
                f"{sib.batch_id} 회수 케이스 상정 확인",
                f"같은 로트({lots})를 쓴 배치. 확정 불량률 {sib.judgement.rate_produced:.2%}로 "
                f"기준 초과 -> 케이스 {new_case_id} 로 품질위원회 의결 대상.",
                origin="계산",
            )
        else:
            exists = [w for w in list_watch(conn, sib.batch_id)
                      if w["source_case_id"] == case_id]
            if not exists:
                conn.execute(
                    "INSERT INTO batch_watch (batch_id, lot_id, status, reason, source_case_id,"
                    " origin, created_at) VALUES (?,?,?,?,?,?,?)",
                    (sib.batch_id, lots, "모니터링",
                     f"회수 배치 {case['batch_id']} 와 같은 원료 로트 사용",
                     case_id, "가정", _now()),
                )
            result["watch"].append(sib.batch_id)
            j = sib.judgement
            _insert_task(
                conn, case_id, "품질팀", "로트 추적",
                f"{sib.batch_id} 모니터링 확인",
                f"같은 로트({lots})를 쓴 배치. 클레임 {j.claim_count}건, 확정 불량 {j.confirmed_qty:,}개로 "
                "회수 기준 미달이지만 원료 공통성 때문에 모니터링 대상으로 둠(가정). 품질 확인 회신 필요.",
                origin="가정",
            )

    _log(conn, case_id, "로트 추적", STATUS_IN_RECALL, STATUS_IN_RECALL,
         f"같은 로트 배치 {len(result['recall_cases']) + len(result['watch'])}개 확인: "
         f"회수 상정 {len(result['recall_cases'])}, 모니터링 {len(result['watch'])}", occurred_on)
    conn.commit()
    return result