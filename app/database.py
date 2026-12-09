import sqlite3
from datetime import datetime
from app.config import DB_FILE_PATH
from app.utils.time import get_now_seoul

def get_connection():
    conn = sqlite3.connect(DB_FILE_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_connection()
    cursor = conn.cursor()
    
    # 1. settings 테이블
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS settings (
        telegram_user_id INTEGER PRIMARY KEY,
        setup_step INTEGER DEFAULT 0,
        school_name TEXT,
        office_code TEXT,
        school_code TEXT,
        grade INTEGER,
        class_no INTEGER,
        latitude REAL,
        longitude REAL,
        weather_nx INTEGER,
        weather_ny INTEGER,
        air_station TEXT,
        morning_enabled INTEGER DEFAULT 0,
        morning_time TEXT DEFAULT '07:10',
        evening_enabled INTEGER DEFAULT 0,
        evening_time TEXT DEFAULT '21:30',
        created_at TEXT,
        updated_at TEXT
    )
    """)
    
    # 2. notification_preferences 테이블
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS notification_preferences (
        telegram_user_id INTEGER PRIMARY KEY,
        weather INTEGER DEFAULT 1,
        air_quality INTEGER DEFAULT 1,
        timetable INTEGER DEFAULT 1,
        meal INTEGER DEFAULT 1,
        dday INTEGER DEFAULT 1,
        bus INTEGER DEFAULT 1
    )
    """)
    
    # 기존 DB 마이그레이션: notification_preferences에 bus 컬럼이 없으면 추가
    cursor.execute("PRAGMA table_info(notification_preferences)")
    pref_cols = [col[1] for col in cursor.fetchall()]
    if "bus" not in pref_cols:
        cursor.execute("ALTER TABLE notification_preferences ADD COLUMN bus INTEGER DEFAULT 1")
    
    # 3. manual_dday 테이블
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS manual_dday (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_user_id INTEGER,
        title TEXT NOT NULL,
        date TEXT NOT NULL,
        category TEXT,
        FOREIGN KEY(telegram_user_id) REFERENCES settings(telegram_user_id)
    )
    """)

    # 4. bus_favorites 테이블 (최대 5개 즐겨찾기 버스 저장)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS bus_favorites (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        telegram_user_id INTEGER NOT NULL,
        provider TEXT DEFAULT 'tago',
        direction TEXT DEFAULT 'go',
        city_code TEXT NOT NULL,
        node_id TEXT NOT NULL,
        node_name TEXT NOT NULL,
        node_no TEXT,
        route_id TEXT NOT NULL,
        route_no TEXT NOT NULL,
        route_type TEXT,
        created_at TEXT,
        UNIQUE(telegram_user_id, node_id, route_id),
        FOREIGN KEY(telegram_user_id) REFERENCES settings(telegram_user_id)
    )
    """)

    # 기존 DB 마이그레이션: bus_favorites에 provider, direction 컬럼이 없으면 추가
    cursor.execute("PRAGMA table_info(bus_favorites)")
    bus_cols = [col[1] for col in cursor.fetchall()]
    if "provider" not in bus_cols:
        cursor.execute("ALTER TABLE bus_favorites ADD COLUMN provider TEXT DEFAULT 'tago'")
    if "direction" not in bus_cols:
        cursor.execute("ALTER TABLE bus_favorites ADD COLUMN direction TEXT DEFAULT 'go'")
    
    # 4. api_cache 테이블 (API 호출 횟수 최적화 및 캐시)
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS api_cache (
        cache_key TEXT PRIMARY KEY,
        response_json TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """)
    
    # 오염된 기존 naive 타임존 캐시 일괄 삭제 (1회성 플러시)
    cursor.execute("DELETE FROM api_cache")
    
    conn.commit()
    conn.close()

# --- Helper Functions for Settings ---

def get_user_settings(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM settings WHERE telegram_user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def get_user_preferences(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM notification_preferences WHERE telegram_user_id = ?", (user_id,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return dict(row)
    # 기본값 삽입
    init_user_preferences(user_id)
    return {"telegram_user_id": user_id, "weather": 1, "air_quality": 1, "timetable": 1, "meal": 1, "dday": 1, "bus": 1}

def init_user_preferences(user_id: int):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT OR IGNORE INTO notification_preferences (telegram_user_id, weather, air_quality, timetable, meal, dday, bus)
        VALUES (?, 1, 1, 1, 1, 1, 1)
    """, (user_id,))
    conn.commit()
    conn.close()

def upsert_user_settings(user_id: int, **kwargs):
    conn = get_connection()
    cursor = conn.cursor()
    now_str = get_now_seoul().isoformat()
    
    # 설정 존재 여부 확인
    cursor.execute("SELECT 1 FROM settings WHERE telegram_user_id = ?", (user_id,))
    exists = cursor.fetchone()
    
    if not exists:
        # 최초 삽입
        fields = ["telegram_user_id", "created_at", "updated_at"]
        values = [user_id, now_str, now_str]
        for k, v in kwargs.items():
            fields.append(k)
            values.append(v)
        
        placeholders = ", ".join(["?"] * len(fields))
        query = f"INSERT INTO settings ({', '.join(fields)}) VALUES ({placeholders})"
        cursor.execute(query, values)
    else:
        # 업데이트
        fields = ["updated_at = ?"]
        values = [now_str]
        for k, v in kwargs.items():
            fields.append(f"{k} = ?")
            values.append(v)
        
        values.append(user_id)
        query = f"UPDATE settings SET {', '.join(fields)} WHERE telegram_user_id = ?"
        cursor.execute(query, values)
        
    conn.commit()
    conn.close()

def update_user_preferences(user_id: int, **kwargs):
    conn = get_connection()
    cursor = conn.cursor()
    
    # 존재성 확인 후 없으면 생성
    init_user_preferences(user_id)
    
    fields = []
    values = []
    for k, v in kwargs.items():
        fields.append(f"{k} = ?")
        values.append(v)
    values.append(user_id)
    
    query = f"UPDATE notification_preferences SET {', '.join(fields)} WHERE telegram_user_id = ?"
    cursor.execute(query, values)
    conn.commit()
    conn.close()

# --- Helper Functions for API Cache ---

def get_cached_response(cache_key: str):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT response_json, updated_at FROM api_cache WHERE cache_key = ?", (cache_key,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

def set_cached_response(cache_key: str, response_json: str):
    conn = get_connection()
    cursor = conn.cursor()
    now_str = get_now_seoul().isoformat()
    cursor.execute("""
        INSERT OR REPLACE INTO api_cache (cache_key, response_json, updated_at)
        VALUES (?, ?, ?)
    """, (cache_key, response_json, now_str))
    conn.commit()
    conn.close()

def clear_expired_cache(seconds_limit: int):
    # 만료된 캐시 청소 헬퍼
    conn = get_connection()
    cursor = conn.cursor()
    # SQLite datetime 함수 이용
    cursor.execute("""
        DELETE FROM api_cache 
        WHERE (strftime('%s', 'now', 'localtime') - strftime('%s', REPLACE(updated_at, 'T', ' '))) > ?
    """, (seconds_limit,))
    conn.commit()
    conn.close()

# --- Helper Functions for Bus Favorites (최대 5개) ---

MAX_BUS_FAVORITES = 5

def get_bus_favorites(user_id: int, direction: str | None = None) -> list[dict]:
    """사용자가 등록한 즐겨찾기 버스 목록을 반환합니다. direction('go'/'back') 지정 시 필터링합니다."""
    conn = get_connection()
    cursor = conn.cursor()
    if direction in ("go", "back"):
        cursor.execute(
            "SELECT * FROM bus_favorites WHERE telegram_user_id = ? AND COALESCE(direction, 'go') = ? ORDER BY id ASC",
            (user_id, direction),
        )
    else:
        cursor.execute(
            "SELECT * FROM bus_favorites WHERE telegram_user_id = ? ORDER BY id ASC",
            (user_id,),
        )
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def add_bus_favorite(
    user_id: int,
    city_code: str,
    node_id: str,
    node_name: str,
    node_no: str | None,
    route_id: str,
    route_no: str,
    route_type: str | None = None,
    provider: str = "tago",
    direction: str = "go",
) -> tuple[bool, str]:
    """즐겨찾기 버스를 등록합니다. 최대 5개 및 중복 등록을 방지합니다."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT COUNT(*) FROM bus_favorites WHERE telegram_user_id = ?",
            (user_id,)
        )
        count = cursor.fetchone()[0]
        if count >= MAX_BUS_FAVORITES:
            return False, f"버스 즐겨찾기는 최대 {MAX_BUS_FAVORITES}개까지만 등록할 수 있습니다."

        cursor.execute(
            "SELECT 1 FROM bus_favorites WHERE telegram_user_id = ? AND node_id = ? AND route_id = ?",
            (user_id, str(node_id), str(route_id))
        )
        if cursor.fetchone():
            return False, "이미 즐겨찾기에 등록된 정류장/버스입니다."

        now_str = get_now_seoul().isoformat()
        cursor.execute("""
            INSERT INTO bus_favorites (
                telegram_user_id, provider, direction, city_code, node_id, node_name, node_no, route_id, route_no, route_type, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, str(provider or "tago"), str(direction or "go"), str(city_code), str(node_id), str(node_name), str(node_no or ""), str(route_id), str(route_no), str(route_type or ""), now_str))
        conn.commit()
        return True, "등록 완료"
    finally:
        conn.close()

def remove_bus_favorite(user_id: int, fav_id: int) -> bool:
    """즐겨찾기 버스를 삭제합니다."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM bus_favorites WHERE id = ? AND telegram_user_id = ?",
        (fav_id, user_id)
    )
    deleted = cursor.rowcount > 0
    conn.commit()
    conn.close()
    return deleted

def clear_bus_favorites(user_id: int):
    """사용자의 모든 즐겨찾기 버스를 삭제합니다."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM bus_favorites WHERE telegram_user_id = ?", (user_id,))
    conn.commit()
    conn.close()
