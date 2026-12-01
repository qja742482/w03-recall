"""정책 질의 기록. '누가 무엇을 물었고 시스템이 어떻게 처리했는가'를 남긴다.

기록은 답변을 막지 않는다: 기록에 실패해도 사용자는 답을 받는다.
"""
import logging
import sqlite3
from datetime import datetime

from app.policy_rag import NOT_FOUND
from app.privacy import mask_pii

log = logging.getLogger(__name__)


def outcome_of(result: dict) -> str:
    if result.get("guardrail"):
        return "가드레일"
    if result.get("answer") == NOT_FOUND:
        return "근거 없음"
    if not result.get("used_ai"):
        return "원문만(AI 불가)"
    return "답변"


def record_policy_query(conn, question: str, result: dict) -> None:
    try:
        conn.execute(
            "INSERT INTO policy_queries (question, outcome, guardrail, used_ai, method,"
            " source_count, created_at) VALUES (?,?,?,?,?,?,?)",
            (mask_pii(question), outcome_of(result), result.get("guardrail"), 1 if result.get("used_ai") else 0,
             result.get("method"), len(result.get("sources") or []),
             datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()
    except sqlite3.Error as e:                # 기록 실패가 답변을 막으면 안 된다
        log.warning("정책 질의 기록 실패: %s: %s", type(e).__name__, e)    # 대신 이유는 남긴다


def list_policy_queries(conn, limit: int = 50) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT * FROM policy_queries ORDER BY query_id DESC LIMIT ?", (limit,)).fetchall()


def list_denied_attempts(conn, limit: int = 50) -> list[sqlite3.Row]:
    """권한 없는 승인·거절 시도 기록 (cases.py가 audit_log에 '권한 거부'로 남긴 것)."""
    return conn.execute(
        "SELECT log_id, case_id, detail, created_at FROM audit_log"
        " WHERE event='권한 거부' ORDER BY log_id DESC LIMIT ?", (limit,)).fetchall()


def audit_summary(conn) -> dict:
    """한눈에 보는 숫자: 질문이 어떻게 처리됐는가, 권한 거부가 몇 번인가."""
    by_outcome = {r["outcome"]: r["n"] for r in conn.execute(
        "SELECT outcome, COUNT(*) AS n FROM policy_queries GROUP BY outcome")}
    denied = conn.execute("SELECT COUNT(*) FROM audit_log WHERE event='권한 거부'").fetchone()[0]
    return {"policy_queries_total": sum(by_outcome.values()), "by_outcome": by_outcome,
            "denied_attempts_total": denied}