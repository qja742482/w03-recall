"""질문 하나에 대해 AI가 실제로 돌려준 원문(raw)을 그대로 보여 준다.
실행: python -m scripts.show_raw "질문"
"""
import sys

from app.policy_rag import PROMPT, gemini_generate, load_chunks, retrieve


def main():
    q = " ".join(sys.argv[1:]) or "확정 불량은 어떻게 정의돼?"
    hits, method = retrieve(q, load_chunks(), top_k=3)
    print(f"\n질문: {q}  ({method})")
    print("점수:", [round(h.score, 3) for h in hits])
    hits = [h for h in hits if h.score >= 0.62]
    if not hits:
        print("→ 점수 기준 미달 (AI를 부르지 않음)")
        return
    context = "\n\n".join(f"({h.chunk.source} / {h.chunk.heading})\n{h.chunk.text}" for h in hits)
    print("AI 원문:", repr(gemini_generate(PROMPT.format(context=context, question=q))))


if __name__ == "__main__":
    main()