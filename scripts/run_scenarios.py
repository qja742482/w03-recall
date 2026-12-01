"""시연 시나리오를 한 번에 돌린다. 메모리 DB를 쓰므로 data/w03.db 는 건드리지 않는다.

실행: python -m scripts.run_scenarios
시나리오: A 정상 / B 변경(언론 보도) / C 정보 부족(물류 회신) / D 승인 거절 후 재상신
"""
from app import cases
from app.db import connect, init_db
from app.loader import load_batches, load_claims, load_shipments
from app.logistics import record_logistics_reply
from app.lots import apply_lot_trace
from app.news import review_news
from app.resupply import get_plan, record_production_reply
from app.rules import judge_batch
from app.sales import customer_priority, load_sales_shipments
from app.tasks import create_followup_tasks, list_tasks

B, C, S = load_batches(), load_claims(), load_shipments()
PRIORITY = customer_priority(load_sales_shipments(), "PL-02")


def new_db():
    conn = connect(":memory:")
    init_db(conn)
    return conn


def title(text):
    print("\n" + "=" * 70 + f"\n{text}\n" + "=" * 70)


def expect_error(label, exc, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc as e:
        print(f"  [막힘] {label}: {e}")
    else:
        raise AssertionError(f"{label}: 막혀야 하는데 통과했다")


def show_plan(conn, case_id):
    plan = get_plan(conn, case_id)
    if not plan:
        return
    print(f"  재공급 계획 v{plan[0]['version']} (가능 {plan[0]['available_qty']:,}개, 가정)")
    for p in plan:
        print(f"    {p['priority_rank']}위 {p['customer_id']}: 필요 {p['need_qty']:,} "
              f"충당 {p['allocated_qty']:,} 부족 {p['shortfall_qty']:,}")


def approved_case(conn, batch_id="B-02-2602-01"):
    case_id = cases.open_case(conn, judge_batch(batch_id, B, C, S))
    cases.approve_recall(conn, case_id, "위원장(모의)", cases.RECALL_AUTHORITY)
    return case_id


def scenario_a():
    title("A. 정상 흐름: 판정 -> 승인 -> 후속 작업 -> 로트 추적 -> 재공급 배분")
    conn = new_db()
    j = judge_batch("B-02-2602-01", B, C, S)
    print(f"  판정: {j.decision} - {j.reason}")
    case_id = cases.open_case(conn, j)
    print(f"  케이스 {case_id} 상태: {cases.get_case(conn, case_id)['status']}")
    expect_error("승인 전 후속 작업", ValueError, create_followup_tasks, conn, case_id, S, C)
    expect_error("영업팀이 승인 시도", PermissionError,
                 cases.approve_recall, conn, case_id, "영업팀장", "영업팀")
    cases.approve_recall(conn, case_id, "위원장(모의)", cases.RECALL_AUTHORITY)
    print(f"  품질위원회 승인(모의) -> {cases.get_case(conn, case_id)['status']}")
    create_followup_tasks(conn, case_id, S, C)
    lots = apply_lot_trace(conn, case_id, B, C, S)
    print(f"  작업 {len(list_tasks(conn, case_id))}건 생성, 로트 추적: 회수 케이스 {lots['recall_cases']}, 모니터링 {lots['watch']}")
    record_production_reply(conn, case_id, 100000, PRIORITY)
    show_plan(conn, case_id)
    return conn, case_id


def scenario_b(conn, case_id):
    title("B. 변경: 외부 언론 보도가 들어와도 판단 근거가 되지 않는다")
    before = cases.get_case(conn, case_id)["status"]
    text = "한 온라인 매체는 일부 소비자 트러블 사례가 있는 것으로 알려졌다고 보도했다."
    r = review_news(conn, text, "단일 온라인 매체", B, C, S, case_id=case_id)
    after = cases.get_case(conn, case_id)["status"]
    print(f"  결과: {r.outcome}")
    print(f"  상태 변화: {before} -> {after} (새 케이스 {r.new_cases_opened}건)")
    print(f"  사유: {r.reason}")
    assert before == after and r.new_cases_opened == 0


def scenario_c():
    title("C. 정보 부족: 클레임은 있는데 출하 기록이 없는 C-105")
    for shipped in (True, False):
        conn = new_db()
        case_id = approved_case(conn)
        create_followup_tasks(conn, case_id, S, C)
        record_production_reply(conn, case_id, 100000, PRIORITY)
        before = sum(p["shortfall_qty"] for p in get_plan(conn, case_id))
        label = "출하 확인(8,000개, 모의)" if shipped else "출하 없음(모의)"
        r = record_logistics_reply(conn, case_id, "C-105", shipped,
                                   8000 if shipped else None, PRIORITY)
        plan = get_plan(conn, case_id)
        after = sum(p["shortfall_qty"] for p in plan)
        print(f"  물류팀 회신 [{label}] -> {r['result']}, 재계획={r['replanned']}, 부족 {before:,} -> {after:,}")
        if shipped:
            assert after == before + 8000
        else:
            assert after == before


def scenario_d():
    title("D. 승인 거절: 거절 -> 조사 계속 -> 새 근거로 재상신 -> 승인")
    conn = new_db()
    case_id = cases.open_case(conn, judge_batch("B-02-2603-01", B, C, S))
    expect_error("사유 없는 거절", ValueError,
                 cases.reject_recall, conn, case_id, "위원장(모의)", cases.RECALL_AUTHORITY, "")
    cases.reject_recall(conn, case_id, "위원장(모의)", cases.RECALL_AUTHORITY,
                        "원인 로트 확인 전이라 판단 보류")
    print(f"  거절 -> {cases.get_case(conn, case_id)['status']}")
    expect_error("거절 상태에서 후속 작업", ValueError, create_followup_tasks, conn, case_id, S, C)
    cases.resubmit(conn, case_id, "LOT-B-2602-P 사용 배치에서 동일 불량 확인")
    cases.approve_recall(conn, case_id, "위원장(모의)", cases.RECALL_AUTHORITY)
    print(f"  재상신 후 승인 -> {cases.get_case(conn, case_id)['status']}")
    print("  이력:")
    for a in cases.get_audit(conn, case_id):
        print(f"    {a['event']}: {a['from_status']} -> {a['to_status']}")


if __name__ == "__main__":
    conn, case_id = scenario_a()
    scenario_b(conn, case_id)
    scenario_c()
    scenario_d()
    print("\n모든 시나리오 통과")