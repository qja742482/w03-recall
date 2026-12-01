"""끝에서 끝까지 평가.

점수 기준(1차) + AI의 '근거 없음' 판단(2차)을 합쳐서,
사용자가 실제로 보게 될 결과(답변/거절)가 정답과 맞는지 센다.
실행: python -m scripts.eval_policy_e2e   (프로젝트 루트에서)
"""
import time

from app.policy_rag import NOT_FOUND, ask_policy
from scripts.eval_policy import QUESTIONS


def main():
    rows, ai_failed = [], []
    for q, answerable in QUESTIONS:
        t0 = time.time()
        r = ask_policy(q)
        print(f"  {time.time() - t0:5.1f}초  {r['method'][:30]}  {q}", flush=True)
        if not r["used_ai"] and r["sources"]:      # 답변 생성이 실패해 근거 원문만 나온 경우
            ai_failed.append(q)
            time.sleep(3)
            continue
        refused = NOT_FOUND in r["answer"]
        rows.append((q, answerable, refused, r["answer"].replace("\n", " ")[:40]))
        time.sleep(3)                               # 호출 제한(분당 횟수)을 피하기 위한 간격

    print(f"\n{'판정':<4} {'정답':<4} {'실제':<4} 질문 / 답변 앞부분")
    print("-" * 100)
    wrong = 0
    for q, answerable, refused, head in rows:
        ok = (not refused) == answerable
        wrong += 0 if ok else 1
        print(f"{'OK' if ok else 'XX':<4} {'답함' if answerable else '거절':<4} "
              f"{'거절' if refused else '답함':<4} {q}  →  {head}")

    print(f"\n맞음 {len(rows) - wrong} / {len(rows)}")
    if ai_failed:
        print(f"⚠ AI 답변 생성이 실패해 제외한 질문 {len(ai_failed)}개 (다시 실행해 보세요):")
        for q in ai_failed:
            print("  -", q)


if __name__ == "__main__":
    main()