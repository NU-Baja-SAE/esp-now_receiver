#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>

// Must match the sender's EspNowPacket definition exactly (same field order).
typedef struct __attribute__((packed)) {
    float   rl_speed_mph;
    float   rr_speed_mph;
    float   fuel_level;
    float   brake_pot;
    float   front_wheels;
    float   engine_rpm;
    float   secondary_rpm;
    int32_t mode;
    int32_t status;
    float   temperature_c;
    int32_t motor_setpoint;
    int32_t motor_position;
} EspNowPacket;

static volatile bool        g_new_packet = false;
static volatile EspNowPacket g_pkt       = {};

// on_recv runs in the WiFi task context — keep it short, no Serial calls.
static void on_recv(const uint8_t *mac, const uint8_t *data, int len)
{
    if (len < (int)sizeof(EspNowPacket)) return;
    memcpy((void *)&g_pkt, data, sizeof(EspNowPacket));
    g_new_packet = true;
}

void setup()
{
    Serial.begin(115200);
    WiFi.mode(WIFI_STA);
    WiFi.disconnect();

    if (esp_now_init() != ESP_OK) {
        Serial.println("[espnow] init failed");
        return;
    }

    esp_now_register_recv_cb(on_recv);

    // Print this board's MAC so you can paste it into PEER_MAC on the sender
    // once you want to switch from broadcast to unicast.
    Serial.print("[espnow] receiver MAC: ");
    Serial.println(WiFi.macAddress());
    Serial.println("[espnow] listening...");
}

void loop()
{
    if (!g_new_packet) {
        delay(10);
        return;
    }
    g_new_packet = false;

    // Copy out of volatile struct once
    EspNowPacket p;
    memcpy(&p, (const void *)&g_pkt, sizeof(p));

    Serial.printf("RL_SPEED=%.2f\n",        p.rl_speed_mph);
    Serial.printf("RR_SPEED=%.2f\n",        p.rr_speed_mph);
    Serial.printf("FUEL_LEVEL=%.2f\n",     p.fuel_level);
    Serial.printf("BRAKE_POT=%.2f\n",      p.brake_pot);
    Serial.printf("FRONT_WHEELS=%.2f\n",   p.front_wheels);
    Serial.printf("ENGINE_RPM=%.2f\n",     p.engine_rpm);
    Serial.printf("SECONDARY_RPM=%.2f\n",  p.secondary_rpm);
    Serial.printf("MODE=%ld\n",            (long)p.mode);
    Serial.printf("STATUS=%ld\n",          (long)p.status);
    Serial.printf("TEMPERATURE=%.2f\n",    p.temperature_c);
    Serial.printf("MOTOR_SETPOINT=%ld\n",  (long)p.motor_setpoint);
    Serial.printf("MOTOR_POSITION=%ld\n",  (long)p.motor_position);
    Serial.flush();
}
