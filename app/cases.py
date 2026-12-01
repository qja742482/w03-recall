"""회수 케이스의 상태 전이와 승인 처리.

상태 흐름
    (회수 대상 판정) -> 승인 대기 --승인--> 회수 진행
                          |
                          +--거절--> 조사 계속 --재상신--> 승인 대기

원칙
- 시스템은 회수를 스스로 확정하지 않는다. 회수 실행은 품질위원회의 승인으로만 일어난다.
- 허용되지 않은 전이(이미 승인된 건을 또 승인 등)는 오류로 막는다.
- 모든 상태 변화는 audit_log 에 남긴다.
"""
import sqlite3
from datetime import datetime
from typing import Optional

from app.rules import DECISION_RECALL, BatchJudgement

AS_OF_DATE = "2026-07-01"          # 시나리오의 '오늘' (A05: 가상기업 기준일)
RECALL_AUTHORITY = "품질위원회"      # approval_authority_policy.md: 품질 회수 결정 권한

STATUS_PENDING = "승인 대기"
STATUS_IN_RECALL = "회수 진행"
STATUS_INVESTIGATING = "조사 계속"

# 허용되는 상태 전이: 현재 상태 -> {이벤트: 다음 상태}
TRANSITIONS = {
    STATUS_PENDING: {"승인": STATUS_IN_RECALL, "거절": STATUS_INVESTIGATING},
    STATUS_INVESTIGATING: {"재상신": STATUS_PENDING},
    STATUS_IN_RECALL: {},
}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _log(conn, case_id, event, from_status, to_status, detail="", occurred_on=None):
    conn.execute(
        "INSERT INTO audit_log (case_id, event, from_status, to_status, detail,"
        " occurred_on, applied_on, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (case_id, event, from_status, to_status, detail,
         occurred_on or AS_OF_DATE, AS_OF_DATE, _now()),
    )


def get_case(conn, case_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM recall_cases WHERE case_id=?", (case_id,)).fetchone()
    if row is None:
        raise KeyError(f"케이스 {case_id} 가 없습니다.")
    return row


def get_audit(conn, case_id: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM audit_log WHERE case_id=? ORDER BY log_id", (case_id,)
    ).fetchall()


def find_case_by_batch(conn, batch_id: str) -> Optional[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM recall_cases WHERE batch_id=? ORDER BY case_id DESC LIMIT 1",
        (batch_id,),
    ).fetchone()


def open_case(conn, judgement: BatchJudgement, occurred_on: Optional[str] = None) -> int:
    """회수 대상으로 판정된 배치의 케이스를 연다. 이미 있으면 새로 만들지 않고 기존 번호를 돌려준다."""
    if judgement.decision != DECISION_RECALL:
        raise ValueError(
            f"{judgement.batch_id}: 판정이 '{judgement.decision}' 이라 회수 케이스를 열 수 없습니다."
        )
    existing = find_case_by_batch(conn, judgement.batch_id)
    if existing is not None:
        _log(conn, existing["case_id"], "기존 케이스 재확인",
             existing["status"], existing["status"],
             "같은 배치에 새 클레임이 들어와 기존 케이스 상태를 확인함", occurred_on)
        conn.commit()
        return existing["case_id"]

    now = _now()
    cur = conn.execute(
        "INSERT INTO recall_cases (batch_id, status, investigation_status, produced_qty,"
        " confirmed_qty, rate_produced, rate_shipped, decision_reason, origin,"
        " created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (judgement.batch_id, STATUS_PENDING, "조사 중", judgement.produced_qty,
         judgement.confirmed_qty, judgement.rate_produced, judgement.rate_shipped,
         judgement.reason, "계산", now, now),
    )
    case_id = cur.lastrowid
    _log(conn, case_id, "케이스 생성", None, STATUS_PENDING, judgement.reason, occurred_on)
    conn.commit()
    return case_id


def _transition(conn, case_id, event, authority, decided_by, reason, simulated, occurred_on):
    case = get_case(conn, case_id)
    current = case["status"]

    # 권한 검사를 상태 검사보다 먼저 한다: 권한 없는 시도는 어떤 상태에서든 기록하고 막는다.
    if event in ("승인", "거절") and authority != RECALL_AUTHORITY:
        _log(conn, case_id, "권한 거부", current, current,
             f"{decided_by} ({authority}) 의 '{event}' 시도를 거부함 — {RECALL_AUTHORITY}만 가능", occurred_on)
        conn.commit()                       # 예외를 던지기 전에 거부 기록부터 남긴다
        raise PermissionError(
            f"회수 결정은 {RECALL_AUTHORITY}만 할 수 있습니다 (입력된 권한: {authority})."
        )

    next_status = TRANSITIONS.get(current, {}).get(event)
    if next_status is None:
        raise ValueError(f"'{current}' 상태에서는 '{event}' 할 수 없습니다.")

    if event in ("승인", "거절"):
        if event == "거절" and not (reason or "").strip():
            raise ValueError("거절에는 사유가 필요합니다.")
        conn.execute(
            "INSERT INTO approvals (case_id, authority, decision, decided_by, reason,"
            " is_simulated, decided_at) VALUES (?,?,?,?,?,?,?)",
            (case_id, authority, event, decided_by, reason, 1 if simulated else 0, _now()),
        )

    conn.execute(
        "UPDATE recall_cases SET status=?, updated_at=? WHERE case_id=?",
        (next_status, _now(), case_id),
    )
    _log(conn, case_id, event, current, next_status,
         f"{decided_by} ({authority}) {reason or ''}".strip(), occurred_on)
    conn.commit()
    return next_status


def approve_recall(conn, case_id, decided_by, authority, reason="", simulated=True,
                   occurred_on=None):
    return _transition(conn, case_id, "승인", authority, decided_by, reason, simulated, occurred_on)


def reject_recall(conn, case_id, decided_by, authority, reason, simulated=True,
                  occurred_on=None):
    return _transition(conn, case_id, "거절", authority, decided_by, reason, simulated, occurred_on)


def resubmit(conn, case_id, reason, occurred_on=None):
    """거절된 케이스를 새 근거와 함께 다시 상신한다."""
    if not (reason or "").strip():
        raise ValueError("재상신에는 새 근거(사유)가 필요합니다.")
    return _transition(conn, case_id, "재상신", "담당자", "담당자", reason, False, occurred_on)