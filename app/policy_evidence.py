"""케이스 상세에 붙이는 정책 근거.

회수 판정은 규칙(rules.py)이 하고, 이 모듈은 그 판정에 쓰이는 정책 문서의 근거 조각을
'보여 주기만' 한다. AI가 답을 쓰지 않는다.

찾는 방법 (역할 분담)
- 어느 정책 문서를 볼지는 규칙이 정한다 (EVIDENCE_SPEC).
- 그 문서 안에서 어느 조각이 근거인지는 검색(임베딩)이 정한다.
- 검색이 안 되면(호출 한도, 점수 미달) 미리 지정한 조각으로 되돌아간다. 근거는 항상 나온다.
- 문서에서 아무것도 찾지 못하면 그 항목만 건너뛴다. 케이스 조회가 실패하면 안 된다.
"""
from typing import Callable

from app.cases import STATUS_PENDING
from app.policy_rag import Chunk, gemini_embed, retrieve

MIN_SCORE = 0.62

# (주제, 문서 파일, 검색 질문, 지정 조각을 찾는 문구, 왜 보여 주는가)
EVIDENCE_SPEC = [
    ("회수 기준", "quality_policy_cv.md", "회수 기준 불량률은 몇 퍼센트인가", "회수 기준 수치",
     "배치 단위 확정 불량률이 기준 이상이면 회수 대상이라는 정책"),
    ("불량률 계산", "calculation_definitions.md", "배치 불량률은 어떻게 계산하는가", "Batch Defect Rate",
     "이 케이스의 불량률을 계산하는 정의"),
    ("승인 권한", "approval_authority_policy.md", "품질 회수 결정은 어느 조직이 하는가", "품질 회수 결정",
     "회수 실행은 품질위원회가 결정한다는 권한 규정"),
]


def _pick(source, query, pinned_phrase, chunks, embed, min_score):
    scoped = [c for c in chunks if c.source == source]      # 규칙이 정한 문서 안에서만 찾는다
    if not scoped:
        return None
    hits, method = retrieve(query, scoped, top_k=1, embed=embed, cache_query=True)
    if method == "임베딩" and hits and hits[0].score >= min_score:
        return hits[0].chunk, "검색", round(hits[0].score, 3)
    chunk = next((c for c in scoped if pinned_phrase in c.text), None)
    if chunk is None:
        return None
    return chunk, "지정 조각 (검색 불가 또는 점수 미달)", None


def policy_evidence(status: str, chunks: list[Chunk], embed: Callable = gemini_embed,
                    min_score: float = MIN_SCORE) -> list[dict]:
    found = []
    for topic, source, query, pinned_phrase, why in EVIDENCE_SPEC:
        picked = _pick(source, query, pinned_phrase, chunks, embed, min_score)
        if picked is None:
            continue
        chunk, how, score = picked
        found.append({"topic": topic, "why": why, "source": chunk.source, "heading": chunk.heading,
                      "text": chunk.text, "found_by": how, "score": score})
    if status == STATUS_PENDING:           # 승인을 기다리는 중이면 승인 권한 근거를 맨 앞에
        found.sort(key=lambda e: e["topic"] != "승인 권한")
    return found