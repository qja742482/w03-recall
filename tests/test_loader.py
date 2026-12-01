from app.loader import load_batches, load_claims, load_shipments


def test_row_counts():
    assert len(load_batches()) == 480
    assert len(load_claims()) == 165
    assert len(load_shipments()) == 1431


def test_batch_values_are_typed():
    batches = {b.batch_id: b for b in load_batches()}
    b = batches["B-02-2602-01"]
    assert b.produced_qty == 150745      # 문자열이 아니라 숫자
    assert b.qc_result == "보류"
    assert b.product_id == "PL-02"


def test_defect_confirmed_is_bool():
    claims = load_claims()
    assert all(isinstance(c.defect_confirmed, bool) for c in claims)
    assert sum(c.defect_confirmed for c in claims) == 64   # True 64건, False 101건


def test_source_row_points_to_original_line():
    first = load_claims()[0]
    assert first.claim_id == "QC-00001"
    assert first.source_row == 2     # 헤더가 1번 줄, 첫 데이터가 2번 줄