"""승인·거절 API의 신원 확인 테스트.

요청 본문에 적은 권한은 믿지 않고, 헤더의 토큰으로 서버가 권한을 정한다.
샘플 데이터(sample/)로 돌리므로 원본 CSV가 없어도 통과한다.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main
from app.cases import get_audit, get_case, open_case
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.rules import judge_batch

DATA = Path(__file__).resolve().parent.parent / "sample" / "data"

pytestmark = pytest.mark.skipif(not DATA.exists(),
                                reason="sample/ 이 없습니다. python -m scripts.make_sample_data 로 만드세요")

QUALITY = "test-quality-token"
STAFF = "test-staff-token"


@pytest.fixture
def api(tmp_path, monkeypatch):
    db = str(tmp_path / "auth.db")
    monkeypatch.setattr(main, "DB_PATH", db)
    monkeypatch.setenv("W03_TOKEN_QUALITY", QUALITY)
    monkeypatch.setenv("W03_TOKEN_STAFF", STAFF)
    conn = connect(db)
    init_db(conn)
    b, c, s = load_batches(DATA), load_claims(DATA), load_shipments(DATA)
    case_id = open_case(conn, judge_batch("B-02-2602-01", b, c, s))
    conn.close()
    return TestClient(main.app), db, case_id


def _status(db, case_id):
    conn = connect(db)
    try:
        return get_case(conn, case_id)["status"]
    finally:
        conn.close()


def _events(db, case_id):
    conn = connect(db)
    try:
        return [a["event"] for a in get_audit(conn, case_id)]
    finally:
        conn.close()


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_no_token_is_denied_and_logged(api):
    client, db, case_id = api
    r = client.post(f"/cases/{case_id}/approve", json={"decided_by": "누군가"})
    assert r.status_code == 403
    assert _status(db, case_id) == "승인 대기"
    assert "권한 거부" in _events(db, case_id)


def test_body_authority_is_ignored(api):
    """본문에 '품질위원회'라고 적어도 소용없다 (예전 취약점)."""
    client, db, case_id = api
    r = client.post(f"/cases/{case_id}/approve",
                    json={"decided_by": "공격자", "authority": "품질위원회"})
    assert r.status_code == 403
    assert _status(db, case_id) == "승인 대기"


def test_wrong_token_is_denied(api):
    client, db, case_id = api
    r = client.post(f"/cases/{case_id}/approve", json={}, headers=_bearer("wrong-token"))
    assert r.status_code == 403
    assert _status(db, case_id) == "승인 대기"


def test_staff_token_cannot_approve_or_reject(api):
    client, db, case_id = api
    a = client.post(f"/cases/{case_id}/approve", json={}, headers=_bearer(STAFF))
    b = client.post(f"/cases/{case_id}/reject", json={"reason": "x"}, headers=_bearer(STAFF))
    assert a.status_code == 403 and b.status_code == 403
    assert _status(db, case_id) == "승인 대기"


def test_quality_token_can_approve(api):
    client, db, case_id = api
    r = client.post(f"/cases/{case_id}/approve", json={"decided_by": "위원장(모의)"},
                    headers=_bearer(QUALITY))
    assert r.status_code == 200
    assert _status(db, case_id) == "회수 진행"