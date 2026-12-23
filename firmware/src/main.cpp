#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_BME280.h>
#include <esp_task_wdt.h>
#include <algorithm>
#include "model_weights.h"

// Pin definitions (Low-voltage 12V DC system, 3.3V logic)
static const int PIN_SOIL_1 = 32;
static const int PIN_SOIL_2 = 33;
static const int PIN_SOIL_3 = 34;
static const int PIN_RAIN_DIG = 25;
static const int PIN_TANK_OK = 26;   // Active-low float switch (INPUT_PULLUP)
static const int PIN_FLOW_IRQ = 27;  // YF-S201 Hall-effect flow sensor
static const int PIN_VALVE = 14;     // MOSFET gate with 10k hardware pull-down
static const int PIN_MANUAL = 13;    // Manual emergency stop / override

// Safety & Control Constants
static const float MAX_SINGLE_RUN_S = 120.0f;
static const float SOAK_DURATION_S = 300.0f;
static const float MAX_DAILY_LITERS = 20.0f;
static const float FLOW_GRACE_S = 5.0f;
static const float VWC_LOW = 0.20f;
static const float VWC_HIGH = 0.28f;
static const unsigned long SAMPLE_INTERVAL_MS = 10000;

enum ValveState { IDLE, WATERING_PULSE, SOAKING, FAULT_LOCKOUT };
enum FaultCode {
  FAULT_NONE = 0,
  FAULT_TANK_EMPTY = 1,
  FAULT_NO_FLOW = 2,
  FAULT_FLOW_LEAK = 3,
  FAULT_DAILY_LIMIT = 4,
  FAULT_SENSOR = 5,
  FAULT_MANUAL = 6
};

Adafruit_BME280 bme;
volatile uint32_t flow_pulses = 0;
ValveState valve_state = IDLE;
FaultCode fault_code = FAULT_NONE;
float ema_vwc[3] = {0.24f, 0.24f, 0.24f};
float prev_vwc1 = 0.24f;
float daily_liters = 0.0f;
float pulse_elapsed_s = 0.0f;
float soak_elapsed_s = 0.0f;
unsigned long last_tick_ms = 0;

void IRAM_ATTR onFlowPulse() { flow_pulses++; }

float readSoilVWC(int pin, int idx, float v_dry = 2.6f, float v_wet = 1.2f) {
  float buf[9];
  for (int i = 0; i < 9; i++) {
    buf[i] = (analogRead(pin) / 4095.0f) * 3.3f;
    delay(5);
  }
  std::sort(buf, buf + 9);
  float med = buf[4];
  ema_vwc[idx] = 0.25f * med + 0.75f * ema_vwc[idx];
  float vwc = 0.45f * (v_dry - ema_vwc[idx]) / (v_dry - v_wet);
  return constrain(vwc, 0.0f, 0.55f);
}

float predict6hVWC(const float features[ML_NUM_FEATURES]) {
  float acc = ML_BIAS_6H;
  for (int i = 0; i < ML_NUM_FEATURES; i++) {
    float norm = (features[i] - ML_MEAN_6H[i]) / ML_SCALE_6H[i];
    acc += ML_WEIGHTS_6H[i] * norm;
  }
  return constrain(acc, 0.04f, 0.55f);
}

void setValve(bool open) {
  digitalWrite(PIN_VALVE, open ? HIGH : LOW);
}

void setup() {
  // 1. Force valve OFF immediately on boot/reset
  pinMode(PIN_VALVE, OUTPUT);
  digitalWrite(PIN_VALVE, LOW);

  Serial.begin(115200);
  pinMode(PIN_RAIN_DIG, INPUT);
  pinMode(PIN_TANK_OK, INPUT_PULLUP);
  pinMode(PIN_MANUAL, INPUT_PULLUP);
  pinMode(PIN_FLOW_IRQ, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(PIN_FLOW_IRQ), onFlowPulse, RISING);

  Wire.begin(21, 22);
  bme.begin(0x76);

  // 2. Enable 10-second Hardware Watchdog
  esp_task_wdt_init(10, true);
  esp_task_wdt_add(NULL);

  Serial.println("timestamp_ms,soil_vwc_1,soil_vwc_2,soil_vwc_3,temp_c,humidity_pct,rain_detected,tank_ok,flow_lpm,valve_open,daily_liters,fault_code");
  last_tick_ms = millis();
}

void loop() {
  esp_task_wdt_reset();
  unsigned long now = millis();
  if (now - last_tick_ms < SAMPLE_INTERVAL_MS) {
    delay(50);
    return;
  }
  float dt_s = (now - last_tick_ms) / 1000.0f;
  last_tick_ms = now;

  // Read sensors
  float vwc1 = readSoilVWC(PIN_SOIL_1, 0);
  float vwc2 = readSoilVWC(PIN_SOIL_2, 1);
  float vwc3 = readSoilVWC(PIN_SOIL_3, 2);
  float temp_c = bme.readTemperature();
  float hum_pct = bme.readHumidity();
  bool rain = (digitalRead(PIN_RAIN_DIG) == LOW);
  bool tank_ok = (digitalRead(PIN_TANK_OK) == LOW);
  bool manual_stop = (digitalRead(PIN_MANUAL) == LOW);

  noInterrupts();
  uint32_t pulses = flow_pulses;
  flow_pulses = 0;
  interrupts();
  float flow_lpm = (pulses / 7.5f) * (60.0f / dt_s);  // YF-S201: ~7.5 Hz per L/min

  // Offline ML prediction (+6h)
  float features[ML_NUM_FEATURES] = {
      vwc1, vwc2, vwc3, temp_c, hum_pct, rain ? 1.0f : 0.0f,
      0.15f, 0.0f, vwc1 - prev_vwc1, 0.0f, 1.0f
  };
  prev_vwc1 = vwc1;
  float vwc_pred_6h = predict6hVWC(features);

  // Deterministic Safety Interlocks
  bool open_valve = false;
  if (manual_stop) {
    fault_code = FAULT_MANUAL;
    valve_state = FAULT_LOCKOUT;
  } else if (!tank_ok) {
    fault_code = FAULT_TANK_EMPTY;
    valve_state = FAULT_LOCKOUT;
  } else if (vwc1 < 0.02f || vwc1 > 0.55f) {
    fault_code = FAULT_SENSOR;
    valve_state = FAULT_LOCKOUT;
  } else if (daily_liters >= MAX_DAILY_LITERS) {
    fault_code = FAULT_DAILY_LIMIT;
    valve_state = FAULT_LOCKOUT;
  } else if (valve_state == WATERING_PULSE) {
    pulse_elapsed_s += dt_s;
    daily_liters += flow_lpm * (dt_s / 60.0f);
    if (pulse_elapsed_s > FLOW_GRACE_S && flow_lpm < 0.1f) {
      fault_code = FAULT_NO_FLOW;
      valve_state = FAULT_LOCKOUT;
    } else if (pulse_elapsed_s >= MAX_SINGLE_RUN_S) {
      valve_state = SOAKING;
      soak_elapsed_s = 0.0f;
    } else if (vwc1 >= VWC_HIGH) {
      valve_state = IDLE;
    } else {
      open_valve = true;
    }
  } else if (flow_lpm > 0.2f) {
    fault_code = FAULT_FLOW_LEAK;
    valve_state = FAULT_LOCKOUT;
  } else if (valve_state == SOAKING) {
    soak_elapsed_s += dt_s;
    if (soak_elapsed_s >= SOAK_DURATION_S) valve_state = IDLE;
  } else if (valve_state == IDLE && !rain && (vwc1 < VWC_LOW || vwc_pred_6h < VWC_LOW - 0.01f)) {
    valve_state = WATERING_PULSE;
    pulse_elapsed_s = 0.0f;
    open_valve = true;
  }

  setValve(open_valve);

  Serial.printf("%lu,%.4f,%.4f,%.4f,%.2f,%.2f,%d,%d,%.2f,%d,%.3f,%d\n",
                now, vwc1, vwc2, vwc3, temp_c, hum_pct, rain, tank_ok,
                flow_lpm, open_valve, daily_liters, (int)fault_code);
}
