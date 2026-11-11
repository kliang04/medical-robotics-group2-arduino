/*
  Motor B encoder calibration by short, manually requested PWM pulses.
  UNO R4 WiFi wiring: encoder A/B=D3/D11, IN3/IN4/ENB=D7/D8/D9.
  Motor A is disabled on D4/D5/D6. Serial Monitor: 115200 baud.

  Commands (type a letter and click Send):
    f : forward pulse, 200 ms
    r : reverse pulse, 200 ms
    n : fine pulse, 20 ms, in the last requested direction
    s : stop immediately
    z : zero the count while no pulse is active

  Pulses stop automatically. Wait until the shaft has physically stopped
  before reading or zeroing the count (the motor may coast).
  Requests for another pulse are ignored while a pulse is active.

  Measure a full revolution only if the output shaft can turn freely.
  Mark the OUTPUT shaft and a stationary reference. Approach the reference
  in one direction, stop, then send z. Pulse in that SAME direction for
  one complete output-shaft revolution, finishing at the reference.
  The absolute count is COUNTS_PER_REV for this x2 counting method.
  Do not upload a different sketch or reset the board during measurement.

  TEST_PWM=80 is an initial test value, not a guaranteed starting duty.
  If the motor does not move, check wiring/power and ENB PWM configuration;
  if necessary, increase TEST_PWM gradually. Do not leave a stalled motor
  powered. For L298N modules, ENB must accept PWM rather than be jumpered on.
*/

#include <Arduino.h>

const int encoderA = 3;
const int encoderB = 11;
const int motorIn1 = 7; // L298N IN3
const int motorIn2 = 8; // L298N IN4
const int motorPWM = 9; // L298N ENB
const int motorAIn1 = 4;
const int motorAIn2 = 5;
const int motorAEnable = 6;

const int TEST_PWM = 80; // 0..255; adjust gradually if needed
const unsigned long NORMAL_PULSE_MS = 200;
const unsigned long FINE_PULSE_MS = 20;

volatile long counter = 0;
bool pulseActive = false;
int lastDirection = 1;
unsigned long pulseStartMs = 0;
unsigned long pulseDurationMs = 0;
unsigned long lastPrintMs = 0;

void updateEncoder();
void stopMotor();
void startPulse(int direction, unsigned long durationMs);

void setup() {
  pinMode(motorIn1, OUTPUT);
  pinMode(motorIn2, OUTPUT);
  pinMode(motorPWM, OUTPUT);
  pinMode(motorAIn1, OUTPUT);
  pinMode(motorAIn2, OUTPUT);
  pinMode(motorAEnable, OUTPUT);
  stopMotor();
  digitalWrite(motorAEnable, LOW);
  digitalWrite(motorAIn1, LOW);
  digitalWrite(motorAIn2, LOW);

  pinMode(encoderA, INPUT_PULLUP);
  pinMode(encoderB, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(encoderA), updateEncoder, CHANGE);
  Serial.begin(115200);
}

void loop() {
  if (pulseActive && millis() - pulseStartMs >= pulseDurationMs) {
    stopMotor();
  }

  if (Serial.available() > 0) {
    char command = (char)Serial.read();
    if (command == 's') {
      stopMotor();
    } else if (!pulseActive) {
      if (command == 'f') startPulse(1, NORMAL_PULSE_MS);
      else if (command == 'r') startPulse(-1, NORMAL_PULSE_MS);
      else if (command == 'n') startPulse(lastDirection, FINE_PULSE_MS);
      else if (command == 'z') {
        noInterrupts();
        counter = 0;
        interrupts();
      }
    }
  }

  unsigned long nowMs = millis();
  if (nowMs - lastPrintMs >= 100) {
    lastPrintMs = nowMs;
    noInterrupts();
    long count = counter;
    interrupts();
    Serial.print("Counts:");
    Serial.println(count);
  }
}

void startPulse(int direction, unsigned long durationMs) {
  analogWrite(motorPWM, 0);
  digitalWrite(motorIn1, direction > 0 ? HIGH : LOW);
  digitalWrite(motorIn2, direction > 0 ? LOW : HIGH);
  lastDirection = direction;
  pulseDurationMs = durationMs;
  pulseStartMs = millis();
  pulseActive = true;
  analogWrite(motorPWM, TEST_PWM);
}

void stopMotor() {
  analogWrite(motorPWM, 0);
  digitalWrite(motorIn1, LOW);
  digitalWrite(motorIn2, LOW);
  pulseActive = false;
}

void updateEncoder() {
  if (digitalRead(encoderA) != digitalRead(encoderB)) counter++;
  else counter--;
}
