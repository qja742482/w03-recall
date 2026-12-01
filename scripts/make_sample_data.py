"""가상 샘플 데이터를 만든다. 원본 CSV와 정책 문서가 없어도 시연할 수 있게 하기 위한 것이다.

실행: python -m scripts.make_sample_data
결과: sample/data/*.csv (원본과 같은 열 이름, 구분자 '|') 와 sample/policy/*.md

주의
- 모든 숫자와 문장은 이 스크립트가 직접 만든 가상 값이다. 수업 원본 자료를 복사한 것이 아니다.
- 배치·고객 번호는 시나리오가 그대로 돌도록 원본과 같은 형식으로 맞췄다. 수량은 원본과 다르다.
- 원본이 있으면 쓰지 않아도 된다. 샘플로 실행하려면 환경변수를 지정한다 (README 참고).
"""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "sample" / "data"
POLICY = ROOT / "sample" / "policy"

BATCH_HEADER = ["batch_id", "product_id", "production_line", "production_date",
                "produced_qty", "input_lot_ids", "qc_result"]
CLAIM_HEADER = ["claim_id", "claim_date", "customer_id", "product_id", "batch_id", "lot_id",
                "claim_type", "defect_confirmed", "qty_affected", "status"]
SHIPMENT_HEADER = ["shipment_id", "batch_id", "customer_id", "product_id",
                   "order_date", "ship_date", "shipped_qty"]
SALES_HEADER = ["shipment_id", "order_id", "ship_date", "customer_id", "product_id",
                "shipped_qty", "revenue_krw"]

# 배치: 같은 로트(LOT-B-2602-P)를 쓰는 4개 배치가 로트 추적의 대상이다.
BATCHES = [
    ["B-01-2601-01", "PL-01", "F1", "2026-01-12", 150000, "LOT-A-2601-1", "합격"],
    ["B-01-2601-02", "PL-01", "F1", "2026-01-26", 140000, "LOT-A-2601-1", "합격"],
    ["B-02-2508-03", "PL-02", "F2", "2025-08-21", 120000, "LOT-B-2508-P", "합격"],
    ["B-02-2602-01", "PL-02", "F2", "2026-02-10", 130000, "LOT-B-2602-P", "합격"],
    ["B-02-2602-02", "PL-02", "F2", "2026-02-17", 100000, "LOT-B-2602-P", "합격"],
    ["B-02-2602-03", "PL-02", "F2", "2026-02-24", 100000, "LOT-B-2602-P", "합격"],
    ["B-02-2603-01", "PL-02", "F2", "2026-03-09", 90000, "LOT-B-2602-P", "합격"],
    ["B-02-2604-01", "PL-02", "F2", "2026-04-13", 110000, "LOT-B-2604-P", "합격"],
    ["B-02-2604-02", "PL-02", "F2", "2026-04-27", 105000, "LOT-B-2604-P", "보류"],
]


def _claim(n, date, customer, batch, lot, kind, confirmed, qty):
    return [f"QC-S{n:04d}", date, customer, "PL-02", batch, lot, kind,
            "True" if confirmed else "False", qty, "확정" if confirmed else "조사중"]


LOT = "LOT-B-2602-P"
CLAIMS = [
    # B-02-2602-01: 확정 14,400 / 생산 130,000 = 11.08% -> 회수 대상 (C-105는 출하 기록이 없다)
    _claim(1, "2026-03-20", "C-101", "B-02-2602-01", LOT, "피부트러블", True, 4200),
    _claim(2, "2026-03-22", "C-102", "B-02-2602-01", LOT, "피부트러블", True, 3900),
    _claim(3, "2026-03-25", "C-104", "B-02-2602-01", LOT, "용기불량", True, 4300),
    _claim(4, "2026-03-27", "C-105", "B-02-2602-01", LOT, "규격", True, 2000),
    _claim(5, "2026-03-28", "C-101", "B-02-2602-01", LOT, "피부트러블", False, 800),
    _claim(6, "2026-03-30", "C-104", "B-02-2602-01", LOT, "용기불량", False, 500),
    # B-02-2603-01: 확정 9,900 / 생산 90,000 = 11.00% -> 같은 로트의 두 번째 회수 대상
    _claim(7, "2026-04-18", "C-101", "B-02-2603-01", LOT, "규격", True, 5000),
    _claim(8, "2026-04-20", "C-102", "B-02-2603-01", LOT, "규격", True, 4900),
    _claim(9, "2026-04-22", "C-104", "B-02-2603-01", LOT, "피부트러블", False, 600),
    # B-02-2508-03: 기준 미달 (보도 시연용)
    _claim(10, "2025-09-30", "C-102", "B-02-2508-03", "LOT-B-2508-P", "규격", True, 12),
    # B-02-2604-02: 미확정만 있다 (회수 근거가 아니라 조사 대상)
    _claim(11, "2026-05-15", "C-103", "B-02-2604-02", "LOT-B-2604-P", "피부트러블", False, 300),
]

SHIPMENTS_BY_BATCH = {
    # 합계 125,000개. C-105는 일부러 없다 (클레임은 있는데 출하 기록이 없는 고객).
    "B-02-2602-01": [("C-101", 32000), ("C-102", 33000), ("C-103", 38000), ("C-104", 22000)],
    "B-02-2602-02": [("C-101", 40000), ("C-103", 45000)],
    "B-02-2602-03": [("C-102", 38000), ("C-104", 50000)],
    "B-02-2603-01": [("C-101", 30000), ("C-102", 28000)],
    "B-02-2508-03": [("C-102", 60000), ("C-104", 55000)],
    "B-02-2604-01": [("C-103", 60000), ("C-105", 40000)],
    "B-02-2604-02": [("C-103", 50000), ("C-104", 45000)],
    "B-01-2601-01": [("C-102", 70000), ("C-105", 60000)],
    "B-01-2601-02": [("C-101", 65000), ("C-103", 60000)],
}

# 영업 출하: 배치 번호가 없다. 제품군 PL-02 의 2026년 상반기 매출로 고객 우선순위만 만든다.
SALES = [
    ("2026-01-15", "C-101", "PL-02", 9000, 410_000_000),
    ("2026-03-18", "C-101", "PL-02", 8000, 380_000_000),
    ("2026-02-11", "C-102", "PL-02", 8500, 360_000_000),
    ("2026-05-09", "C-102", "PL-02", 6000, 270_000_000),
    ("2026-04-02", "C-103", "PL-02", 7000, 300_000_000),
    ("2026-06-10", "C-103", "PL-02", 3000, 120_000_000),
    ("2026-02-27", "C-104", "PL-02", 4500, 190_000_000),
    ("2026-06-02", "C-104", "PL-02", 3500, 150_000_000),
    ("2026-03-05", "C-105", "PL-02", 2500, 100_000_000),
    ("2026-05-21", "C-105", "PL-02", 1500, 60_000_000),
    ("2026-02-03", "C-101", "PL-01", 5000, 150_000_000),
    ("2026-04-14", "C-105", "PL-01", 4000, 110_000_000),
]

QUALITY_POLICY = """# 샘플 품질정책 (가상 문서)

이 문서는 시연용으로 새로 쓴 가상 문서이며, 수업 원본 문서가 아니다.

## 회수 대상의 정의

- 회수 대상은 규격에서 벗어난 것이 **확정**된 건(`defect_confirmed=True`)만 센다.
- 아직 확정되지 않은 건은 조사와 소명의 대상이며, 곧바로 회수 대상이 되지 않는다.
- 회수 여부를 따지는 단위는 생산 배치(`batch_id`)이다.

## 회수 기준 수치

- 회수 기준 수치: 한 배치의 확정 불량률이 **10% 이상**이면 그 배치를 회수 대상으로 판정한다.
- 회수를 실제로 실행하는 것은 품질위원회의 의결로 정한다. 권한은 승인 권한 문서를 따른다.
- 원인 조사가 끝나기를 기다리지 않는다. 원인 조사는 회수와 별도로 진행한다.

## 외부 보도의 취급

- 언론 보도는 회수를 판단하는 근거가 아니다. 검사 결과가 먼저다.
- 보도가 특정 배치를 가리키지 않거나 추측 수준이면 기존 판단을 바꾸지 않는다.
"""

CALCULATION = """# 샘플 계산 정의 (가상 문서)

이 문서는 시연용으로 새로 쓴 가상 문서이며, 수업 원본 문서가 아니다.

## 배치 불량률과 회수 판정

```
Batch Defect Rate = 확정 불량 수량 / 배치 생산 수량
회수 대상 = (확정 건만 센다) AND (Batch Defect Rate 가 10% 이상)
```

- 분자는 확정된 클레임의 영향 수량을 배치별로 더한 값이다.
- 분모는 해당 배치의 생산 수량이다. 출하 수량으로 나눈 값은 민감도를 확인할 때 함께 본다.
- 미확정 클레임은 분자에 넣지 않고 조사 대상으로 따로 둔다.

## 재공급 필요 수량

- 필요 수량은 출하한 수량 전체를 대체한다고 가정한다. 고객 보유량 자료가 없기 때문이다.
"""

AUTHORITY = """# 샘플 의사결정 권한 (가상 문서)

이 문서는 시연용으로 새로 쓴 가상 문서이며, 수업 원본 문서가 아니다.

## 결정별 권한

| 의사결정 | 권한 |
|---|---|
| 품질 회수 결정 | 품질위원회 |
| 재고 발주 승인 | 공급망 담당 |
| 판가 재협상 | 영업 임원 |

- 시스템은 위 경계를 넘는 결정을 스스로 확정하지 않고 사람에게 올린다.
- 승인과 거절은 권한이 있는 조직만 할 수 있다. 권한이 없는 시도는 거부하고 기록한다.
"""


def _write_csv(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter="|", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def main():
    shipments, n = [], 0
    for batch, rows in SHIPMENTS_BY_BATCH.items():
        for customer, qty in rows:
            n += 1
            product = next(b[1] for b in BATCHES if b[0] == batch)
            shipments.append([f"SBL-S{n:04d}", batch, customer, product,
                              "2026-01-02", "2026-01-20", qty])
    sales = [[f"SH-S{i:04d}", f"SO-S{i:04d}", d, c, p, q, r]
             for i, (d, c, p, q, r) in enumerate(SALES, start=1)]

    _write_csv(DATA / "prod_batch_log_cv.csv", BATCH_HEADER, BATCHES)
    _write_csv(DATA / "qc_claims_cv.csv", CLAIM_HEADER, CLAIMS)
    _write_csv(DATA / "shipment_batch_link_cv.csv", SHIPMENT_HEADER, shipments)
    _write_csv(DATA / "sales_shipments_cv.csv", SALES_HEADER, sales)

    POLICY.mkdir(parents=True, exist_ok=True)
    (POLICY / "quality_policy_cv.md").write_text(QUALITY_POLICY, encoding="utf-8", newline="\n")
    (POLICY / "calculation_definitions.md").write_text(CALCULATION, encoding="utf-8", newline="\n")
    (POLICY / "approval_authority_policy.md").write_text(AUTHORITY, encoding="utf-8", newline="\n")
    print(f"샘플 데이터를 만들었습니다: {DATA}, {POLICY}")


if __name__ == "__main__":
    main()