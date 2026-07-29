import sqlite3
import json

from config import DB_PATH

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=5000")
    cur = conn.cursor()

    # ── 1. filter_rules ───────────────────────────────────────
    cur.execute("""
    CREATE TABLE IF NOT EXISTS filter_rules (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        industry    TEXT    NOT NULL,   -- 'MFC'
        filter_type TEXT    NOT NULL,   -- 'hard' | 'soft'
        field       TEXT    NOT NULL,   -- 비교 대상 필드명
        operator    TEXT,               -- '>=' | '<=' | 'NOT IN' | 'IN'  (hard만)
        value       TEXT,               -- 기준값 (JSON 직렬화)
        weight      REAL    DEFAULT 0,  -- soft filter 가중치 (합계 1.0)
        threshold   REAL,               -- soft filter 감점/제외 임계값
        description TEXT,               -- 사람이 읽는 기준 설명
        created_at  TEXT    DEFAULT (datetime('now','localtime'))
    )
    """)

    # ── 2. candidates ─────────────────────────────────────────
    cur.execute("""
    CREATE TABLE IF NOT EXISTS candidates (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id          TEXT    NOT NULL,
        industry        TEXT    NOT NULL,
        address         TEXT    NOT NULL,
        lat             REAL,
        lng             REAL,
        zone_type       TEXT,
        pop_density     REAL,
        elderly_ratio   REAL,
        worker_ratio    REAL,
        rent_ratio      REAL,
        rent_per_sqm    REAL,               -- 실제 임대료 (원/㎡)
        soft_score      REAL,
        hard_pass       INTEGER DEFAULT 1,
        final_rank      INTEGER,
        created_at      TEXT    DEFAULT (datetime('now','localtime'))
    )
    """)

    # 기존 DB 마이그레이션: 컬럼 없으면 추가
    for col, typedef in [
        ("rent_per_sqm", "REAL"),
    ]:
        try:
            cur.execute(f"ALTER TABLE candidates ADD COLUMN {col} {typedef}")
        except Exception:
            pass

    # ── 3. rejection_log ──────────────────────────────────────
    cur.execute("""
    CREATE TABLE IF NOT EXISTS rejection_log (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id      TEXT    NOT NULL,
        industry    TEXT    NOT NULL,
        address     TEXT    NOT NULL,
        stage       TEXT    NOT NULL,   -- 'hard' | 'soft'
        field       TEXT    NOT NULL,   -- 탈락 원인 필드
        actual_val  TEXT,               -- 실제 값
        rule_val    TEXT,               -- 기준 값
        reason      TEXT,               -- 사람이 읽는 탈락 사유
        created_at  TEXT    DEFAULT (datetime('now','localtime'))
    )
    """)


    # ── 4. building_candidates ────────────────────────────
    cur.execute("""
    CREATE TABLE IF NOT EXISTS building_candidates (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id           TEXT,
        district         TEXT    NOT NULL,
        address          TEXT    NOT NULL,
        adm_dong         TEXT,
        floor_area       REAL,
        floors           INTEGER,
        basement_floors  INTEGER,
        usage            TEXT,
        rent             REAL,
        road_width       REAL,
        build_year       INTEGER,
        lat              REAL,
        lng              REAL,
        fetched_at       TEXT    DEFAULT (datetime('now','localtime'))
    )
    """)

    # 기존 DB 마이그레이션: 컬럼 없으면 추가
    for col, typedef in [
        ("run_id", "TEXT"),
        ("basement_floors", "INTEGER"),
        ("usage", "TEXT"),
        ("rent", "REAL"),
    ]:
        try:
            cur.execute(f"ALTER TABLE building_candidates ADD COLUMN {col} {typedef}")
        except Exception:
            pass

    # building_candidates는 run_id마다 계속 쌓이기만 하고 삭제되지 않으므로
    # 오래된 행(7일 초과)은 매 init_db 호출 시 정리해 무한 누적을 방지한다.
    cur.execute("""
        DELETE FROM building_candidates
        WHERE fetched_at < datetime('now', 'localtime', '-7 days')
    """)

    # ── 5. filter_rules_snapshot ──────────────────────────
    cur.execute("""
    CREATE TABLE IF NOT EXISTS filter_rules_snapshot (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id       TEXT    NOT NULL,
        industry     TEXT    NOT NULL,
        original     TEXT    NOT NULL,
        modified     TEXT    NOT NULL,
        reason       TEXT,
        created_at   TEXT    DEFAULT (datetime('now','localtime'))
    )
    """)

    conn.commit()
    print("✓ 테이블 생성 완료 (5개)")
    return conn


def seed_filter_rules(conn):
    """MFC Soft Filter 초기 데이터 삽입"""
    cur = conn.cursor()

    # 기존 데이터 초기화 (재실행 안전)
    cur.execute("DELETE FROM filter_rules")

    rules = [
        # ── MFC Hard Filter ───────────────────────────────────
        (
            "MFC", "hard", "zone_type", "NOT IN",
            json.dumps(["전용주거지역(MFC불가)"], ensure_ascii=False),
            0, None,
            "주거 전용 건물 제외 (단독주택·공동주택 등 MFC 설치 불가)"
        ),

        # ── MFC Soft Filter (행정동 단위) ────────────────────
        # 가중치 합계: 0.50 + 0.35 + 0.15 = 1.00 (만점 100점)
        (
            "MFC", "soft", "pop_density", ">=",
            "3000",
            0.50, 1000,
            "행정동 총인구 — 1,000명 미만 시 감점 (수요 밀도 대리 지표)"
        ),
        (
            "MFC", "soft", "worker_ratio", ">=",
            "0.35",   # 직장인(20~59세) 비율 35% 이상
            0.35, 0.15,
            "직장인 비율 — 15% 미만 시 감점 (퀵커머스 핵심 수요층)"
        ),
        (
            "MFC", "soft", "elderly_ratio", "<=",
            "0.25",
            0.15, 0.40,
            "노인 인구 비율 — 40% 초과 시 감점 (퀵커머스 수요 낮음)"
        ),
    ]

    cur.executemany("""
        INSERT INTO filter_rules
            (industry, filter_type, field, operator, value, weight, threshold, description)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, rules)

    conn.commit()
    print(f"✓ filter_rules {len(rules)}개 삽입 완료")


def print_summary(conn):
    """삽입된 룰 확인 출력"""
    cur = conn.cursor()
    print("\n─── filter_rules 확인 ───────────────────────────────")
    print(f"{'ID':>3} {'업종':<6} {'타입':<5} {'필드':<22} {'가중치':>6}  설명")
    print("─" * 75)
    for row in cur.execute("""
        SELECT id, industry, filter_type, field, weight, description
        FROM filter_rules ORDER BY industry, filter_type DESC, id
    """):
        wt = f"{row[4]:.2f}" if row[4] else "  -  "
        print(f"{row[0]:>3} {row[1]:<6} {row[2]:<5} {row[3]:<22} {wt:>6}  {row[5]}")

    print("\n─── 테이블 목록 ─────────────────────────────────────")
    for (name,) in cur.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        cnt = cur.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        print(f"  {name:<20} {cnt}행")


if __name__ == "__main__":
    conn = init_db()
    seed_filter_rules(conn)
    print_summary(conn)
    conn.close()
    print("\n✓ location_agent.db 생성 완료")
