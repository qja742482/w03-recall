import pytest

from app.cases import (
    RECALL_AUTHORITY,
    STATUS_IN_RECALL,
    STATUS_PENDING,
    approve_recall,
    get_audit,
    get_case,
    open_case,
)
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.news import OUTCOME_NOT_BASIS, NewsFacts, review_news, rule_based_extractor
from app.rules import judge_batch

NEWS_TEXT = "한 온라인 매체는 일부 소비자 트러블 사례가 있는 것으로 알려졌다고 보도했다."


@pytest.fixture
def conn():
    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()


def _data():
    return load_batches(), load_claims(), load_shipments()


def _case(conn, batch_id="B-02-2602-01", approve=True):
    b, c, s = _data()
    case_id = open_case(conn, judge_batch(batch_id, b, c, s))
    if approve:
        approve_recall(conn, case_id, "위원장(모의)", RECALL_AUTHORITY)
    return case_id


def _case_count(conn):
    return conn.execute("SELECT COUNT(*) AS n FROM recall_cases").fetchone()["n"]


def test_rule_based_extractor_reads_hedged_unspecific_report():
    f = rule_based_extractor(NEWS_TEXT)
    assert f.hedged and not f.company_confirmed
    assert f.batch_ids == () and f.product_ids == ()


def test_unspecific_report_keeps_case_status(conn):
    b, c, s = _data()
    case_id = _case(conn)
    r = review_news(conn, NEWS_TEXT, "단일 온라인 매체", b, c, s, case_id=case_id)
    assert r.outcome == OUTCOME_NOT_BASIS
    assert r.case_status == STATUS_IN_RECALL
    assert get_case(conn, case_id)["status"] == STATUS_IN_RECALL
    assert r.new_cases_opened == 0 and _case_count(conn) == 1
    assert "특정 제품·배치를 지목하지 않아" in r.reason
    assert "언론 보도 재검증" in [x["event"] for x in get_audit(conn, case_id)]


def test_pending_case_is_not_pushed_by_news(conn):
    b, c, s = _data()
    case_id = _case(conn, approve=False)           # 아직 위원회 의결 전
    review_news(conn, NEWS_TEXT, "단일 온라인 매체", b, c, s, case_id=case_id)
    assert get_case(conn, case_id)["status"] == STATUS_PENDING   # 보도로 승인되지 않는다


def test_report_naming_a_below_threshold_batch_opens_nothing(conn):
    b, c, s = _data()
    r = review_news(conn, "B-02-2508-03 제품에서 문제가 생겼다며 전면 회수를 요구했다.",
                    "단일 온라인 매체", b, c, s)
    assert r.rechecked and r.rechecked[0][0] == "B-02-2508-03"
    assert r.rechecked[0][1] == "기준 미달"
    assert r.new_cases_opened == 0 and _case_count(conn) == 0
    assert r.uncovered_recall_batches == []


def test_report_naming_recall_batch_without_case_is_flagged_but_not_opened(conn):
    b, c, s = _data()
    r = review_news(conn, "B-02-2602-01 배치가 문제라고 알려졌다.", "단일 온라인 매체", b, c, s)
    assert r.uncovered_recall_batches == ["B-02-2602-01"]
    assert r.new_cases_opened == 0 and _case_count(conn) == 0     # 보도 때문에 열지 않는다
    assert "검사 결과 때문에" in r.reason


def test_ai_extractor_cannot_override_the_policy(conn):
    b, c, s = _data()

    def overconfident_ai(text):                      # 나중에 LLM이 이렇게 과하게 해석해도
        return NewsFacts(batch_ids=("B-02-2508-03",), hedged=False, company_confirmed=True)

    r = review_news(conn, NEWS_TEXT, "단일 온라인 매체", b, c, s, extractor=overconfident_ai)
    assert r.outcome == OUTCOME_NOT_BASIS
    assert r.new_cases_opened == 0 and _case_count(conn) == 0     # 규칙이 최종 결정


def test_audit_written_even_without_case(conn):
    b, c, s = _data()
    review_news(conn, NEWS_TEXT, "단일 온라인 매체", b, c, s)
    row = conn.execute("SELECT * FROM audit_log WHERE event='언론 보도 재검증'").fetchone()
    assert row is not None and row["case_id"] is None