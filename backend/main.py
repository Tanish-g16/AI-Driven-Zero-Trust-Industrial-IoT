import hashlib
import hmac
import os
import secrets
import sqlite3
import statistics
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterator

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, field_validator


READINGS = ("temperature_c", "vibration_mm_s", "voltage_v", "current_a")
BASELINE_TOLERANCES = {
    "temperature_c": 5.0,
    "vibration_mm_s": 1.5,
    "voltage_v": 20.0,
    "current_a": 5.0,
}


class DeviceRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    name: str = Field(min_length=1, max_length=100)


class TelemetryMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
    nonce: str = Field(min_length=12, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")
    timestamp: datetime
    temperature_c: float = Field(allow_inf_nan=False)
    vibration_mm_s: float = Field(allow_inf_nan=False)
    voltage_v: float = Field(allow_inf_nan=False)
    current_a: float = Field(allow_inf_nan=False)

    @field_validator("timestamp")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamp must include a timezone")
        return value


@contextmanager
def database(path: Path) -> Iterator[sqlite3.Connection]:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize_database(path: Path) -> None:
    with database(path) as connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS devices (
                device_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                token_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                nonce TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                received_at TEXT NOT NULL,
                temperature_c REAL NOT NULL,
                vibration_mm_s REAL NOT NULL,
                voltage_v REAL NOT NULL,
                current_a REAL NOT NULL,
                anomaly_score REAL NOT NULL,
                risk_level TEXT NOT NULL,
                reasons TEXT NOT NULL,
                UNIQUE(device_id, nonce)
            );
            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                event TEXT NOT NULL,
                device_id TEXT,
                outcome TEXT NOT NULL,
                details TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS telemetry_received_idx
                ON telemetry(received_at DESC);
            CREATE INDEX IF NOT EXISTS audit_timestamp_idx
                ON audit_log(timestamp DESC);
            """
        )


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def assess_anomaly(
    message: TelemetryMessage, history: list[sqlite3.Row]
) -> tuple[float, bool, str, list[str]]:
    scores = []
    reasons = []
    for field in READINGS:
        value = getattr(message, field)
        tolerance = BASELINE_TOLERANCES[field]
        if history:
            baseline = [float(row[field]) for row in history]
            center = statistics.median(baseline)
            deviations = [abs(item - center) for item in baseline]
            median_deviation = statistics.median(deviations)
            spread = max(tolerance, 3.5 * 1.4826 * median_deviation)
            deviation_score = abs(value - center) / spread
            scores.append(deviation_score)
            if deviation_score >= 3.5:
                reasons.append(
                    f"{field} deviates significantly from its recent baseline"
                )

    score = min(100.0, max(scores, default=0.0) * 20.0)
    anomalous = score >= 70.0
    risk_level = "high" if score >= 70 else "medium" if score >= 40 else "low"
    return round(score, 1), anomalous, risk_level, reasons


def row_to_dict(row: sqlite3.Row) -> dict:
    item = dict(row)
    if "reasons" in item:
        item["reasons"] = item["reasons"].split("\n") if item["reasons"] else []
    return item


def create_app(
    db_path: str | Path | None = None, admin_api_key: str | None = None
) -> FastAPI:
    path = Path(db_path or os.getenv("IIOT_DB_PATH", "iiot.db")).resolve()
    admin_key = admin_api_key if admin_api_key is not None else os.getenv("ADMIN_API_KEY")
    initialize_database(path)
    app = FastAPI(
        title="Zero-Trust IIoT Gateway",
        version="1.0.0",
        description="Bench-scale telemetry verification, anomaly detection and audit API.",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "X-Admin-Key", "X-Device-Token"],
    )

    def write_audit(
        connection: sqlite3.Connection,
        event: str,
        outcome: str,
        device_id: str | None = None,
        details: str = "",
    ) -> None:
        connection.execute(
            "INSERT INTO audit_log(timestamp, event, device_id, outcome, details) "
            "VALUES (?, ?, ?, ?, ?)",
            (now_utc().isoformat(), event, device_id, outcome, details[:300]),
        )

    def verify_admin(
        x_admin_key: str | None = Header(default=None),
    ) -> None:
        if not admin_key:
            raise HTTPException(status_code=503, detail="Admin API key is not configured")
        if not x_admin_key or not hmac.compare_digest(x_admin_key, admin_key):
            with database(path) as connection:
                write_audit(connection, "admin_authentication", "denied")
                connection.commit()
            raise HTTPException(status_code=401, detail="Invalid admin key")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/devices", status_code=201)
    def register_device(
        payload: DeviceRegistration,
        _: None = Depends(verify_admin),
    ) -> dict[str, str]:
        token = secrets.token_urlsafe(32)
        with database(path) as connection:
            try:
                connection.execute(
                    "INSERT INTO devices(device_id, name, token_hash, created_at) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        payload.device_id,
                        payload.name,
                        hashlib.sha256(token.encode()).hexdigest(),
                        now_utc().isoformat(),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                write_audit(
                    connection, "device_registration", "denied", payload.device_id,
                    "Device ID already exists",
                )
                connection.commit()
                raise HTTPException(status_code=409, detail="Device ID already exists") from exc
            write_audit(connection, "device_registration", "accepted", payload.device_id)
        return {"device_id": payload.device_id, "device_token": token}

    @app.post("/api/telemetry", status_code=201)
    def ingest_telemetry(
        payload: TelemetryMessage,
        x_device_token: str | None = Header(default=None),
    ) -> dict:
        received_at = now_utc()
        if abs((received_at - payload.timestamp.astimezone(timezone.utc)).total_seconds()) > 300:
            with database(path) as connection:
                write_audit(
                    connection, "telemetry_verification", "denied", payload.device_id,
                    "Timestamp outside the five-minute acceptance window",
                )
            raise HTTPException(status_code=401, detail="Stale or future-dated telemetry")

        with database(path) as connection:
            device = connection.execute(
                "SELECT token_hash FROM devices WHERE device_id = ?",
                (payload.device_id,),
            ).fetchone()
            candidate_hash = hashlib.sha256((x_device_token or "").encode()).hexdigest()
            if not device or not hmac.compare_digest(device["token_hash"], candidate_hash):
                write_audit(
                    connection, "telemetry_verification", "denied", payload.device_id,
                    "Unknown device or invalid device credential",
                )
                connection.commit()
                raise HTTPException(status_code=401, detail="Device verification failed")

            history = connection.execute(
                "SELECT temperature_c, vibration_mm_s, voltage_v, current_a "
                "FROM telemetry WHERE device_id = ? ORDER BY id DESC LIMIT 30",
                (payload.device_id,),
            ).fetchall()
            score, anomalous, risk_level, reasons = assess_anomaly(payload, history)
            try:
                connection.execute(
                    "INSERT INTO telemetry(device_id, nonce, timestamp, received_at, "
                    "temperature_c, vibration_mm_s, voltage_v, current_a, "
                    "anomaly_score, risk_level, reasons) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        payload.device_id,
                        payload.nonce,
                        payload.timestamp.astimezone(timezone.utc).isoformat(),
                        received_at.isoformat(),
                        *(getattr(payload, field) for field in READINGS),
                        score,
                        risk_level,
                        "\n".join(reasons),
                    ),
                )
            except sqlite3.IntegrityError as exc:
                write_audit(
                    connection, "telemetry_verification", "denied", payload.device_id,
                    "Repeated message nonce",
                )
                connection.commit()
                raise HTTPException(status_code=409, detail="Repeated message nonce") from exc

            event = "anomaly_detected" if anomalous else "telemetry_verified"
            write_audit(
                connection,
                event,
                "alert" if anomalous else "accepted",
                payload.device_id,
                "; ".join(reasons),
            )
        return {
            "verified": True,
            "anomaly": anomalous,
            "anomaly_score": score,
            "risk_level": risk_level,
            "reasons": reasons,
        }

    @app.get("/api/devices")
    def list_devices() -> list[dict]:
        with database(path) as connection:
            rows = connection.execute(
                """
                SELECT d.device_id, d.name, d.created_at,
                    (SELECT MAX(t.received_at) FROM telemetry t
                     WHERE t.device_id = d.device_id) AS last_seen,
                    (SELECT t.risk_level FROM telemetry t
                     WHERE t.device_id = d.device_id ORDER BY t.id DESC LIMIT 1) AS risk_level
                FROM devices d ORDER BY d.device_id
                """
            ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/api/telemetry")
    def list_telemetry(limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
        with database(path) as connection:
            rows = connection.execute(
                "SELECT * FROM telemetry ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    @app.get("/api/alerts")
    def list_alerts(limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
        with database(path) as connection:
            rows = connection.execute(
                "SELECT * FROM telemetry WHERE risk_level = 'high' "
                "ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [row_to_dict(row) for row in rows]

    @app.get("/api/audit")
    def list_audit(limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
        with database(path) as connection:
            rows = connection.execute(
                "SELECT id, timestamp, event, device_id, outcome, details "
                "FROM audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    @app.get("/api/summary")
    def summary() -> dict:
        since = (now_utc() - timedelta(hours=24)).isoformat()
        with database(path) as connection:
            device_count = connection.execute(
                "SELECT COUNT(*) FROM devices"
            ).fetchone()[0]
            alert_count = connection.execute(
                "SELECT COUNT(*) FROM telemetry WHERE risk_level = 'high' AND received_at >= ?",
                (since,),
            ).fetchone()[0]
            latest = connection.execute(
                "SELECT * FROM telemetry ORDER BY id DESC LIMIT 1"
            ).fetchone()
        return {
            "device_count": device_count,
            "alerts_24h": alert_count,
            "latest": row_to_dict(latest) if latest else None,
        }

    return app


app = create_app()
