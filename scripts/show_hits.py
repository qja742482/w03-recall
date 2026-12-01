"""질문 하나에 대해 상위 조각과 점수, 본문 앞부분을 보여 준다.
실행: python -m scripts.show_hits "질문"
"""
import sys

from app.policy_rag import load_chunks, retrieve


def main():
    q = " ".join(sys.argv[1:]) or "회수 실행은 누가 승인해?"
    hits, method = retrieve(q, load_chunks(), top_k=3)
    print(f"\n질문: {q}  ({method})")
    for i, h in enumerate(hits, 1):
        print(f"[{i}] {h.score:.3f}  {h.chunk.source} / {h.chunk.heading[:30]}")
        print("    " + h.chunk.text[:200].replace("\n", " "))


if __name__ == "__main__":
    main()