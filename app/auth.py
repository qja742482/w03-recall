"""승인·거절 요청의 신원(권한)을 서버가 정한다.

요청 본문에 적힌 권한은 믿지 않는다. 헤더의 토큰을 서버가 가진 토큰과 비교해
'이 요청자는 어떤 권한인가'를 결정한다. 토큰은 .env 에만 두고 저장소에 올리지 않는다.
"""
import hmac
import os
from pathlib import Path
from typing import Optional

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

_bearer = HTTPBearer(auto_error=False, description="역할별 토큰 (.env 에 설정)")
ENV_FILE = Path(__file__).resolve().parent.parent / ".env"

# 환경변수 이름 -> 그 토큰이 가리키는 권한 주체
TOKEN_ROLES = {
    "W03_TOKEN_QUALITY": "품질위원회",
    "W03_TOKEN_STAFF": "담당자",
}
UNAUTHENTICATED = "미인증"


def _env_value(name: str) -> Optional[str]:
    """환경변수를 먼저 보고, 없으면 .env 파일에서 찾는다."""
    value = os.environ.get(name)
    if value:
        return value
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith(name + "="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return None


def authority_from_token(token: Optional[str]) -> str:
    """토큰으로 권한 주체를 정한다. 모르는 토큰이면 '미인증'."""
    if not token:
        return UNAUTHENTICATED
    found = UNAUTHENTICATED
    for env_name, role in TOKEN_ROLES.items():
        expected = _env_value(env_name)
        if expected and hmac.compare_digest(token.encode(), expected.encode()):
            found = role
    return found


def current_authority(
    cred: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> str:
    return authority_from_token(cred.credentials if cred else None)