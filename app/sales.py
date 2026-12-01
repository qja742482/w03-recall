"""영업 출하 자료(sales_shipments_cv)로 고객 우선순위를 만든다.

주의
- sales_shipments_cv(SH 계열)에는 batch_id 가 없다. 품질 출하(SBL 계열)와 직접 연결되지 않는다 (A05).
  그래서 고객 '우선순위'만 제품군(product_id) 수준의 최근 매출로 계산하고, 배치와는 연결하지 않는다.
"""
from dataclasses import dataclass
from pathlib import Path

from app.loader import DATA_DIR, _read_rows

SALES_FILE = "sales_shipments_cv.csv"


@dataclass(frozen=True)
class SalesShipment:
    shipment_id: str
    order_id: str
    ship_date: str
    customer_id: str
    product_id: str
    shipped_qty: int
    revenue_krw: int
    source_file: str
    source_row: int


def load_sales_shipments(data_dir: Path = DATA_DIR) -> list[SalesShipment]:
    return [
        SalesShipment(
            shipment_id=r["shipment_id"],
            order_id=r["order_id"],
            ship_date=r["ship_date"],
            customer_id=r["customer_id"],
            product_id=r["product_id"],
            shipped_qty=int(r["shipped_qty"]),
            revenue_krw=int(r["revenue_krw"]),
            source_file=SALES_FILE,
            source_row=n,
        )
        for n, r in _read_rows(Path(data_dir) / SALES_FILE)
    ]


def customer_priority(sales: list[SalesShipment], product_id: str,
                      since: str = "2026-01-01", until: str = "2026-06-30") -> list[str]:
    """해당 제품군의 기간 매출이 큰 고객 순서 (큰 고객이 먼저). 같으면 고객 코드 순."""
    revenue: dict[str, int] = {}
    for s in sales:
        if s.product_id == product_id and since <= s.ship_date <= until:
            revenue[s.customer_id] = revenue.get(s.customer_id, 0) + s.revenue_krw
    return [c for c, _ in sorted(revenue.items(), key=lambda kv: (-kv[1], kv[0]))]