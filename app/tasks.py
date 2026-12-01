"""승인 이후의 후속 작업 생성.

회수가 승인되어 케이스가 '회수 진행'이 되면, 다른 부서가 할 일을 작업(tasks)으로 만든다.
- 영업팀 : 실제로 출하받은 고객별 회수 안내 (shipment_batch_link 기준)
- 생산팀 : 재공급 요청 (수량은 '출하분 전량 대체'라는 가정. 고객 보유량·재고 자료가 없다)
- 물류팀 : 클레임은 있는데 이 배치 출하 기록이 없는 고객의 출하 확인 요청 (원본 불일치)
"""
from collections import defaultdict
from typing import Optional

from app.cases import STATUS_IN_RECALL, _log, _now, get_case
from app.loader import Claim, Shipment


def _insert_task(conn, case_id, department, task_type, title, detail="",
                 customer_id=None, qty=None, origin="계산") -> int:
    cur = conn.execute(
        "INSERT INTO tasks (case_id, department, task_type, customer_id, title, detail,"
        " qty, status, origin, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (case_id, department, task_type, customer_id, title, detail, qty, "대기", origin, _now()),
    )
    return cur.lastrowid


def list_tasks(conn, case_id: int):
    return conn.execute(
        "SELECT * FROM tasks WHERE case_id=? ORDER BY task_id", (case_id,)
    ).fetchall()


def create_followup_tasks(conn, case_id: int, shipments: list[Shipment],
                          claims: list[Claim], occurred_on: Optional[str] = None) -> list[int]:
    case = get_case(conn, case_id)
    if case["status"] != STATUS_IN_RECALL:
        raise ValueError(
            f"후속 작업은 '{STATUS_IN_RECALL}' 상태에서만 만들 수 있습니다 (현재: {case['status']})."
        )
    if list_tasks(conn, case_id):
        raise ValueError("이미 후속 작업이 만들어진 케이스입니다.")

    batch_id = case["batch_id"]
    shipped_by_customer = defaultdict(int)
    for s in shipments:
        if s.batch_id == batch_id:
            shipped_by_customer[s.customer_id] += s.shipped_qty
    claim_customers = {c.customer_id for c in claims if c.batch_id == batch_id}

    task_ids = []

    # 1) 영업팀: 출하받은 모든 고객에게 회수 안내 (클레임을 낸 고객만이 아니다)
    for customer_id in sorted(shipped_by_customer):
        qty = shipped_by_customer[customer_id]
        task_ids.append(_insert_task(
            conn, case_id, "영업팀", "회수 안내",
            f"{customer_id} 회수 안내",
            f"배치 {batch_id} 출하 {qty:,}개. 회수 대상 안내와 반품 접수 방법 전달.",
            customer_id=customer_id, qty=qty, origin="원본",
        ))

    # 2) 생산팀: 재공급 요청 (가정: 출하분 전량을 대체한다)
    total = sum(shipped_by_customer.values())
    task_ids.append(_insert_task(
        conn, case_id, "생산팀", "재공급 요청",
        f"{batch_id} 대체 물량 재공급 요청",
        f"출하분 {total:,}개 전량 대체를 가정함. 고객 보유량·재고 위치·회수 실적 자료가 없어 확정 수량이 아님.",
        qty=total, origin="가정",
    ))

    # 3) 물류팀: 클레임은 있으나 출하 기록이 없는 고객 -> 확인 요청 (원본 불일치)
    for customer_id in sorted(claim_customers - set(shipped_by_customer)):
        task_ids.append(_insert_task(
            conn, case_id, "물류팀", "출하 확인 요청",
            f"{customer_id} 출하 기록 확인 요청",
            f"{customer_id} 이(가) 배치 {batch_id} 클레임을 냈지만 shipment_batch_link 에 해당 출하 기록이 없음. "
            "출하처가 맞는지 확인 전에는 안내 대상으로 확정하지 않음.",
            customer_id=customer_id, origin="원본",
        ))

    _log(conn, case_id, "후속 작업 생성", STATUS_IN_RECALL, STATUS_IN_RECALL,
         f"작업 {len(task_ids)}건 생성 (영업 {len(shipped_by_customer)}, 생산 1, "
         f"물류 {len(task_ids) - len(shipped_by_customer) - 1})", occurred_on)
    conn.commit()
    return task_ids