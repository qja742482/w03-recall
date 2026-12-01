import json

import pytest

from app.ai_extractor import make_gemini_extractor
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.news import OUTCOME_NOT_BASIS, review_news

TEXT = "한 매체는 B-02-2508-03 제품에 문제가 있는 것으로 알려졌다고 보도했다."


@pytest.fixture
def conn():
    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()


def _fake(payload):
    return lambda prompt: payload if isinstance(payload, str) else json.dumps(payload)


def test_valid_response_is_used():
    ex = make_gemini_extractor(_fake({"batch_ids": ["B-02-2508-03"], "product_ids": [],
                                      "hedged": True, "company_confirmed": False}))
    f = ex(TEXT)
    assert f.extracted_by == "Gemini"
    assert f.batch_ids == ("B-02-2508-03",) and f.hedged and not f.company_confirmed


def test_invented_codes_are_dropped():
    ex = make_gemini_extractor(_fake({"batch_ids": ["B-02-2602-01", "B-02-2508-03", "나쁜형식"],
                                      "product_ids": ["PL-02"], "hedged": True,
                                      "company_confirmed": False}))
    f = ex(TEXT)
    assert f.batch_ids == ("B-02-2508-03",)     # 원문에 없는 B-02-2602-01 은 제거
    assert f.product_ids == ()                  # 원문에 없는 PL-02 도 제거


def test_non_boolean_flags_do_not_count_as_true():
    ex = make_gemini_extractor(_fake({"batch_ids": [], "hedged": "yes", "company_confirmed": 1}))
    f = ex(TEXT)
    assert f.hedged is False and f.company_confirmed is False


def test_bad_json_falls_back_to_rules():
    f = make_gemini_extractor(_fake("이건 JSON이 아님"))(TEXT)
    assert f.extracted_by.startswith("규칙 기반 (AI 사용 불가")
    assert f.batch_ids == ("B-02-2508-03",)     # 규칙 기반이 원문에서 직접 뽑음


def test_call_failure_falls_back_to_rules():
    def boom(prompt):
        raise RuntimeError("GEMINI_API_KEY 가 없습니다.")
    f = make_gemini_extractor(boom)(TEXT)
    assert f.extracted_by.startswith("규칙 기반 (AI 사용 불가")


def test_ai_cannot_turn_a_report_into_a_recall(conn):
    b, c, s = load_batches(), load_claims(), load_shipments()
    overconfident = make_gemini_extractor(_fake({"batch_ids": ["B-02-2508-03"], "hedged": False,
                                                 "company_confirmed": True}))
    r = review_news(conn, TEXT, "단일 온라인 매체", b, c, s, extractor=overconfident)
    assert r.outcome == OUTCOME_NOT_BASIS and r.new_cases_opened == 0
    assert "사실 추출: Gemini" in r.reason          # 이력에 AI 사용이 남는다
    assert conn.execute("SELECT COUNT(*) AS n FROM recall_cases").fetchone()["n"] == 0