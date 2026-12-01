from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from backend.main import create_app


def provision(client: TestClient) -> str:
    response = client.post(
        "/api/devices",
        headers={"X-Admin-Key": "test-admin-key"},
        json={"device_id": "press-01", "name": "Press sensor"},
    )
    assert response.status_code == 201
    return response.json()["device_token"]


def telemetry(nonce: str, temperature: float = 25.0) -> dict:
    return {
        "device_id": "press-01",
        "nonce": nonce,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "temperature_c": temperature,
        "vibration_mm_s": 1.2,
        "voltage_v": 230.0,
        "current_a": 4.1,
    }


def test_device_provision_and_verified_telemetry(tmp_path):
    client = TestClient(create_app(tmp_path / "test.db", "test-admin-key"))
    token = provision(client)

    response = client.post(
        "/api/telemetry",
        headers={"X-Device-Token": token},
        json=telemetry("nonce-00000001"),
    )

    assert response.status_code == 201
    assert response.json() == {
        "verified": True,
        "anomaly": False,
        "anomaly_score": 0.0,
        "risk_level": "low",
        "reasons": [],
    }
    assert client.get("/api/devices").json()[0]["device_id"] == "press-01"
    assert client.get("/api/audit").json()[0]["event"] == "telemetry_verified"


def test_replayed_nonce_is_rejected_and_audited(tmp_path):
    client = TestClient(create_app(tmp_path / "test.db", "test-admin-key"))
    token = provision(client)
    headers = {"X-Device-Token": token}
    message = telemetry("nonce-replay-0001")

    assert client.post("/api/telemetry", headers=headers, json=message).status_code == 201
    response = client.post("/api/telemetry", headers=headers, json=message)

    assert response.status_code == 409
    assert client.get("/api/audit").json()[0]["details"] == "Repeated message nonce"


def test_anomaly_is_flagged_against_recent_device_baseline(tmp_path):
    client = TestClient(create_app(tmp_path / "test.db", "test-admin-key"))
    token = provision(client)
    headers = {"X-Device-Token": token}
    for index in range(5):
        response = client.post(
            "/api/telemetry",
            headers=headers,
            json=telemetry(f"baseline-{index:08d}"),
        )
        assert response.status_code == 201

    response = client.post(
        "/api/telemetry",
        headers=headers,
        json=telemetry("anomaly-00000001", temperature=50.0),
    )

    assert response.status_code == 201
    assert response.json()["anomaly"] is True
    assert response.json()["risk_level"] == "high"
    assert len(client.get("/api/alerts").json()) == 1


def test_invalid_device_credential_is_rejected_and_audited(tmp_path):
    client = TestClient(create_app(tmp_path / "test.db", "test-admin-key"))
    provision(client)

    response = client.post(
        "/api/telemetry",
        headers={"X-Device-Token": "not-the-device-token"},
        json=telemetry("nonce-invalid-0001"),
    )

    assert response.status_code == 401
    assert client.get("/api/audit").json()[0]["outcome"] == "denied"


def test_stale_message_is_rejected_and_audited(tmp_path):
    client = TestClient(create_app(tmp_path / "test.db", "test-admin-key"))
    token = provision(client)
    message = telemetry("nonce-stale-00001")
    message["timestamp"] = (datetime.now(timezone.utc) - timedelta(minutes=10)).isoformat()

    response = client.post(
        "/api/telemetry",
        headers={"X-Device-Token": token},
        json=message,
    )

    assert response.status_code == 401
    assert client.get("/api/audit").json()[0]["details"].startswith("Timestamp outside")
