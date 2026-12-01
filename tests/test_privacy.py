"""질문 속 개인정보가 기록에 원문으로 남지 않는지 확인한다."""
from app.audit import list_policy_queries, record_policy_query
from app.db import connect, init_db
from app.privacy import mask_pii


def test_phone_is_masked():
    assert mask_pii("번호는 010-1234-5678 입니다") == "번호는 010-****-5678 입니다"
    assert mask_pii("01012345678") == "010****5678"
    assert mask_pii("02-123-4567") == "02-***-4567"


def test_email_is_masked():
    assert mask_pii("hong@example.com") == "h***@example.com"
    assert mask_pii("메일은hong.gildong@mail.co.kr로") == "메일은h***@mail.co.kr로"


def test_resident_number_is_masked():
    assert mask_pii("901234-1234567") == "******-*******"


def test_business_numbers_are_not_touched():
    for text in ["B-02-2602-01 회수 기준이 뭐야?", "생산 150745개 중 17900개",
                 "기준일 2026-07-01", "LOT-B-2602-P 로트", "불량률 11.87%"]:
        assert mask_pii(text) == text


def test_non_string_and_empty_pass_through():
    assert mask_pii("") == ""
    assert mask_pii(None) is None


def test_stored_question_is_masked():
    conn = connect(":memory:")
    init_db(conn)
    q = "내 번호 010-1234-5678, 메일 hong@example.com 인데 회수 기준이 뭐야?"
    record_policy_query(conn, q, {"answer": "x", "used_ai": False})
    saved = list_policy_queries(conn)[0]["question"]
    assert "010-1234-5678" not in saved and "hong@example.com" not in saved
    assert "010-****-5678" in saved and "h***@example.com" in saved
    assert "회수 기준이 뭐야?" in saved            # 일반 내용은 그대로