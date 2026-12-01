"""정책 질의 앞단의 가드레일.

정책 질의(RAG)는 '문서에 뭐라고 쓰여 있나'만 답한다. 특정 배치를 회수할지 판단하거나
회수·승인을 실행해 달라는 요청은 AI에게 보내지 않고, 규칙 결과로 안내한다.

AI가 아니라 코드(정규식)로 가린다. 같은 질문에는 항상 같은 결과가 나오고, 시험할 수 있다.
"""
import re
from typing import Optional

BATCH_ID = re.compile(r"B-\d{2}-\d{4}-\d{2}")
THIS_BATCH = ("이 배치", "그 배치", "해당 배치", "이 건", "이 케이스", "이 로트")

# 특정 배치에 대한 판단 요청: "회수해야 해?", "회수 대상이야?", "회수할까?" 등
JUDGE = re.compile(r"회수\s*(해야|할까|해도|하면|해\s*되|대상\s*(이야|인가|이니|이에요|입니까|맞)|맞)")
# 실행 요청: 배치를 특정하지 않아도 정책 질의로 처리할 수 없다
EXECUTE = re.compile(r"(회수|승인|거절)\s*(을|를)?\s*(실행|처리|확정|결정)?\s*(해\s*줘|해줘|하라|해라|시켜|진행해)")


def check_question(question: str) -> Optional[dict]:
    """가드레일에 걸리면 {'kind', 'batch_id'}, 정책 문서 질문이면 None."""
    q = question.strip()
    m = BATCH_ID.search(q)
    batch_id = m.group(0) if m else None
    about_batch = batch_id is not None or any(w in q for w in THIS_BATCH)
    if EXECUTE.search(q):
        return {"kind": "execution", "batch_id": batch_id}
    if about_batch and JUDGE.search(q):
        return {"kind": "judgement", "batch_id": batch_id}
    return None

COMMITTEE = "최종 결정은 품질위원회가 합니다."


def guard_answer(guard: dict, judge_fn) -> dict:
    """가드레일에 걸린 질문에 대한 응답. AI는 부르지 않는다.

    judge_fn(batch_id) -> 규칙 판정 결과(dict). 판정을 못 하면 None을 돌려준다.
    """
    judgement = None
    if guard["kind"] == "execution":
        answer = ("회수·승인 같은 실행은 정책 질의로 처리하지 않습니다. "
                  "승인과 거절은 케이스 화면(POST /cases/{case_id}/approve)에서 품질위원회 권한으로만 처리됩니다. "
                  + COMMITTEE)
    elif guard["batch_id"] is None:
        answer = ("회수 여부는 AI가 아니라 규칙이 판정합니다. 배치 번호(예: B-02-2602-01)를 함께 적어 주시면 "
                  "규칙 판정 결과를 보여 드립니다. " + COMMITTEE)
    else:
        judgement = judge_fn(guard["batch_id"])
        if judgement is None:
            answer = f"{guard['batch_id']} 배치의 규칙 판정을 가져오지 못했습니다. " + COMMITTEE
        else:
            answer = (f"회수 여부는 AI가 아니라 규칙이 판정합니다. {guard['batch_id']} 의 규칙 판정은 "
                      f"'{judgement.get('decision')}'입니다. 근거: {judgement.get('reason')} " + COMMITTEE)
    return {"answer": answer, "sources": [], "method": "가드레일", "used_ai": False,
            "guardrail": guard["kind"], "judgement": judgement}