import pytest

import app.policy_rag as rag
from app.policy_rag import NOT_FOUND, ask_policy, chunk_markdown, load_chunks, retrieve

DOC = """# 회수 기준
확정 불량 수량을 배치 생산 수량으로 나눈 불량률이 10% 이상이면 회수 대상이다.

# 승인 권한
회수 실행은 품질위원회가 의결한 뒤에만 가능하다.

# 외부 보도
언론 보도는 회수 판단의 근거가 아니며 규격 검사 결과가 우선한다.
"""


@pytest.fixture(autouse=True)
def clear_cache():
    rag._embed_cache.clear()


@pytest.fixture
def policy_dir(tmp_path):
    (tmp_path / "policy_a.md").write_text(DOC, encoding="utf-8")
    return tmp_path


def fake_embed(texts):                      # 글자쌍을 해시한 간단한 벡터 (네트워크 없이 검색 순서 확인용)
    out = []
    for t in texts:
        v = [0.0] * 128
        s = t.replace(" ", "").replace("\n", "")
        for i in range(len(s) - 1):
            v[hash(s[i:i + 2]) % 128] += 1.0
        out.append(v)
    return out


def broken_embed(texts):
    raise RuntimeError("no key")


def test_chunking_splits_by_heading_and_keeps_source():
    chunks = chunk_markdown(DOC, "policy_a.md")
    assert [c.heading for c in chunks] == ["회수 기준", "승인 권한", "외부 보도"]
    assert all(c.source == "policy_a.md" for c in chunks)


def test_long_section_is_split():
    long_doc = "# 긴 절\n" + "\n\n".join("문장입니다. " * 40 for _ in range(6))
    assert len(chunk_markdown(long_doc, "x.md")) > 1


def test_retrieves_the_matching_section_with_source(policy_dir):
    r = ask_policy("회수 실행은 누가 의결해야 하나요 품질위원회", policy_dir, embed=fake_embed,
        generate=lambda p: "판정: 근거있음\n품질위원회가 의결해야 합니다.", min_score=0.0)
    assert r["sources"][0]["heading"] == "승인 권한"
    assert r["sources"][0]["source"] == "policy_a.md" and r["used_ai"]


def test_prompt_contains_only_retrieved_context_and_forbids_new_judgement(policy_dir):
    seen = {}
    def gen(prompt):
        seen["p"] = prompt
        return "답"
    ask_policy("언론 보도는 회수 근거가 되나요", policy_dir, top_k=1, embed=fake_embed,
    generate=gen, min_score=0.0)
    assert "외부 보도" in seen["p"] and "승인 권한" not in seen["p"]
    assert "새로 판단하지 말고" in seen["p"]


def test_no_close_evidence_returns_not_found_without_calling_ai(policy_dir):
    called = []
    r = ask_policy("점심 메뉴 추천해 주세요", policy_dir, embed=broken_embed,
    generate=lambda p: called.append(1) or "x")
    assert r["answer"] == NOT_FOUND and r["sources"] == [] and not called


def test_embedding_failure_falls_back_to_keywords(policy_dir):
    r = ask_policy("회수 기준 불량률 10% 이상", policy_dir, embed=broken_embed,
        generate=lambda p: "판정: 근거있음\n10% 이상이면 회수 대상입니다.")
    assert r["method"].startswith("키워드 (임베딩 사용 불가")
    assert r["sources"][0]["heading"] == "회수 기준"


def test_generation_failure_still_returns_evidence(policy_dir):
    def boom(p):
        raise RuntimeError("503")
    r = ask_policy("회수 기준 불량률 10% 이상", policy_dir, embed=broken_embed, generate=boom)
    assert r["used_ai"] is False and r["sources"]
    assert "근거 원문" in r["answer"]


def test_empty_directory(tmp_path):
    assert ask_policy("회수 기준", tmp_path)["answer"] == NOT_FOUND


def test_ai_refusal_clears_irrelevant_sources(policy_dir):
    # AI가 "근거 없음"이라고 답하면, 점수만 간신히 넘은 관련 없는 출처도 화면에 보여주지 않는다
    r = ask_policy("회수 기준 불량률", policy_dir, embed=fake_embed,
    generate=lambda p: NOT_FOUND, min_score=0.0)
    assert r["answer"] == NOT_FOUND and r["sources"] == []

def test_api_rejects_empty_and_too_long_question():
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app)
    assert c.post("/policy/ask", json={"question": ""}).status_code == 422
    assert c.post("/policy/ask", json={"question": "가" * 301}).status_code == 422

def test_ai_answer_without_verdict_line_is_treated_as_refusal(policy_dir):
    # AI가 약속한 '판정:' 줄을 지키지 않으면(문구를 바꾸거나 중간에 끊기면) 안전하게 거절 처리한다
    for bad in ["[근거]에 답이 없습니다.", "근거", "회수 기준은 10%입니다."]:
        r = ask_policy("회수 기준 불량률", policy_dir, embed=fake_embed,
                       generate=lambda p, b=bad: b, min_score=0.0)
        assert r["answer"] == NOT_FOUND and r["sources"] == []


def test_verdict_line_is_removed_from_answer(policy_dir):
    r = ask_policy("회수 기준 불량률", policy_dir, embed=fake_embed, min_score=0.0,
                   generate=lambda p: "판정: 근거있음\n10% 이상이면 회수 대상입니다.")
    assert r["answer"] == "10% 이상이면 회수 대상입니다." and r["sources"]

def test_embeddings_are_saved_to_disk_and_reused(tmp_path, monkeypatch):
    calls = []

    def counting_embed(texts):
        calls.append(len(texts))
        return fake_embed(texts)

    monkeypatch.setattr(rag, "gemini_embed", counting_embed)      # 진짜 임베딩인 것처럼 취급
    monkeypatch.setattr(rag, "CACHE_PATH", tmp_path / "cache.json")
    (tmp_path / "p.md").write_text(DOC, encoding="utf-8")
    chunks = load_chunks(tmp_path)

    retrieve("회수 기준", chunks, embed=counting_embed)           # 조각 3개 + 질문 1개
    assert calls == [3, 1]
    rag._embed_cache.clear()                                      # 서버를 새로 켠 상황
    retrieve("회수 기준", chunks, embed=counting_embed)
    assert calls == [3, 1, 1]                                     # 조각은 파일에서 읽고, 질문만 호출


def test_fake_embedding_never_touches_disk_cache(policy_dir, monkeypatch):
    path = policy_dir / "cache.json"
    monkeypatch.setattr(rag, "CACHE_PATH", path)
    ask_policy("회수 기준", policy_dir, embed=fake_embed, generate=lambda p: "x", min_score=0.0)
    assert not path.exists()

def test_query_embedding_is_cached_only_when_requested(tmp_path, monkeypatch):
    calls = []

    def counting_embed(texts):
        calls.append(len(texts))
        return fake_embed(texts)

    monkeypatch.setattr(rag, "gemini_embed", counting_embed)
    monkeypatch.setattr(rag, "CACHE_PATH", tmp_path / "cache.json")
    (tmp_path / "p.md").write_text(DOC, encoding="utf-8")
    chunks = load_chunks(tmp_path)

    retrieve("회수 기준", chunks, embed=counting_embed, cache_query=True)     # 조각 3개 + 질문 1개
    retrieve("회수 기준", chunks, embed=counting_embed, cache_query=True)     # 질문도 파일에서 읽음
    assert calls == [3, 1]
    retrieve("자유 질문", chunks, embed=counting_embed)                       # 기본값: 사용자 질문은 저장하지 않음
    retrieve("자유 질문", chunks, embed=counting_embed)
    assert calls == [3, 1, 1, 1]
    assert len(rag._load_disk_cache()) == 3 + 1                               # 조각 3개 + 정해진 질문 1개