"""SQLite persistence layer for FirstWitness PoC."""

import sqlite3
from contextlib import contextmanager
from typing import Iterator
from app.config import DB_PATH


def init_db(db_path=DB_PATH) -> None:
    """Create tables if they do not exist."""
    with sqlite3.connect(db_path) as conn:
        conn.executescript(
            """
            PRAGMA journal_mode=WAL;

            CREATE TABLE IF NOT EXISTS incidents (
                incident_id TEXT PRIMARY KEY,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                state TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                nearest_node_id TEXT NOT NULL,
                landmark_text TEXT DEFAULT '',
                severity TEXT NOT NULL,
                checklist_severity TEXT NOT NULL,
                ai_suggested_severity TEXT NOT NULL,
                triage_confidence REAL NOT NULL,
                fallback_112_triggered INTEGER NOT NULL DEFAULT 0,
                triage_rationale TEXT NOT NULL,
                victim_count INTEGER NOT NULL DEFAULT 1,
                hazards_json TEXT NOT NULL,
                checklist_json TEXT NOT NULL,
                assigned_hospital_id TEXT,
                declined_hospitals_json TEXT NOT NULL DEFAULT '[]',
                assigned_ambulance_id TEXT,
                eta_minutes REAL,
                golden_hour_deadline TEXT NOT NULL,
                erss_payload_json TEXT NOT NULL,
                consent_flags_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS witness_reports (
                report_id TEXT PRIMARY KEY,
                incident_id TEXT NOT NULL,
                received_at TEXT NOT NULL,
                channel TEXT NOT NULL,
                reporter_token TEXT NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                landmark_text TEXT DEFAULT '',
                checklist_json TEXT NOT NULL,
                voice_or_text_note TEXT DEFAULT '',
                photo_redacted_path TEXT,
                photo_retention_until TEXT,
                raw_sms_code TEXT,
                FOREIGN KEY (incident_id) REFERENCES incidents(incident_id)
            );

            CREATE TABLE IF NOT EXISTS event_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                incident_id TEXT NOT NULL,
                timestamp_utc TEXT NOT NULL,
                actor TEXT NOT NULL,
                action TEXT NOT NULL,
                from_state TEXT,
                to_state TEXT,
                details_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS rate_limits (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                reporter_token TEXT NOT NULL,
                submitted_epoch REAL NOT NULL
            );
            """
        )
        conn.commit()


@contextmanager
def get_conn(db_path=DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
