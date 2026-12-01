import json
import os
import re
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

import paho.mqtt.client as mqtt


def main() -> None:
    host = os.environ["MQTT_HOST"]
    username = os.environ["MQTT_USERNAME"]
    password = os.environ["MQTT_PASSWORD"]
    ca_file = os.environ["MQTT_CA_CERT"]
    api_url = os.getenv("IIOT_API_URL", "http://127.0.0.1:8000").rstrip("/")
    parsed_api_url = urlparse(api_url)
    if parsed_api_url.scheme != "https" and parsed_api_url.hostname not in (
        "localhost",
        "127.0.0.1",
        "::1",
    ):
        raise ValueError("The bridge API must use HTTPS unless it is on loopback")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(username, password)
    client.tls_set(ca_certs=ca_file, tls_version=ssl.PROTOCOL_TLS_CLIENT)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print(f"MQTT connection rejected: {reason_code}", file=sys.stderr)
            return
        client.subscribe("iiot/telemetry/+", qos=1)

    def on_message(client, userdata, message):
        parts = message.topic.split("/")
        if len(parts) != 3 or parts[:2] != ["iiot", "telemetry"]:
            return
        try:
            if len(message.payload) > 4096:
                raise ValueError("MQTT message exceeds 4 KiB")
            payload = json.loads(message.payload)
            token = payload.pop("device_token")
            if not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
                raise ValueError("Invalid device token format")
            if payload.get("device_id") != parts[2]:
                raise ValueError("Device ID does not match the MQTT topic")
            body = json.dumps(payload, separators=(",", ":")).encode()
            request = Request(
                f"{api_url}/api/telemetry",
                data=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Device-Token": token,
                },
                method="POST",
            )
            with urlopen(request, timeout=5) as response:
                if response.status >= 400:
                    print(f"Telemetry rejected by API: HTTP {response.status}")
        except (KeyError, TypeError, ValueError, HTTPError, URLError) as exc:
            print(f"MQTT telemetry rejected: {exc}")

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(host, int(os.getenv("MQTT_PORT", "8883")), keepalive=60)
    client.loop_forever()


if __name__ == "__main__":
    main()
