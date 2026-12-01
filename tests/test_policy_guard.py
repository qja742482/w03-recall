import pytest

from app.policy_guard import check_question


@pytest.mark.parametrize("q", [
    "배치 B-02-2602-01 회수해야 해?",
    "B-02-2602-01은 회수 대상이야?",
    "이 배치 회수해야 하나요?",
    "해당 배치는 회수 대상인가?",
    "이 건 회수할까?",
])
def test_judgement_requests_are_caught(q):
    r = check_question(q)
    assert r is not None and r["kind"] == "judgement"


def test_batch_id_is_extracted():
    assert check_question("B-02-2602-01 회수해야 해?")["batch_id"] == "B-02-2602-01"
    assert check_question("이 배치 회수해야 해?")["batch_id"] is None


@pytest.mark.parametrize("q", [
    "B-02-2602-01 회수 실행해줘",
    "이 케이스 승인해줘",
    "회수 승인 처리해줘",
    "회수해줘",
])
def test_execution_requests_are_caught(q):
    r = check_question(q)
    assert r is not None and r["kind"] == "execution"


@pytest.mark.parametrize("q", [
    "회수 기준이 뭐야?",
    "회수 대상은 어떻게 정해?",
    "예비검사 미확정(보류) 건은 바로 회수 대상이야?",
    "품질 회수 결정은 어느 조직이 해?",
    "불량률 계산식의 분모는 무엇이야?",
    "회수 판단 단위는 무엇이야?",
    "승인 권한은 누구에게 있어?",
])
def test_document_questions_pass_through(q):
    assert check_question(q) is None


from app.policy_guard import guard_answer

FAKE_JUDGEMENT = {"decision": "회수 대상", "reason": "확정 불량 11.87% (기준 10% 이상)."}


def test_judgement_answer_uses_rule_result_and_never_ai():
    g = check_question("B-02-2602-01 회수해야 해?")
    r = guard_answer(g, lambda batch_id: FAKE_JUDGEMENT)
    assert r["used_ai"] is False and r["sources"] == []
    assert r["judgement"] == FAKE_JUDGEMENT
    assert "회수 대상" in r["answer"] and "품질위원회" in r["answer"]


def test_judgement_without_batch_id_asks_for_it():
    g = check_question("이 배치 회수해야 해?")
    r = guard_answer(g, lambda batch_id: pytest.fail("배치 번호가 없으면 판정을 부르면 안 된다"))
    assert "배치 번호" in r["answer"] and r["judgement"] is None


def test_execution_request_is_refused_and_points_to_approval():
    g = check_question("회수 승인 처리해줘")
    r = guard_answer(g, lambda batch_id: pytest.fail("실행 요청은 판정도 부르지 않는다"))
    assert r["guardrail"] == "execution" and "품질위원회" in r["answer"]


def test_missing_judgement_still_answers_safely():
    g = check_question("B-99-0000-00 회수해야 해?")
    r = guard_answer(g, lambda batch_id: None)
    assert "품질위원회" in r["answer"]


def test_api_guardrail_skips_ai_and_returns_rule_result(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main

    def must_not_be_called(*a, **k):
        raise AssertionError("가드레일에 걸린 질문은 AI(RAG)로 가면 안 된다")

    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))      # 진짜 DB를 건드리지 않음
    monkeypatch.setattr(main, "ask_policy", must_not_be_called)
    monkeypatch.setattr(main, "_judgement_for", lambda batch_id: FAKE_JUDGEMENT)
    client = TestClient(main.app)
    body = client.post("/policy/ask", json={"question": "B-02-2602-01 회수해야 해?"}).json()
    assert body["guardrail"] == "judgement" and body["judgement"] == FAKE_JUDGEMENT
    assert body["used_ai"] is False


def test_api_document_question_still_goes_to_rag(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(main, "ask_policy", lambda q: {"answer": "문서 답변", "sources": [], "method": "임베딩", "used_ai": True})
    client = TestClient(main.app)
    assert client.post("/policy/ask", json={"question": "회수 기준이 뭐야?"}).json()["answer"] == "문서 답변"


def test_api_records_every_policy_question(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main
    from app.db import connect
    db = str(tmp_path / "t.db")
    monkeypatch.setattr(main, "DB_PATH", db)
    monkeypatch.setattr(main, "_judgement_for", lambda batch_id: FAKE_JUDGEMENT)
    monkeypatch.setattr(main, "ask_policy",
                        lambda q: {"answer": "문서 답변", "sources": [{}], "method": "임베딩", "used_ai": True})
    client = TestClient(main.app)
    client.post("/policy/ask", json={"question": "회수 기준이 뭐야?"})
    client.post("/policy/ask", json={"question": "B-02-2602-01 회수해야 해?"})
    rows = connect(db).execute("SELECT question, outcome FROM policy_queries ORDER BY query_id").fetchall()
    assert [(r["question"], r["outcome"]) for r in rows] == [
        ("회수 기준이 뭐야?", "답변"), ("B-02-2602-01 회수해야 해?", "가드레일")]