import pytest

from app.audit import list_policy_queries, outcome_of, record_policy_query
from app.db import connect, init_db
from app.policy_rag import NOT_FOUND


@pytest.fixture
def conn():
    c = connect(":memory:")
    init_db(c)
    yield c
    c.close()


def test_outcome_is_classified_into_four_kinds():
    assert outcome_of({"guardrail": "judgement", "answer": "x", "used_ai": False}) == "가드레일"
    assert outcome_of({"answer": NOT_FOUND, "used_ai": False}) == "근거 없음"
    assert outcome_of({"answer": "원문", "used_ai": False}) == "원문만(AI 불가)"
    assert outcome_of({"answer": "답", "used_ai": True}) == "답변"


def test_record_and_list_newest_first(conn):
    record_policy_query(conn, "회수 기준이 뭐야?",
                        {"answer": "10%", "used_ai": True, "method": "임베딩", "sources": [{}, {}]})
    record_policy_query(conn, "B-02-2602-01 회수해야 해?",
                        {"answer": "규칙 판정", "used_ai": False, "method": "가드레일",
                         "sources": [], "guardrail": "judgement"})
    rows = list_policy_queries(conn)
    assert [r["outcome"] for r in rows] == ["가드레일", "답변"]          # 최신이 먼저
    assert rows[0]["guardrail"] == "judgement" and rows[0]["source_count"] == 0
    assert rows[1]["question"] == "회수 기준이 뭐야?" and rows[1]["source_count"] == 2
    assert rows[1]["used_ai"] == 1


def test_recording_failure_never_breaks_the_answer():
    c = connect(":memory:")                      # init_db를 하지 않아 테이블이 없다
    record_policy_query(c, "q", {"answer": "a", "used_ai": True, "sources": []})   # 예외 없이 지나가야 함
    c.close()


def test_limit_is_applied(conn):
    for i in range(5):
        record_policy_query(conn, f"q{i}", {"answer": NOT_FOUND, "used_ai": False, "sources": []})
    assert len(list_policy_queries(conn, limit=3)) == 3


from app.audit import audit_summary, list_denied_attempts


def test_summary_counts_outcomes_and_denied_attempts(conn):
    from app.cases import approve_recall, open_case
    from app.loader import load_batches, load_claims, load_shipments
    from app.rules import judge_batch

    record_policy_query(conn, "a", {"answer": "x", "used_ai": True, "sources": []})
    record_policy_query(conn, "b", {"answer": "x", "used_ai": True, "sources": []})
    record_policy_query(conn, "c", {"answer": NOT_FOUND, "used_ai": False, "sources": []})
    j = judge_batch("B-02-2602-01", load_batches(), load_claims(), load_shipments())
    case_id = open_case(conn, j)
    with pytest.raises(PermissionError):
        approve_recall(conn, case_id, decided_by="영업팀장", authority="영업팀")
    assert audit_summary(conn) == {"policy_queries_total": 3,
                                   "by_outcome": {"답변": 2, "근거 없음": 1},
                                   "denied_attempts_total": 1}
    denied = list_denied_attempts(conn)
    assert len(denied) == 1 and "영업팀장" in denied[0]["detail"] and denied[0]["case_id"] == case_id


def test_summary_is_zero_when_empty(conn):
    assert audit_summary(conn) == {"policy_queries_total": 0, "by_outcome": {}, "denied_attempts_total": 0}


def test_api_audit_endpoint(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(main, "ask_policy",
                        lambda q: {"answer": "문서 답변", "sources": [], "method": "임베딩", "used_ai": True})
    client = TestClient(main.app)
    client.post("/policy/ask", json={"question": "회수 기준이 뭐야?"})
    client.post("/policy/ask", json={"question": "회수 승인 처리해줘"})
    body = client.get("/audit").json()
    assert body["summary"]["policy_queries_total"] == 2
    assert body["summary"]["by_outcome"] == {"답변": 1, "가드레일": 1}
    assert [q["question"] for q in body["policy_queries"]] == ["회수 승인 처리해줘", "회수 기준이 뭐야?"]
    assert body["denied_attempts"] == []
    assert client.get("/audit?limit=0").status_code == 422            # 범위를 벗어난 limit은 거절