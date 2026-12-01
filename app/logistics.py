"""정보 부족 시연: 물류팀의 '출하 확인' 회신으로 원본 불일치를 해소한다.

상황
- 배치 B-02-2602-01 에는 C-105 클레임이 있으나 shipment_batch_link 에는 C-105 출하 기록이 없다.
- 그래서 C-105 는 영업팀 안내 대상으로 확정하지 않고 물류팀에 '출하 확인 요청'만 만들어 두었다.

물류팀 회신(모의, 가상 입력)
- 출하 확인됨 : 영업팀 '회수 안내' 작업이 새로 생기고, 필요 수량이 늘어나므로
                재공급 계획이 이미 있으면 새 버전으로 다시 짠다 (회신이 일감을 늘린다 = 불리한 회신도 있다).
- 출하 없음   : 작업을 닫는다. 원본 데이터 불일치는 남는다고 기록하고 안내 대상으로 만들지 않는다.
회신 수량은 원본이 아니라 모의 입력이므로 origin='모의' 로 표시한다.
"""
from typing import Optional

from app.cases import STATUS_IN_RECALL, _log, get_case
from app.resupply import get_plan, record_production_reply
from app.tasks import _insert_task

TASK_TYPE = "출하 확인 요청"
DONE_CONFIRMED = "완료(출하 확인)"
DONE_NO_SHIPMENT = "완료(출하 없음)"


def _open_check_task(conn, case_id, customer_id):
    return conn.execute(
        "SELECT * FROM tasks WHERE case_id=? AND department='물류팀' AND task_type=?"
        " AND customer_id=? AND status='대기'", (case_id, TASK_TYPE, customer_id),
    ).fetchone()


def record_logistics_reply(conn, case_id: int, customer_id: str, shipped: bool,
                           shipped_qty: Optional[int] = None,
                           priority_order: Optional[list] = None,
                           replied_by: str = "물류팀(모의)",
                           occurred_on: Optional[str] = None) -> dict:
    case = get_case(conn, case_id)
    if case["status"] != STATUS_IN_RECALL:
        raise ValueError(f"'{STATUS_IN_RECALL}' 상태에서만 회신을 반영합니다 (현재: {case['status']}).")
    task = _open_check_task(conn, case_id, customer_id)
    if task is None:
        raise ValueError(f"{customer_id} 의 열린 '출하 확인 요청' 작업이 없습니다.")

    if not shipped:
        conn.execute("UPDATE tasks SET status=? WHERE task_id=?", (DONE_NO_SHIPMENT, task["task_id"]))
        _log(conn, case_id, "출하 확인 회신", STATUS_IN_RECALL, STATUS_IN_RECALL,
             f"{replied_by}: {customer_id} 출하 없음. 안내 대상 아님. "
             "클레임과 출하 기록의 원본 불일치는 해소되지 않았으므로 별도 확인이 남는다.", occurred_on)
        conn.commit()
        return {"result": "출하 없음", "new_task_id": None, "replanned": False}

    if shipped_qty is None or shipped_qty <= 0:
        raise ValueError("출하가 확인되면 출하 수량(1 이상)이 필요합니다.")
    plan = get_plan(conn, case_id)
    if plan and not priority_order:
        raise ValueError("재공급 계획이 이미 있어 다시 짜려면 우선순위(priority_order)가 필요합니다.")
    last_available = plan[0]["available_qty"] if plan else None

    conn.execute("UPDATE tasks SET status=? WHERE task_id=?", (DONE_CONFIRMED, task["task_id"]))
    new_task = _insert_task(
        conn, case_id, "영업팀", "회수 안내", f"{customer_id} 회수 안내",
        f"물류팀 회신으로 출하 확인: 배치 {case['batch_id']} {shipped_qty:,}개. "
        "회신 수량은 모의 입력이며 원본 출하 기록에는 없다.",
        customer_id=customer_id, qty=shipped_qty, origin="모의",
    )
    # 생산팀 재공급 요청 수량(가정: 출하분 전량)도 늘어난다.
    conn.execute(
        "UPDATE tasks SET qty = qty + ? WHERE case_id=? AND department='생산팀' AND task_type='재공급 요청'",
        (shipped_qty, case_id),
    )
    _log(conn, case_id, "출하 확인 회신", STATUS_IN_RECALL, STATUS_IN_RECALL,
         f"{replied_by}: {customer_id} 출하 {shipped_qty:,}개 확인(모의). 영업팀 회수 안내 추가, 재공급 필요 수량 증가.",
         occurred_on)
    conn.commit()

    replanned = False
    if plan:
        record_production_reply(conn, case_id, last_available, priority_order,
                                replied_by="계획 재계산(출하 확인 반영)", occurred_on=occurred_on)
        replanned = True
    return {"result": "출하 확인", "new_task_id": new_task, "replanned": replanned}