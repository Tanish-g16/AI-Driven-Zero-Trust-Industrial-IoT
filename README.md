# AI-Driven Zero-Trust Industrial IIoT Security

An academic, bench-scale prototype for monitoring industrial sensor data and verifying device messages before displaying them. It includes a FastAPI gateway, a React dashboard, an optional TLS MQTT bridge, and ESP32 publisher example.

## What is included

- Device enrollment with a random one-time credential; only its SHA-256 hash is stored.
- Per-message device authentication, strict payload validation, a five-minute timestamp window, and per-device nonce replay rejection.
- Rolling median/MAD anomaly scoring against each device's previous 30 readings. The starting system has no pretrained model; use representative sensor history and calibrate the baseline tolerances in `backend/main.py`.
- SQLite telemetry and append-only application audit events.
- A React dashboard for temperature, vibration, voltage/current, device status, anomaly alerts, and the audit trail.
- Optional MQTT-over-TLS subscriber bridge (`backend/mqtt_bridge.py`) and an ESP32 sensor publisher.

## Run locally

Python 3.10+ and Node.js 20.19+ are required.

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
export ADMIN_API_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

In another terminal:

```sh
cd web
npm install
npm run dev
```

Open the Vite URL (normally `http://localhost:5173`). The dashboard proxies API requests to the local gateway. Use **Provision device** to register an ID and name; the device token is displayed once. Store it securely in the sensor configuration and do not commit real credentials.

The backend API is also documented at `http://127.0.0.1:8000/docs`. Example direct telemetry message:

```sh
curl -X POST http://127.0.0.1:8000/api/telemetry \
  -H 'Content-Type: application/json' \
  -H 'X-Device-Token: DEVICE_TOKEN' \
  -d "{\"device_id\":\"press-01\",\"nonce\":\"nonce-000000000001\",\"timestamp\":\"$(date -u +%Y-%m-%dT%H:%M:%SZ)\",\"temperature_c\":24.5,\"vibration_mm_s\":1.2,\"voltage_v\":230,\"current_a\":4.1}"
```

Use the current UTC time in the request; messages outside the five-minute clock-skew window are rejected. The nonce must be unique for that device.

## Optional TLS MQTT path

1. Configure a Mosquitto broker with a server certificate, a CA trusted by the ESP32 and bridge, password authentication, and ACLs. Give each device publish access only to `iiot/telemetry/<device-id>`; give the bridge read access to `iiot/telemetry/+`. Do not grant devices wildcard read access.
2. Set Wi-Fi, device token, broker host, CA certificate, MQTT username, and MQTT password in `firmware/esp32/industrial_sensor.ino`. Use a unique MQTT account per device and configure its ACL to the matching topic.
3. Keep the API bound to loopback for this local setup. With the API running, launch the bridge in a separate terminal:

   ```sh
   export MQTT_HOST=mqtt.example.com
   export MQTT_USERNAME=iiot-gateway
   export MQTT_PASSWORD='YOUR_GATEWAY_PASSWORD'
   export MQTT_CA_CERT=/path/to/broker-ca.pem
   python -m backend.mqtt_bridge
   ```

The bridge requires broker TLS certificate validation. It only forwards payloads whose topic device ID matches the payload and sends them through the same API authentication, freshness, replay, validation, and anomaly checks as direct HTTP telemetry. The device token is present in the MQTT payload for the bridge to authenticate the message; therefore use TLS, a trusted broker, strict broker ACLs, and non-retained telemetry (as the example does).

## Checks

```sh
pytest
cd web && npm run lint && npm run build
```

This prototype is not a production security boundary. Protect the admin key, use HTTPS for any network-exposed API, rotate/revoke device credentials when needed, secure the broker and database, and validate/calibrate sensor wiring and anomaly thresholds for the installation. Audit entries record application decisions and are not tamper-proof against an administrator with database access.
