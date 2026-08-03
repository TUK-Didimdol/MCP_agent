import sqlite3
import json
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from config import DB_PATH, GEOCODE_CACHE_TTL_DAYS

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
        district        TEXT,
        adm_dong        TEXT,
        lat             REAL,
        lng             REAL,
        geocode_source  TEXT,
        zone_type       TEXT,
        pop_density     REAL,
        elderly_ratio   REAL,
        worker_ratio    REAL,
        population_match_level TEXT,             -- exact/stem/district_median_proxy 등 인구 매칭 수준
        floor_area      REAL,
        floors          INTEGER,
        basement_floors INTEGER,
        soft_score      REAL,
        hard_pass       INTEGER DEFAULT 1,
        final_rank      INTEGER,
        final_reason    TEXT,               -- Gemini 최종 순위화 사유 (rank_candidates가 채움)
        created_at      TEXT    DEFAULT (datetime('now','localtime'))
    )
    """)

    # 기존 DB 마이그레이션: 컬럼 없으면 추가
    for col, typedef in [
        ("floor_area", "REAL"),
        ("floors", "INTEGER"),
        ("basement_floors", "INTEGER"),
        ("final_reason", "TEXT"),
        ("district", "TEXT"),
        ("adm_dong", "TEXT"),
        ("geocode_source", "TEXT"),
        ("population_match_level", "TEXT"),
    ]:
        try:
            cur.execute(f"ALTER TABLE candidates ADD COLUMN {col} {typedef}")
        except Exception:
            pass

    # 과거 버전이 주소 변환 실패 후보에 저장한 구 중심 좌표는 실제 건물 위치가 아니다.
    # 지도·거리 계산에서 다시 사용되지 않도록 미확인 상태로 일괄 전환한다.
    cur.execute("""
        UPDATE candidates
        SET lat = NULL, lng = NULL, geocode_source = 'unresolved'
        WHERE geocode_source = 'district_center'
    """)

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

    # ── 6. districts ───────────────────────────────────────
    # 자치구 지리 데이터(인접구·BBOX). 코드가 아니라 DB로 관리해
    # 다른 도시/구를 추가할 때 코드 수정 없이 행만 추가하면 되도록 한다.
    cur.execute("""
    CREATE TABLE IF NOT EXISTS districts (
        city      TEXT    NOT NULL DEFAULT '서울',
        district  TEXT    NOT NULL,
        bbox      TEXT    NOT NULL,   -- WGS84 "lng1,lat1,lng2,lat2"
        adjacent  TEXT    NOT NULL,   -- 인접 자치구 목록 (JSON 배열)
        PRIMARY KEY (city, district)
    )
    """)

    # ── 7. geocode_cache ─────────────────────────────────────
    # 같은 주소를 반복 조회할 때마다 Kakao API를 다시 호출하지 않도록 캐싱한다.
    # 실제 Kakao 응답만 캐싱하고(구 중심 좌표 근사값은 캐싱 안 함),
    # GEOCODE_CACHE_TTL_DAYS 지나면 만료시켜 다시 조회하게 한다.
    cur.execute("""
    CREATE TABLE IF NOT EXISTS geocode_cache (
        address    TEXT    PRIMARY KEY,
        lat        REAL    NOT NULL,
        lng        REAL    NOT NULL,
        cached_at  TEXT    DEFAULT (datetime('now','localtime'))
    )
    """)
    cur.execute(f"""
        DELETE FROM geocode_cache
        WHERE cached_at < datetime('now', 'localtime', '-{GEOCODE_CACHE_TTL_DAYS} days')
    """)

    # ── 8. runs ──────────────────────────────────────────────
    # 웹 UI의 "결과 이력 조회" 기능용. run_agent()가 시작할 때 질의를 기록하고
    # 끝날 때 상태를 갱신한다. candidates 테이블은 run_id만 있고 원본 질의
    # 텍스트가 없어서, 이력 목록을 보여주려면 이 테이블이 필요하다.
    cur.execute("""
    CREATE TABLE IF NOT EXISTS runs (
        run_id     TEXT PRIMARY KEY,
        industry   TEXT NOT NULL,
        query      TEXT NOT NULL,
        status     TEXT NOT NULL DEFAULT 'processing',   -- processing | done | error
        error_message TEXT,
        error_detail  TEXT,
        completed_at  TEXT,
        updated_at TEXT DEFAULT (datetime('now','localtime')),
        created_at TEXT DEFAULT (datetime('now','localtime'))
    )
    """)

    for col, typedef in [
        ("error_message", "TEXT"),
        ("error_detail", "TEXT"),
        ("completed_at", "TEXT"),
        ("updated_at", "TEXT"),
    ]:
        try:
            cur.execute(f"ALTER TABLE runs ADD COLUMN {col} {typedef}")
        except Exception:
            pass
    cur.execute("UPDATE runs SET updated_at = COALESCE(updated_at, created_at, datetime('now','localtime'))")

    # ── 9. web_insights ───────────────────────────────────────
    # Tavily 검색 결과를 run_id 단위로 저장한다. 후보 점수 산정에는 직접 섞지 않고,
    # 최종 순위화 프롬프트와 프론트의 "최신 웹 인사이트" 섹션에서 보조 근거로 사용한다.
    cur.execute("""
    CREATE TABLE IF NOT EXISTS web_insights (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id       TEXT NOT NULL,
        district     TEXT,
        adm_dong     TEXT,
        intent       TEXT NOT NULL,
        query        TEXT NOT NULL,
        summary      TEXT,
        sources      TEXT NOT NULL DEFAULT '[]',
        error        TEXT,
        created_at   TEXT DEFAULT (datetime('now','localtime'))
    )
    """)

    conn.commit()
    seed_districts(conn)
    migrate_filter_rules(conn)
    print("✓ 테이블 생성 완료 (9개)")
    return conn


def seed_districts(conn):
    """
    서울 25개 자치구의 인접구·BBOX를 시드한다.
    INSERT OR IGNORE라 이미 데이터가 있으면 아무 것도 하지 않으므로
    매 init_db 호출 시 불러도 안전하다.
    """
    cur = conn.cursor()

    # (자치구, BBOX "lng1,lat1,lng2,lat2", 인접구 목록)
    districts = [
        ("강남구",   "127.0232,37.4637,127.0919,37.5172", ["서초구", "송파구", "성동구"]),
        ("강동구",   "127.1183,37.5277,127.1852,37.5715", ["송파구", "광진구", "성동구"]),
        ("강북구",   "127.0037,37.6123,127.0452,37.6513", ["성북구", "도봉구", "노원구"]),
        ("강서구",   "126.8132,37.5290,126.8847,37.5833", ["양천구", "구로구", "영등포구"]),
        ("관악구",   "126.9109,37.4595,126.9738,37.5008", ["서초구", "동작구", "금천구"]),
        ("광진구",   "127.0553,37.5380,127.1021,37.5700", ["성동구", "강동구", "중랑구"]),
        ("구로구",   "126.8444,37.4832,126.9014,37.5229", ["강서구", "양천구", "금천구"]),
        ("금천구",   "126.8749,37.4470,126.9097,37.4883", ["구로구", "관악구", "동작구"]),
        ("노원구",   "127.0470,37.6316,127.1008,37.6873", ["도봉구", "강북구", "중랑구"]),
        ("도봉구",   "127.0171,37.6391,127.0715,37.7009", ["노원구", "강북구", "성북구"]),
        ("동대문구", "127.0283,37.5672,127.0752,37.5966", ["성동구", "중랑구", "성북구"]),
        ("동작구",   "126.9278,37.4904,126.9892,37.5278", ["관악구", "서초구", "영등포구"]),
        ("마포구",   "126.8976,37.5369,126.9648,37.5816", ["서대문구", "은평구", "용산구"]),
        ("서대문구", "126.9136,37.5608,126.9717,37.5986", ["마포구", "은평구", "종로구"]),
        ("서초구",   "126.9760,37.4589,127.0558,37.5072", ["강남구", "동작구", "관악구"]),
        ("성동구",   "127.0146,37.5349,127.0742,37.5710", ["광진구", "동대문구", "강남구"]),
        ("성북구",   "127.0100,37.5735,127.0607,37.6161", ["종로구", "강북구", "도봉구"]),
        ("송파구",   "127.0818,37.4739,127.1759,37.5346", ["강동구", "강남구", "성동구"]),
        ("양천구",   "126.8490,37.5154,126.8985,37.5518", ["강서구", "구로구", "영등포구"]),
        ("영등포구", "126.8836,37.5079,126.9398,37.5483", ["동작구", "강서구", "양천구"]),
        ("용산구",   "126.9554,37.5228,127.0044,37.5570", ["마포구", "종로구", "중구"]),
        ("은평구",   "126.8843,37.5811,126.9685,37.6388", ["서대문구", "마포구", "종로구"]),
        ("종로구",   "126.9439,37.5643,127.0126,37.6070", ["중구", "성북구", "은평구"]),
        ("중구",     "126.9694,37.5467,127.0076,37.5658", ["종로구", "용산구", "성동구"]),
        ("중랑구",   "127.0707,37.5688,127.1271,37.6173", ["광진구", "동대문구", "노원구"]),
    ]
    cur.executemany(
        "INSERT OR IGNORE INTO districts (city, district, bbox, adjacent) VALUES ('서울', ?, ?, ?)",
        [(d, bbox, json.dumps(adj, ensure_ascii=False)) for d, bbox, adj in districts],
    )
    conn.commit()


def seed_filter_rules(conn):
    """MFC Soft Filter 초기 데이터 삽입"""
    cur = conn.cursor()

    # 기존 MFC 룰 초기화 (재실행 안전)
    cur.execute("DELETE FROM filter_rules WHERE industry = 'MFC'")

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
        #
        # 실제 매물 임대료가 없으므로 rent_ratio를 후보 탈락용 Soft Filter로는
        # 사용하지 않는다. 임대료는 rent.py에서 2026년 1분기 조사상권 단가를
        # 후보 주소·좌표에 근사 매칭해 지역 간 비교 비용 점수로만 사용한다.
        (
            "MFC", "soft", "pop_density", ">=",
            "3000",
            0.50, 1000,
            "행정동 총인구 — 1,000명 미만 시 감점 (수요 밀도 대리 지표)"
        ),
        (
            "MFC", "soft", "worker_ratio", ">=",
            "0.35",   # 20~59세 인구 비율 35% 이상
            0.35, 0.15,
            "20~59세 인구 비율 — 15% 미만 시 감점 (수요 연령층 대리 지표)"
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


def migrate_filter_rules(conn):
    """
    기존 DB가 임대료 기반 룰을 갖고 있으면 현재 코드와 맞는 기본 룰로 갱신한다.
    rent_ratio는 후보 수집 결과에 더 이상 존재하지 않아 남아 있으면 점수를 왜곡한다.
    """
    cur = conn.cursor()
    fields = {
        row[0] for row in cur.execute(
            "SELECT field FROM filter_rules WHERE industry = 'MFC'"
        )
    }
    expected = {"zone_type", "pop_density", "worker_ratio", "elderly_ratio"}

    if not fields or "rent_ratio" in fields or not expected.issubset(fields):
        seed_filter_rules(conn)

    # 기존 DB의 내부 필드명은 유지하되 실제 원천 데이터 의미에 맞게 설명을 갱신한다.
    cur.executemany(
        "UPDATE filter_rules SET description = ? WHERE industry = 'MFC' AND field = ?",
        [
            ("행정동 주민등록 총인구 — 배후 수요 규모 대리 지표", "pop_density"),
            ("20~59세 주민 비율 — 수요 연령층 대리 지표", "worker_ratio"),
            ("65세 이상 주민 비율 — 낮을수록 높은 점수", "elderly_ratio"),
        ],
    )
    conn.commit()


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
