"""다른 부서 영향: 생산 제약에 따른 재공급 배분과 영업 후속 처리의 변경.

흐름
1. 회수 승인 후, 영업팀 '회수 안내' 작업에 고객별 필요 수량(출하분 = 대체 필요량, 가정)이 있다.
2. 생산팀이 재공급 가능 수량을 회신한다 (모의 회신).
3. 가능 수량이 필요 수량보다 적으면, 우선순위(제품군 최근 매출이 큰 고객 먼저)대로 채우고
   부족한 고객에게는 영업팀 '납품 일정 조정' 작업이 새로 생긴다.
4. 생산팀이 다른 수량을 다시 회신하면 계획이 새 버전으로 바뀌고, 이전 조정 작업은 취소된다.

가정(origin='가정'): 필요 수량 = 회수 배치 출하분 전량, 우선순위 = 제품군 매출 순.
고객 보유량·재고 위치·생산 여력 자료가 없어 확정값이 아니다.
"""
from dataclasses import dataclass
from typing import Optional

from app.cases import STATUS_IN_RECALL, _log, _now, get_case
from app.tasks import _insert_task


@dataclass(frozen=True)
class PlanLine:
    customer_id: str
    priority_rank: int
    need_qty: int
    allocated_qty: int
    shortfall_qty: int


def build_plan(needs: dict[str, int], available_qty: int,
               priority_order: list[str]) -> list[PlanLine]:
    """우선순위 순서대로 필요 수량을 채우고, 남은 수량이 없으면 나머지는 부족으로 둔다."""
    if available_qty < 0:
        raise ValueError("재공급 가능 수량은 0 이상이어야 합니다.")
    ordered = [c for c in priority_order if c in needs]
    ordered += sorted(c for c in needs if c not in priority_order)   # 매출 기록 없는 고객은 맨 뒤

    remaining = available_qty
    lines = []
    for rank, customer_id in enumerate(ordered, start=1):
        need = needs[customer_id]
        allocated = min(need, remaining)
        remaining -= allocated
        lines.append(PlanLine(customer_id, rank, need, allocated, need - allocated))
    return lines


def get_plan(conn, case_id: int, version: Optional[int] = None):
    if version is None:
        row = conn.execute(
            "SELECT MAX(version) AS v FROM resupply_plan WHERE case_id=?", (case_id,)
        ).fetchone()
        version = row["v"]
        if version is None:
            return []
    return conn.execute(
        "SELECT * FROM resupply_plan WHERE case_id=? AND version=? ORDER BY priority_rank",
        (case_id, version),
    ).fetchall()


def record_production_reply(conn, case_id: int, available_qty: int, priority_order: list[str],
                            replied_by: str = "생산팀(모의)",
                            occurred_on: Optional[str] = None) -> dict:
    case = get_case(conn, case_id)
    if case["status"] != STATUS_IN_RECALL:
        raise ValueError(
            f"재공급 계획은 '{STATUS_IN_RECALL}' 상태에서만 만듭니다 (현재: {case['status']})."
        )
    needs = {
        r["customer_id"]: r["qty"]
        for r in conn.execute(
            "SELECT customer_id, qty FROM tasks WHERE case_id=? AND department='영업팀'"
            " AND task_type='회수 안내'", (case_id,),
        )
    }
    if not needs:
        raise ValueError("영업팀 회수 안내 작업이 먼저 만들어져야 재공급 계획을 세울 수 있습니다.")

    lines = build_plan(needs, available_qty, priority_order)     # 값이 잘못되면 여기서 오류
    prev = conn.execute(
        "SELECT MAX(version) AS v FROM resupply_plan WHERE case_id=?", (case_id,)
    ).fetchone()["v"]
    version = (prev or 0) + 1

    for ln in lines:
        conn.execute(
            "INSERT INTO resupply_plan (case_id, version, available_qty, customer_id,"
            " priority_rank, need_qty, allocated_qty, shortfall_qty, origin, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (case_id, version, available_qty, ln.customer_id, ln.priority_rank,
             ln.need_qty, ln.allocated_qty, ln.shortfall_qty, "가정", _now()),
        )

    # 이전 버전에서 만든 '납품 일정 조정' 작업은 계획이 바뀌었으므로 취소한다.
    conn.execute(
        "UPDATE tasks SET status='취소(계획 변경)' WHERE case_id=? AND"
        " task_type='납품 일정 조정' AND status='대기'", (case_id,),
    )
    # 부족한 고객에게만 영업팀 일정 조정 작업을 새로 만든다 (판단 결과가 후속 처리를 바꾼다).
    for ln in lines:
        if ln.shortfall_qty > 0:
            _insert_task(
                conn, case_id, "영업팀", "납품 일정 조정",
                f"{ln.customer_id} 납품 일정 조정 협의 (부족 {ln.shortfall_qty:,}개)",
                f"재공급 계획 v{version}: 필요 {ln.need_qty:,}개 중 {ln.allocated_qty:,}개만 충당 가능 "
                f"(생산팀 회신 가능 수량 {available_qty:,}개, 우선순위 {ln.priority_rank}위).",
                customer_id=ln.customer_id, qty=ln.shortfall_qty, origin="가정",
            )

    shortfall_total = sum(ln.shortfall_qty for ln in lines)
    _log(conn, case_id, "재공급 계획 갱신", STATUS_IN_RECALL, STATUS_IN_RECALL,
         f"{replied_by} 회신: 가능 {available_qty:,}개 -> 계획 v{version}, "
         f"부족 합계 {shortfall_total:,}개", occurred_on)
    conn.commit()
    return {"version": version, "lines": lines, "shortfall_total": shortfall_total}