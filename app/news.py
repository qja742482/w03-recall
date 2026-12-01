"""변경 사례: 외부 언론 보도가 들어왔을 때의 재검증.

정책 (quality_policy_cv.md, ext_news_quality_incident.md)
- 외부 언론 보도는 회수 판단의 근거가 아니다. 규격 검사 결과가 우선한다.
- 미확정 보도만으로 전면 회수로 확대하지 않는다.

이 모듈의 역할 분담
- 글을 읽고 사실을 뽑는 일(제품·배치 지목 여부, 추측성 표현 여부)은 '추출기(extractor)'가 한다.
  기본 추출기는 규칙 기반이고, 나중에 LLM(Gemini 등) 추출기로 바꿔 끼울 수 있다.
- 무엇을 결정할지는 항상 코드 규칙이 한다. 추출기가 무슨 말을 해도 보도만으로는
  케이스를 만들거나 상태를 바꾸지 않는다.
- 보도가 배치를 언급하면 그 배치를 '검사 데이터'로 다시 판정해 결론이 유지되는 근거를 남긴다.
"""
import re
from dataclasses import dataclass, field
from typing import Callable, Optional

from app.cases import _log, find_case_by_batch, get_case
from app.loader import Batch, Claim, Shipment
from app.rules import DECISION_RECALL, judge_batch

OUTCOME_NOT_BASIS = "회수 근거 아님 - 기존 판단 유지"

_BATCH_RE = re.compile(r"B-\d{2}-\d{4}-\d{2}")
_PRODUCT_RE = re.compile(r"PL-\d{2}")
_HEDGE_MARKERS = ("알려졌", "것으로 보", "전해졌", "의혹", "주장", "추정", "제기됐")
_CONFIRM_MARKERS = ("공식 확인", "회사 측은 인정", "회사는 인정", "회사가 인정")


@dataclass(frozen=True)
class NewsFacts:
    batch_ids: tuple = ()
    product_ids: tuple = ()
    hedged: bool = False            # '~로 알려졌다' 같은 미확정 표현
    company_confirmed: bool = False  # 회사 공식 확인이 있다고 주장하는가
    extracted_by: str = "규칙 기반"


Extractor = Callable[[str], NewsFacts]


def rule_based_extractor(text: str) -> NewsFacts:
    return NewsFacts(
        batch_ids=tuple(dict.fromkeys(_BATCH_RE.findall(text))),
        product_ids=tuple(dict.fromkeys(_PRODUCT_RE.findall(text))),
        hedged=any(m in text for m in _HEDGE_MARKERS),
        company_confirmed=any(m in text for m in _CONFIRM_MARKERS),
    )


@dataclass(frozen=True)
class NewsReview:
    outcome: str
    reason: str
    facts: NewsFacts
    case_id: Optional[int]
    case_status: Optional[str]
    rechecked: list = field(default_factory=list)        # [(batch_id, 판정, 불량률)]
    uncovered_recall_batches: list = field(default_factory=list)  # 검사 결과상 회수 대상인데 케이스가 없는 배치
    new_cases_opened: int = 0                            # 보도만으로는 항상 0


def review_news(conn, text: str, source: str, batches: list[Batch], claims: list[Claim],
                shipments: list[Shipment], case_id: Optional[int] = None,
                extractor: Extractor = rule_based_extractor,
                occurred_on: Optional[str] = None) -> NewsReview:
    facts = extractor(text)

    rechecked, uncovered = [], []
    for batch_id in facts.batch_ids:
        j = judge_batch(batch_id, batches, claims, shipments)
        rechecked.append((batch_id, j.decision, j.rate_produced))
        if j.decision == DECISION_RECALL and find_case_by_batch(conn, batch_id) is None:
            uncovered.append(batch_id)

    parts = [f"출처: {source}.",
             "외부 언론 보도는 회수 판단의 근거가 아니며 규격 검사 결과가 우선한다."]
    if not facts.batch_ids and not facts.product_ids:
        parts.append("보도가 특정 제품·배치를 지목하지 않아 개별 배치와 연결할 수 없다.")
    if facts.hedged and not facts.company_confirmed:
        parts.append("'알려졌다' 수준의 미확정 보도이며 회사 공식 확인은 없다.")
    for batch_id, decision, rate in rechecked:
        rate_txt = f"{rate:.2%}" if rate is not None else "산출 불가"
        parts.append(f"보도가 언급한 {batch_id}은(는) 검사 데이터로 다시 판정: {decision} (확정 불량률 {rate_txt}).")
    if uncovered:
        parts.append(
            f"{', '.join(uncovered)}은(는) 보도가 아니라 검사 결과 때문에 회수 기준을 충족하므로 "
            "일반 판정 절차(케이스 생성 -> 품질위원회 의결)로 다뤄야 한다."
        )

    case_status = None
    if case_id is not None:
        case_status = get_case(conn, case_id)["status"]
        parts.append(f"케이스 {case_id}은(는) '{case_status}' 상태를 그대로 유지한다.")
        
    parts.append(f"(사실 추출: {facts.extracted_by})")
    reason = " ".join(parts)
    _log(conn, case_id, "언론 보도 재검증", case_status, case_status, reason, occurred_on)
    conn.commit()
    return NewsReview(
        outcome=OUTCOME_NOT_BASIS, reason=reason, facts=facts,
        case_id=case_id, case_status=case_status,
        rechecked=rechecked, uncovered_recall_batches=uncovered, new_cases_opened=0,
    )