"""FastAPI 화면(/docs)으로 W03 흐름을 시연한다.

이 파일은 얇은 껍데기다. 판단·상태변경·작업 생성은 모두 기존 모듈(rules, cases, tasks, lots,
resupply, logistics, news)이 한다. 여기서는 요청을 받아 그 함수를 부르고 결과를 돌려줄 뿐이다.
"""
import os
from functools import lru_cache
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field   # Field가 없으면 import 줄에 추가

from app import cases as cases_mod
from app.auth import current_authority
from app.audit import audit_summary, list_denied_attempts, list_policy_queries, record_policy_query
from app.db import DEFAULT_DB_PATH, connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.logistics import record_logistics_reply
from app.lots import apply_lot_trace, list_watch
from app.ai_extractor import make_gemini_extractor
from app.news import review_news, rule_based_extractor
from app.policy_evidence import policy_evidence
from app.policy_guard import check_question, guard_answer
from app.policy_rag import ask_policy, load_chunks
from app.resupply import get_plan, record_production_reply
from app.rules import DECISION_RECALL, judge_batch
from app.sales import customer_priority, load_sales_shipments
from app.tasks import create_followup_tasks, list_tasks

DB_PATH = os.environ.get("W03_DB", str(DEFAULT_DB_PATH))

app = FastAPI(
    title="W03 품질 이슈와 공급 복구",
    description="규칙은 코드가, 회수 의결은 품질위원회가. 모의 입력은 origin='모의'로 표시됩니다.",
)


@lru_cache(maxsize=1)
def _data():
    return load_batches(), load_claims(), load_shipments()


@lru_cache(maxsize=4)
def _priority(product_id: str):
    return customer_priority(load_sales_shipments(), product_id)


@lru_cache(maxsize=1)
def _policy_chunks():
    return load_chunks()          # 정책 문서는 한 번만 읽고 쪼갠다


def _judgement_for(batch_id: str):
    b, c, s = _data()
    return jsonable_encoder(judge_batch(batch_id, b, c, s))


def get_conn():
    conn = connect(DB_PATH)          # 요청마다 새 연결 (스레드 문제 방지)
    init_db(conn)
    try:
        yield conn
    finally:
        conn.close()


def _rows(rows):
    return [dict(r) for r in rows]


def _guard(fn, *args, **kwargs):
    """도메인 오류를 HTTP 오류로 바꾼다."""
    try:
        return fn(*args, **kwargs)
    except KeyError as e:
        raise HTTPException(404, str(e).strip("'\""))
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---------- 요청 모델 ----------
class OpenCaseIn(BaseModel):
    batch_id: str


class DecisionIn(BaseModel):
    decided_by: str = "위원장(모의)"
    reason: str = ""


class ResubmitIn(BaseModel):
    reason: str


class ProductionReplyIn(BaseModel):
    available_qty: int


class PolicyQuestionIn(BaseModel):
    question: str = Field(min_length=1, max_length=300)


class LogisticsReplyIn(BaseModel):
    customer_id: str
    shipped: bool
    shipped_qty: Optional[int] = None


class NewsIn(BaseModel):
    text: str
    source: str = "단일 온라인 매체"
    case_id: Optional[int] = None
    use_ai: bool = False


# ---------- 조회 ----------
@app.get("/judgement/{batch_id}", summary="배치 판정만 보기 (케이스를 만들지 않음)")
def judgement(batch_id: str):
    b, c, s = _data()
    return jsonable_encoder(judge_batch(batch_id, b, c, s))


@app.get("/cases", summary="케이스 목록")
def cases(conn=Depends(get_conn)):
    return _rows(conn.execute("SELECT * FROM recall_cases ORDER BY case_id"))


@app.get("/cases/{case_id}", summary="케이스 상세 (상태·작업·재공급 계획·이력)")
def case_detail(case_id: int, conn=Depends(get_conn)):
    case = _guard(cases_mod.get_case, conn, case_id)
    return {
        "case": dict(case),
        "tasks": _rows(list_tasks(conn, case_id)),
        "resupply_plan": _rows(get_plan(conn, case_id)),
        "watch": _rows(list_watch(conn, case["batch_id"])),
        "audit": _rows(cases_mod.get_audit(conn, case_id)),
        "policy_evidence": policy_evidence(case["status"], _policy_chunks()),
    }


# ---------- 판단과 승인 ----------
@app.post("/cases", summary="배치를 판정하고, 회수 대상이면 '승인 대기' 케이스를 연다")
def open_case(body: OpenCaseIn, conn=Depends(get_conn)):
    b, c, s = _data()
    j = judge_batch(body.batch_id, b, c, s)
    if j.decision != DECISION_RECALL:
        return {"judgement": jsonable_encoder(j), "case_id": None,
                "message": "회수 대상이 아니므로 케이스를 열지 않았습니다."}
    case_id = _guard(cases_mod.open_case, conn, j)
    return {"judgement": jsonable_encoder(j), "case_id": case_id,
            "message": "승인 대기. 회수 실행은 품질위원회 의결 후에만 가능합니다."}


@app.post("/cases/{case_id}/approve", summary="품질위원회 승인 (모의). 토큰 필요")
def approve(case_id: int, body: DecisionIn, conn=Depends(get_conn),
            authority: str = Depends(current_authority)):
    _guard(cases_mod.approve_recall, conn, case_id, body.decided_by, authority, body.reason)
    return dict(cases_mod.get_case(conn, case_id))


@app.post("/cases/{case_id}/reject", summary="품질위원회 거절 (사유 필수). 토큰 필요")
def reject(case_id: int, body: DecisionIn, conn=Depends(get_conn),
           authority: str = Depends(current_authority)):
    _guard(cases_mod.reject_recall, conn, case_id, body.decided_by, authority, body.reason)
    return dict(cases_mod.get_case(conn, case_id))


@app.post("/cases/{case_id}/resubmit", summary="거절 후 보완해서 재상신")
def resubmit(case_id: int, body: ResubmitIn, conn=Depends(get_conn)):
    _guard(cases_mod.resubmit, conn, case_id, body.reason)
    return dict(cases_mod.get_case(conn, case_id))


# ---------- 승인 이후 ----------
@app.post("/cases/{case_id}/followups", summary="후속 작업 생성 + 같은 로트 추적 (회수 진행 상태에서만)")
def followups(case_id: int, conn=Depends(get_conn)):
    b, c, s = _data()
    ids = _guard(create_followup_tasks, conn, case_id, s, c)
    lots = _guard(apply_lot_trace, conn, case_id, b, c, s)
    return {"task_ids": ids, "lot_trace": jsonable_encoder(lots)}


@app.post("/cases/{case_id}/production-reply", summary="생산팀 재공급 가능 수량 회신(모의) -> 배분 계획")
def production_reply(case_id: int, body: ProductionReplyIn, conn=Depends(get_conn)):
    case = _guard(cases_mod.get_case, conn, case_id)
    product_id = next(x.product_id for x in _data()[0] if x.batch_id == case["batch_id"])
    r = _guard(record_production_reply, conn, case_id, body.available_qty, _priority(product_id))
    return jsonable_encoder(r)


@app.post("/cases/{case_id}/logistics-reply", summary="물류팀 출하 확인 회신(모의) -> 정보 부족 해소")
def logistics_reply(case_id: int, body: LogisticsReplyIn, conn=Depends(get_conn)):
    case = _guard(cases_mod.get_case, conn, case_id)
    product_id = next(x.product_id for x in _data()[0] if x.batch_id == case["batch_id"])
    r = _guard(record_logistics_reply, conn, case_id, body.customer_id, body.shipped,
               body.shipped_qty, _priority(product_id))
    return jsonable_encoder(r)


# ---------- 변경(언론 보도) ----------
@app.post("/news", summary="외부 언론 보도 재검증 (회수 근거가 아님)")
def news(body: NewsIn, conn=Depends(get_conn)):
    b, c, s = _data()
    extractor = make_gemini_extractor() if body.use_ai else rule_based_extractor
    r = _guard(review_news, conn, body.text, body.source, b, c, s,
               case_id=body.case_id, extractor=extractor)
    return jsonable_encoder(r)

# ---------- 정책 문서 근거 질의 (RAG) ----------

@app.post("/policy/ask", summary="정책 문서 근거 질의 (RAG). 회수 여부를 판단하지 않고 문서 근거만 설명")
def policy_ask(body: PolicyQuestionIn, conn=Depends(get_conn)):
    guard = check_question(body.question)
    if guard:                                   # 판단·실행 요청은 AI에 보내지 않는다
        result = guard_answer(guard, _judgement_for)
    else:
        result = ask_policy(body.question)
    record_policy_query(conn, body.question, result)    # 어떻게 처리됐는지 남긴다
    return result


# ---------- 감사 조회 ----------
@app.get("/audit", summary="감사 기록: 정책 질문 처리 내역과 권한 거부 시도")
def audit(limit: int = Query(50, ge=1, le=200), conn=Depends(get_conn)):
    return {"summary": audit_summary(conn),
            "policy_queries": _rows(list_policy_queries(conn, limit)),
            "denied_attempts": _rows(list_denied_attempts(conn, limit))}