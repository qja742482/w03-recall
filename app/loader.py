"""원본 CSV 읽기.

- 원본 파일은 읽기만 하고 절대 수정하지 않는다 (A05: 원본 보존).
- 모든 행에 source_file / source_row 를 남겨, 나중에 원본의 몇 번째 줄인지 추적할 수 있게 한다.
- CSV 형식: UTF-8, 첫 줄 헤더, 구분자는 쉼표가 아니라 파이프(|).
"""
import csv
import os
from dataclasses import dataclass
from pathlib import Path

DATA_DIR = Path(os.environ.get("W03_DATA_DIR")
                or Path(__file__).resolve().parent.parent / "data" / "original")

BATCH_FILE = "prod_batch_log_cv.csv"
CLAIM_FILE = "qc_claims_cv.csv"
SHIPMENT_FILE = "shipment_batch_link_cv.csv"


@dataclass(frozen=True)
class Batch:
    batch_id: str
    product_id: str
    production_line: str
    production_date: str
    produced_qty: int
    input_lot_ids: str
    qc_result: str  # 합격 / 보류
    source_file: str
    source_row: int


@dataclass(frozen=True)
class Claim:
    claim_id: str
    claim_date: str
    customer_id: str
    product_id: str
    batch_id: str
    lot_id: str
    claim_type: str
    defect_confirmed: bool  # 규격이탈 '확정' 여부 (문자열 'True'/'False' -> bool)
    qty_affected: int
    status: str
    source_file: str
    source_row: int


@dataclass(frozen=True)
class Shipment:
    shipment_id: str
    batch_id: str
    customer_id: str
    product_id: str
    order_date: str
    ship_date: str
    shipped_qty: int
    source_file: str
    source_row: int


def _read_rows(path: Path):
    """CSV를 (줄 번호, 딕셔너리)로 돌려준다. 줄 번호는 헤더가 1번이라 첫 데이터가 2번."""
    if not path.exists():
        raise FileNotFoundError(
            f"{path} 파일이 없습니다. data/original/ 폴더에 원본 CSV를 넣었는지 확인하세요."
        )
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter="|")
        for row_no, row in enumerate(reader, start=2):
            yield row_no, row


def _to_bool(value: str) -> bool:
    if value == "True":
        return True
    if value == "False":
        return False
    raise ValueError(f"defect_confirmed 값이 True/False가 아닙니다: {value!r}")


def load_batches(data_dir: Path = DATA_DIR) -> list[Batch]:
    return [
        Batch(
            batch_id=r["batch_id"],
            product_id=r["product_id"],
            production_line=r["production_line"],
            production_date=r["production_date"],
            produced_qty=int(r["produced_qty"]),
            input_lot_ids=r["input_lot_ids"],
            qc_result=r["qc_result"],
            source_file=BATCH_FILE,
            source_row=n,
        )
        for n, r in _read_rows(Path(data_dir) / BATCH_FILE)
    ]


def load_claims(data_dir: Path = DATA_DIR) -> list[Claim]:
    return [
        Claim(
            claim_id=r["claim_id"],
            claim_date=r["claim_date"],
            customer_id=r["customer_id"],
            product_id=r["product_id"],
            batch_id=r["batch_id"],
            lot_id=r["lot_id"],
            claim_type=r["claim_type"],
            defect_confirmed=_to_bool(r["defect_confirmed"]),
            qty_affected=int(r["qty_affected"]),
            status=r["status"],
            source_file=CLAIM_FILE,
            source_row=n,
        )
        for n, r in _read_rows(Path(data_dir) / CLAIM_FILE)
    ]


def load_shipments(data_dir: Path = DATA_DIR) -> list[Shipment]:
    return [
        Shipment(
            shipment_id=r["shipment_id"],
            batch_id=r["batch_id"],
            customer_id=r["customer_id"],
            product_id=r["product_id"],
            order_date=r["order_date"],
            ship_date=r["ship_date"],
            shipped_qty=int(r["shipped_qty"]),
            source_file=SHIPMENT_FILE,
            source_row=n,
        )
        for n, r in _read_rows(Path(data_dir) / SHIPMENT_FILE)
    ]