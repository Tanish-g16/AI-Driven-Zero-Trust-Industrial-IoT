#include <PubSubClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <time.h>

const char *WIFI_SSID = "SET_WIFI_SSID";
const char *WIFI_PASSWORD = "SET_WIFI_PASSWORD";
const char *DEVICE_ID = "press-01";
const char *DEVICE_TOKEN = "SET_DEVICE_TOKEN";
const char *MQTT_HOST = "mqtt.example.com";
const uint16_t MQTT_PORT = 8883;
const char *MQTT_USERNAME = "SET_DEVICE_MQTT_USERNAME";
const char *MQTT_PASSWORD = "SET_DEVICE_MQTT_PASSWORD";
const char *MQTT_TOPIC = "iiot/telemetry/press-01";
const char *MQTT_ROOT_CA = R"PEM(
-----BEGIN CERTIFICATE-----
REPLACE_WITH_YOUR_BROKER_CA_CERTIFICATE
-----END CERTIFICATE-----
)PEM";

constexpr int TEMP_PIN = 35;       // TMP36 analog output
constexpr int VIBRATION_PIN = 34;  // analog vibration sensor output
constexpr int VOLTAGE_PIN = 32;    // isolated voltage-sensor divider output
constexpr int CURRENT_PIN = 33;   // ACS712 5 A analog output

WiFiClientSecure tlsClient;
PubSubClient mqttClient(tlsClient);

float readTemperatureC() {
  const float millivolts = analogReadMilliVolts(TEMP_PIN);
  return (millivolts - 500.0f) / 10.0f;
}

float readVibrationMmPerSecond() {
  long totalDeviation = 0;
  const int midpoint = analogRead(VIBRATION_PIN);
  for (int sample = 0; sample < 64; sample++) {
    totalDeviation += abs(analogRead(VIBRATION_PIN) - midpoint);
    delay(2);
  }
  return (totalDeviation / 64.0f) * 0.01f;  // Calibrate for the installed sensor.
}

float readVoltage() {
  return analogReadMilliVolts(VOLTAGE_PIN) * 11.0f / 1000.0f;  // Divider ratio.
}

float readCurrent() {
  return (analogReadMilliVolts(CURRENT_PIN) - 1650.0f) / 185.0f;  // ACS712 5 A.
}

bool connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return true;
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  const unsigned long deadline = millis() + 15000;
  while (WiFi.status() != WL_CONNECTED && millis() < deadline) delay(250);
  return WiFi.status() == WL_CONNECTED;
}

bool connectMqtt() {
  if (mqttClient.connected()) return true;
  return mqttClient.connect(DEVICE_ID, MQTT_USERNAME, MQTT_PASSWORD);
}

void setup() {
  Serial.begin(115200);
  analogReadResolution(12);
  tlsClient.setCACert(MQTT_ROOT_CA);
  mqttClient.setServer(MQTT_HOST, MQTT_PORT);
  mqttClient.setBufferSize(512);

  if (!connectWifi()) {
    Serial.println("Wi-Fi connection failed");
    return;
  }
  configTime(0, 0, "pool.ntp.org", "time.cloudflare.com");
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) {
    connectWifi();
    delay(1000);
    return;
  }
  if (!connectMqtt()) {
    delay(2000);
    return;
  }

  struct tm utcTime;
  if (!getLocalTime(&utcTime, 1000)) {
    Serial.println("Waiting for synchronized UTC time");
    delay(1000);
    return;
  }

  char timestamp[25];
  strftime(timestamp, sizeof(timestamp), "%Y-%m-%dT%H:%M:%SZ", &utcTime);
  char nonce[33];
  snprintf(
      nonce, sizeof(nonce), "%08lx%08lx%08lx%08lx",
      static_cast<unsigned long>(esp_random()),
      static_cast<unsigned long>(esp_random()),
      static_cast<unsigned long>(esp_random()),
      static_cast<unsigned long>(esp_random()));
  char payload[512];
  snprintf(
      payload, sizeof(payload),
      "{\"device_id\":\"%s\",\"device_token\":\"%s\",\"nonce\":\"%s\","
      "\"timestamp\":\"%s\",\"temperature_c\":%.2f,\"vibration_mm_s\":%.3f,"
      "\"voltage_v\":%.2f,\"current_a\":%.3f}",
      DEVICE_ID, DEVICE_TOKEN, nonce, timestamp, readTemperatureC(),
      readVibrationMmPerSecond(), readVoltage(), readCurrent());

  if (mqttClient.publish(MQTT_TOPIC, payload, false)) {
    Serial.println("Published telemetry over verified TLS");
  } else {
    Serial.println("Telemetry publish failed");
  }
  mqttClient.loop();
  delay(5000);
}
