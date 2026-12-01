"""운영 중 AI의 역할: 보도 문장을 읽고 '사실'만 뽑는다 (Gemini).

AI가 하는 일  : 글에서 제품·배치 지목 여부, 추측성 표현 여부, 회사 확인 주장 여부를 구조화한다.
AI가 하지 않는 일: 회수 여부 판단, 케이스 생성, 상태 변경. 이것은 규칙(코드)과 품질위원회의 몫이다.

안전장치
- AI가 말한 배치·제품 코드는 '원문에 실제로 있는 것'만 인정한다 (지어낸 코드 제거).
- 키가 없거나, 호출이 실패하거나, 응답이 JSON이 아니면 규칙 기반 추출기로 되돌아간다.
- 어떤 추출기를 썼는지는 NewsFacts.extracted_by 로 이력에 남는다.
"""
import json
import os
import re
from pathlib import Path
from typing import Callable, Optional

from app.news import NewsFacts, rule_based_extractor

DEFAULT_MODEL = "gemini-3.5-flash-lite"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
_BATCH_RE = re.compile(r"^B-\d{2}-\d{4}-\d{2}$")
_PRODUCT_RE = re.compile(r"^PL-\d{2}$")

PROMPT = """다음은 외부 언론 보도 문장이다. 아래 항목만 JSON 으로 답하라. 설명은 쓰지 마라.
- batch_ids: 문장에 직접 적힌 배치 코드 목록 (예: B-02-2602-01). 없으면 [].
- product_ids: 문장에 직접 적힌 제품 코드 목록 (예: PL-02). 없으면 [].
- hedged: '알려졌다', '~로 보인다' 같은 미확정·추측 표현이면 true.
- company_confirmed: 회사가 공식 확인·인정했다고 적혀 있으면 true.
문장에 없는 코드를 추측해서 만들지 마라.

보도 문장:
{text}
"""


def _load_dotenv(path: Optional[Path] = None) -> None:
    """프로젝트 루트의 .env 를 읽어 환경변수에 넣는다 (이미 있는 값은 덮어쓰지 않는다)."""
    path = path or Path(__file__).resolve().parent.parent / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def call_gemini(prompt: str) -> str:
    """Gemini REST 호출. 응답의 텍스트(JSON 문자열)를 돌려준다. 실패하면 예외."""
    import httpx

    _load_dotenv()
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError("GEMINI_API_KEY 가 없습니다.")
    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL)
    resp = httpx.post(
        ENDPOINT.format(model=model),
        headers={"x-goog-api-key": key},
        json={
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        },
        timeout=20.0,
    )
    resp.raise_for_status()
    return resp.json()["candidates"][0]["content"]["parts"][0]["text"]


def _clean_codes(values, pattern, text) -> tuple:
    """형식이 맞고 원문에 실제로 있는 코드만 남긴다."""
    if not isinstance(values, list):
        return ()
    kept = [v for v in values if isinstance(v, str) and pattern.match(v) and v in text]
    return tuple(dict.fromkeys(kept))


def make_gemini_extractor(call: Callable[[str], str] = call_gemini):
    """call 을 바꿔 끼우면 네트워크 없이 테스트할 수 있다."""

    def extractor(text: str) -> NewsFacts:
        try:
            data = json.loads(call(PROMPT.format(text=text)))
            if not isinstance(data, dict):
                raise ValueError("JSON 객체가 아님")
            return NewsFacts(
                batch_ids=_clean_codes(data.get("batch_ids"), _BATCH_RE, text),
                product_ids=_clean_codes(data.get("product_ids"), _PRODUCT_RE, text),
                hedged=data.get("hedged") is True,
                company_confirmed=data.get("company_confirmed") is True,
                extracted_by="Gemini",
            )
        except Exception as e:                       # 키 없음·네트워크·형식 오류 모두 규칙 기반으로 복귀
            fallback = rule_based_extractor(text)
            return NewsFacts(
                batch_ids=fallback.batch_ids, product_ids=fallback.product_ids,
                hedged=fallback.hedged, company_confirmed=fallback.company_confirmed,
                extracted_by=f"규칙 기반 (AI 사용 불가: {type(e).__name__})",
            )

    return extractor