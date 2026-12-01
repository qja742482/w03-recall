"""저장하기 전에 개인정보를 가린다. 전화번호, 이메일, 주민등록번호 모양을 찾아 일부를 별표로 바꾼다.

정책 질문은 감사 기록(policy_queries)에 남는다. 사용자가 질문에 개인정보를 적어도
기록에는 원문이 남지 않게 하려는 것이다. 완벽한 탐지가 아니라 흔한 모양을 막는 장치다.
"""
import re

# 주민등록번호 모양: 앞 6자리 + 뒤 7자리 (뒤 첫 자리 1~4)
_RRN = re.compile(r"(?<!\d)\d{6}[-\s]?[1-4]\d{6}(?!\d)")
# 전화번호: 010-1234-5678, 01012345678, 02-123-4567 등. 앞뒤에 숫자가 붙어 있으면 제외
_PHONE = re.compile(r"(?<!\d)(0\d{1,2})([-.\s]?)(\d{3,4})([-.\s]?)(\d{4})(?!\d)")
# 이메일 (영문 기준). 앞의 한글 조사가 붙어도 영문 부분만 잡는다
_EMAIL = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")


def _mask_phone(m: re.Match) -> str:
    return m.group(1) + m.group(2) + "*" * len(m.group(3)) + m.group(4) + m.group(5)


def mask_pii(text):
    """문자열 안의 개인정보를 가려서 돌려준다. 문자열이 아니거나 비어 있으면 그대로 돌려준다."""
    if not text or not isinstance(text, str):
        return text
    text = _RRN.sub("******-*******", text)
    text = _PHONE.sub(_mask_phone, text)
    text = _EMAIL.sub(lambda m: m.group(1) + "***@" + m.group(2), text)
    return text