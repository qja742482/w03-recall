"""SQLite 데이터베이스 (파이썬 기본 sqlite3 사용, 별도 설치 없음).

테이블
- recall_cases : 회수 케이스 한 건 = 배치 하나의 회수 판단 상태
- approvals    : 사람의 승인/거절 기록 (누가, 어떤 권한으로, 왜)
- policy_queries : 정책 질의(RAG) 기록. 질문이 어떻게 처리됐는지(답변/거절/가드레일)를 남긴다.
- audit_log    : 모든 상태 변화 기록. 사건 발생일(occurred_on)과 적용일(applied_on)을 따로 둔다 (A05).
"""
import sqlite3
from pathlib import Path

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "w03.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS recall_cases (
    case_id              INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id             TEXT NOT NULL,
    status               TEXT NOT NULL,   -- 승인 대기 / 회수 진행 / 조사 계속
    investigation_status TEXT NOT NULL,   -- 원인 조사는 회수와 별도 트랙 (A05)
    produced_qty         INTEGER,
    confirmed_qty        INTEGER,
    rate_produced        REAL,
    rate_shipped         REAL,
    decision_reason      TEXT,
    origin               TEXT NOT NULL,   -- 원본 / 가정 / 모의 / 계산
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approvals (
    approval_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id      INTEGER NOT NULL REFERENCES recall_cases(case_id),
    authority    TEXT NOT NULL,           -- 결정한 권한 주체 (품질위원회 등)
    decision     TEXT NOT NULL,           -- 승인 / 거절
    decided_by   TEXT NOT NULL,
    reason       TEXT,
    is_simulated INTEGER NOT NULL,        -- 1 = 모의(가상 입력)
    decided_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id     INTEGER REFERENCES recall_cases(case_id),
    event       TEXT NOT NULL,
    from_status TEXT,
    to_status   TEXT,
    detail      TEXT,
    occurred_on TEXT NOT NULL,            -- 사건이 일어난 날 (시나리오 날짜)
    applied_on  TEXT NOT NULL,            -- 시스템에 반영한 날 (기준일 2026-07-01)
    created_at  TEXT NOT NULL             -- 실제 기록 시각 (컴퓨터 시계)
);

CREATE TABLE IF NOT EXISTS tasks (
    task_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id     INTEGER NOT NULL REFERENCES recall_cases(case_id),
    department  TEXT NOT NULL,            -- 영업팀 / 생산팀 / 물류팀
    task_type   TEXT NOT NULL,            -- 회수 안내 / 재공급 요청 / 출하 확인 요청
    customer_id TEXT,
    title       TEXT NOT NULL,
    detail      TEXT,
    qty         INTEGER,
    status      TEXT NOT NULL,            -- 대기 / 진행 / 완료
    origin      TEXT NOT NULL,            -- 원본 / 가정 / 모의 / 계산
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS batch_watch (
    watch_id       INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id       TEXT NOT NULL,
    lot_id         TEXT NOT NULL,
    status         TEXT NOT NULL,         -- 모니터링 / 해제
    reason         TEXT,
    source_case_id INTEGER NOT NULL REFERENCES recall_cases(case_id),
    origin         TEXT NOT NULL,         -- 원본 / 가정 / 모의 / 계산
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resupply_plan (
    plan_line_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id        INTEGER NOT NULL REFERENCES recall_cases(case_id),
    version        INTEGER NOT NULL,      -- 생산팀 회신이 올 때마다 1씩 증가
    available_qty  INTEGER NOT NULL,      -- 생산팀이 회신한 재공급 가능 수량 (모의)
    customer_id    TEXT NOT NULL,
    priority_rank  INTEGER NOT NULL,
    need_qty       INTEGER NOT NULL,
    allocated_qty  INTEGER NOT NULL,
    shortfall_qty  INTEGER NOT NULL,
    origin         TEXT NOT NULL,         -- 원본 / 가정 / 모의 / 계산
    created_at     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS policy_queries (
    query_id     INTEGER PRIMARY KEY AUTOINCREMENT,
    question     TEXT NOT NULL,           -- 사용자가 입력한 질문 (최대 300자)
    outcome      TEXT NOT NULL,           -- 답변 / 근거 없음 / 원문만(AI 불가) / 가드레일
    guardrail    TEXT,                    -- 가드레일에 걸렸을 때만: judgement / execution
    used_ai      INTEGER NOT NULL,        -- 1 = AI가 답변을 만듦
    method       TEXT,                    -- 임베딩 / 키워드 ... (검색 방식)
    source_count INTEGER NOT NULL,        -- 화면에 보여 준 근거 조각 수
    created_at   TEXT NOT NULL
);
"""


def connect(path=DEFAULT_DB_PATH) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)   # data/ 가 없어도 만든다
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()