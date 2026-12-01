from app.cases import STATUS_IN_RECALL, STATUS_PENDING
from app.policy_evidence import policy_evidence
from app.policy_rag import chunk_markdown

QUALITY = "# quality_policy — 품질정책 (회수 기준)\n- **회수 기준 수치**: 확정 불량률 10% 이상이면 회수 대상이다.\n"
CALC = "# 1.9 배치 불량률·회수 판정\nBatch Defect Rate = 규격이탈확정 수량 / 배치 수량\n"
# 첫 조각은 문구만 스치듯 언급하고, 둘째 조각이 진짜 권한표다 (지정 조각과 검색 결과가 갈리게 만든 문서)
AUTH = ("# 참고\n자금 약정 한도와 재무 약정 규정을 설명한다. 품질 회수 결정과는 직접 관련이 없다.\n\n"
        "# 의사결정 권한표\n품질 회수 결정은 어느 조직이 하는가: 품질 회수 결정 | 품질위원회\n")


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
    raise RuntimeError("limit")


def make_chunks():
    return (chunk_markdown(QUALITY, "quality_policy_cv.md")
            + chunk_markdown(CALC, "calculation_definitions.md")
            + chunk_markdown(AUTH, "approval_authority_policy.md"))


def by_topic(ev):
    return {e["topic"]: e for e in ev}


def test_search_picks_best_chunk_inside_the_designated_document():
    ev = by_topic(policy_evidence(STATUS_IN_RECALL, make_chunks(), embed=fake_embed, min_score=0.0))
    assert set(ev) == {"회수 기준", "불량률 계산", "승인 권한"}
    assert ev["승인 권한"]["found_by"] == "검색"
    assert ev["승인 권한"]["heading"] == "의사결정 권한표"       # 지정 조각(첫 조각)이 아니라 검색이 고른 조각
    assert ev["승인 권한"]["source"] == "approval_authority_policy.md"
    assert ev["회수 기준"]["score"] is not None


def test_falls_back_to_pinned_chunks_when_search_is_unavailable():
    ev = by_topic(policy_evidence(STATUS_IN_RECALL, make_chunks(), embed=broken_embed))
    assert set(ev) == {"회수 기준", "불량률 계산", "승인 권한"}     # 검색이 막혀도 근거는 나온다
    assert ev["승인 권한"]["found_by"].startswith("지정 조각")
    assert ev["승인 권한"]["heading"] == "참고"                    # 지정 문구가 처음 나오는 조각
    assert ev["승인 권한"]["score"] is None


def test_falls_back_when_score_is_below_threshold():
    ev = by_topic(policy_evidence(STATUS_IN_RECALL, make_chunks(), embed=fake_embed, min_score=2.0))
    assert all(e["found_by"].startswith("지정 조각") for e in ev.values())


def test_pending_case_shows_approval_authority_first():
    ev = policy_evidence(STATUS_PENDING, make_chunks(), embed=fake_embed, min_score=0.0)
    assert [e["topic"] for e in ev][0] == "승인 권한"


def test_missing_documents_are_skipped_without_error():
    assert policy_evidence(STATUS_PENDING, [], embed=fake_embed) == []
    only_quality = chunk_markdown(QUALITY, "quality_policy_cv.md")
    ev = policy_evidence(STATUS_PENDING, only_quality, embed=broken_embed)
    assert [e["topic"] for e in ev] == ["회수 기준"]


def test_search_never_leaves_the_designated_document():
    # 문구는 같지만 지정한 문서가 아니면 근거로 쓰지 않는다
    wrong_file = chunk_markdown(AUTH, "other_policy.md")
    assert policy_evidence(STATUS_PENDING, wrong_file, embed=fake_embed, min_score=0.0) == []


def test_case_detail_api_includes_policy_evidence(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as main
    monkeypatch.setattr(main, "DB_PATH", str(tmp_path / "test.db"))   # 진짜 DB를 건드리지 않음
    monkeypatch.setattr(main, "_policy_chunks", make_chunks)          # 진짜 문서 대신 시험용 문서
    monkeypatch.setattr(main, "policy_evidence",                      # 진짜 API 대신 '검색 불가' 상황
                        lambda status, chunks: policy_evidence(status, chunks, embed=broken_embed))
    client = TestClient(main.app)
    case_id = client.post("/cases", json={"batch_id": "B-02-2602-01"}).json()["case_id"]
    body = client.get(f"/cases/{case_id}").json()
    assert body["case"]["status"] == "승인 대기"
    assert [e["topic"] for e in body["policy_evidence"]][0] == "승인 권한"