"""정책 RAG 기준 점수 평가.

질문 20개의 '1등 조각 점수'를 뽑아, 답해야 할 질문과 거절해야 할 질문이
어느 점수에서 갈리는지 확인한다.
실행: python -m scripts.eval_policy   (프로젝트 루트에서)
"""
from app.policy_rag import load_chunks, retrieve

# (질문, 문서에 근거가 있는가)  ← 내 문서에 맞게 고쳐서 쓰세요
QUESTIONS = [
    # --- 답해야 하는 질문 12개 ---
    ("회수 기준 불량률이 몇 퍼센트야?", True),
    ("예비검사 미확정(보류) 건은 바로 회수 대상이야?", True),
    ("불량률은 어떻게 계산해?", True),
    ("회수 실행은 누가 승인해?", True),
    ("품질 회수 결정은 어느 조직이해", True),
    ("품질위원회는 어떤 역할을 해?", True),
    ("언론 보도만으로 회수를 결정할 수 있어?", True),
    ("불량률 계산식의 분모는 무엇이야?", True),
    ("품질 이슈 처리 업무 흐름을 알려줘.", False),
    ("회수 절차는 어떤 순서로 진행돼?", False),
    ("승인 대기 상태에서 거절하면 어떻게 돼?", False),
    ("회수가 진행되면 어떤 후속 업무가 생겨?", False),
    # --- 거절해야 하는 질문 8개 ---
    ("오늘 점심 메뉴 추천해 줘", False),
    ("레알 마드리드 기본 포메이션은?", False),
    ("파이썬 리스트 정렬하는 법 알려줘", False),
    ("내일 서울 날씨 어때?", False),
    ("삼성전자 주가 알려줘", False),
    ("회사 연차는 며칠이야?", False),
    ("경쟁사의 과거 회수 사례를 알려줘", False),   # 주제는 비슷하지만 문서에 없음 (어려운 문제)
    ("우리 회사 사내 식당 운영 시간은?", False),
]


def main():
    chunks = load_chunks()
    rows = []
    for q, answerable in QUESTIONS:
        hits, method = retrieve(q, chunks, top_k=3)
        if method != "임베딩":
            print(f"⚠ 임베딩을 쓰지 못했습니다: {method}  (.env 의 키를 확인하세요)")
            return
        top = hits[0]
        rows.append((q, answerable, top.score, top.chunk.heading))

    print(f"\n{'정답':<4} {'점수':<7} {'1등 조각 제목':<28} 질문")
    print("-" * 90)
    for q, answerable, score, heading in sorted(rows, key=lambda r: -r[2]):
        mark = "답함" if answerable else "거절"
        print(f"{mark:<4} {score:<7.3f} {heading[:26]:<28} {q}")

    ans = [s for _, a, s, _ in rows if a]
    ref = [s for _, a, s, _ in rows if not a]
    print(f"\n답해야 할 질문 점수: 최저 {min(ans):.3f} ~ 최고 {max(ans):.3f}")
    print(f"거절해야 할 질문 점수: 최저 {min(ref):.3f} ~ 최고 {max(ref):.3f}")

    print("\n기준값별 결과 (답함 = 답해야 할 질문 중 통과, 거절 = 거절해야 할 질문 중 차단)")
    print(f"{'기준':<6} {'답함 /' + str(len(ans)):<10} {'거절 /' + str(len(ref)):<10} 합계")
    for i in range(50, 82, 2):
        t = i / 100
        ok_a = sum(1 for s in ans if s >= t)
        ok_r = sum(1 for s in ref if s < t)
        print(f"{t:<6.2f} {ok_a:<10} {ok_r:<10} {ok_a + ok_r}/{len(ans) + len(ref)}")


if __name__ == "__main__":
    main()