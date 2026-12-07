"""SQLite 저장소: 입출차 기록, 요금, 예약, 이벤트 로그"""
import math
import sqlite3
import threading
import time

import config
from plate_ocr import same_plate

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plate TEXT NOT NULL,
    guided_spot TEXT,          -- 입차 때 안내한 칸
    exit_spot TEXT,            -- 출차 때 실제로 비워진 칸
    is_reserved INTEGER DEFAULT 0,
    plate_kind TEXT,           -- 번호판 종류: 일반 / 영업용 / 전기차 (바탕색으로 판별)
    vehicle_type TEXT,         -- 추정 차량: 택시 / 버스 / 택배 화물차 / 렌터카 / 전기 승용차 / 승용차 ...
    enter_ts REAL NOT NULL,
    exit_ts REAL,
    fee INTEGER
);
CREATE TABLE IF NOT EXISTS reservations (
    plate TEXT PRIMARY KEY,
    created_ts REAL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,        -- correction / violation / ocr_fail / unknown_exit / sensor / info
    message TEXT NOT NULL
);
"""

ALERT_KINDS = ("correction", "violation", "ocr_fail", "unknown_exit", "sensor")


def calc_fee(seconds, scale=None):
    """주차 시간(초) → 요금(원). 기본 무료 시간 이후 단위 시간마다 올림 과금.

    scale: 데모 배율. 10이면 실제 1분을 10분처럼 계산한다.
    """
    scale = config.FEE_DEMO_SCALE if scale is None else scale
    minutes = max(0.0, seconds) / 60 * scale
    over = minutes - config.FEE_FREE_MIN
    if over <= 0:
        return 0
    return math.ceil(over / config.FEE_UNIT_MIN) * config.FEE_PER_UNIT


def format_duration(seconds):
    minutes = int(max(0, seconds) // 60)
    h, m = divmod(minutes, 60)
    return f"{h}시간 {m}분" if h else f"{m}분"


class DB:
    def __init__(self, path=None):
        self._conn = sqlite3.connect(path or config.DB_PATH, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()          # 메인 루프와 웹 스레드가 함께 쓴다
        with self._lock:
            self._conn.executescript(SCHEMA)
            cols = [r[1] for r in self._conn.execute("PRAGMA table_info(sessions)")]
            for col in ("plate_kind", "vehicle_type"):   # 예전에 만든 DB 파일에는 이 칸이 없다
                if col not in cols:
                    self._conn.execute(f"ALTER TABLE sessions ADD COLUMN {col} TEXT")
            self._conn.commit()

    def _run(self, sql, args=()):
        with self._lock:
            cur = self._conn.execute(sql, args)
            self._conn.commit()
            return cur

    def _all(self, sql, args=()):
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, args).fetchall()]

    # ── 입출차 ──
    def record_enter(self, plate, spot, ts, is_reserved=False, kind=None, vehicle=None):
        self._run("INSERT INTO sessions (plate, guided_spot, is_reserved, plate_kind, vehicle_type, enter_ts) "
                  "VALUES (?,?,?,?,?,?)", (plate, spot, int(is_reserved), kind, vehicle, ts))

    def open_session(self, plate):
        rows = self._all("SELECT * FROM sessions WHERE plate=? AND exit_ts IS NULL "
                         "ORDER BY id DESC LIMIT 1", (plate,))
        return rows[0] if rows else None

    def open_sessions(self):
        return self._all("SELECT * FROM sessions WHERE exit_ts IS NULL ORDER BY id")

    def record_exit(self, plate, exit_spot, ts, fee):
        self._run("UPDATE sessions SET exit_ts=?, exit_spot=?, fee=? WHERE plate=? AND exit_ts IS NULL",
                  (ts, exit_spot, fee, plate))

    def recent_sessions(self, limit=10):
        return self._all("SELECT * FROM sessions ORDER BY COALESCE(exit_ts, enter_ts) DESC, id DESC "
                         "LIMIT ?", (limit,))

    # ── 예약 ──
    def add_reservation(self, plate):
        self._run("INSERT OR IGNORE INTO reservations (plate, created_ts) VALUES (?,?)",
                  (plate, time.time()))

    def remove_reservation(self, plate):
        return self._run("DELETE FROM reservations WHERE plate=?", (plate,)).rowcount > 0

    def reservations(self):
        return [r["plate"] for r in self._all("SELECT plate FROM reservations ORDER BY plate")]

    def is_reserved(self, plate):
        return any(same_plate(r, plate) for r in self.reservations())

    # ── 이벤트 로그 ──
    def add_event(self, kind, message, ts=None):
        self._run("INSERT INTO events (ts, kind, message) VALUES (?,?,?)",
                  (time.time() if ts is None else ts, kind, message))

    def events(self, limit=20, alerts_only=False):
        if alerts_only:
            marks = ",".join("?" * len(ALERT_KINDS))
            return self._all(f"SELECT * FROM events WHERE kind IN ({marks}) ORDER BY id DESC LIMIT ?",
                             (*ALERT_KINDS, limit))
        return self._all("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))

    def close(self):
        with self._lock:
            self._conn.close()
