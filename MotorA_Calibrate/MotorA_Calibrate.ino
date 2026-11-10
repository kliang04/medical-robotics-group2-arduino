/*
  Motor A encoder calibration by short, manually requested PWM pulses.
  UNO R4 WiFi wiring: encoder A/B=D2/D10, IN1/IN2/ENA=D4/D5/D6.
  Motor B is disabled. Serial Monitor: 115200 baud.

  Commands (type a letter and click Send):
    f : forward pulse, 200 ms
    r : reverse pulse, 200 ms
    n : fine pulse, 20 ms, in the last requested direction
    s : stop immediately
    z : zero the count while no pulse is active

  Pulses stop automatically. Wait until the shaft has physically stopped
  before reading or zeroing the count (the motor may coast).
  Requests for another pulse are ignored while a pulse is active.

  Mark the OUTPUT shaft and a stationary reference. Approach the reference
  in one direction, stop, then send z. Pulse in that SAME direction for
  one complete output-shaft revolution, finishing at the reference.
  The absolute count is COUNTS_PER_REV for this x2 counting method.
  Do not upload a different sketch or reset the board during measurement.

  TEST_PWM=80 is an initial test value, not a guaranteed starting duty.
  If the motor does not move, check wiring/power and ENA PWM configuration;
  if necessary, increase TEST_PWM gradually. Do not leave a stalled motor
  powered. For L298N modules, ENA must accept PWM rather than be jumpered on.
*/

#include <Arduino.h>

const int encoderA = 2;
const int encoderB = 10;
const int motorIn1 = 4;
const int motorIn2 = 5;
const int motorPWM = 6;
const int motorBIn3 = 7;
const int motorBIn4 = 8;
const int motorBPWM = 9;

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
  pinMode(motorBIn3, OUTPUT);
  pinMode(motorBIn4, OUTPUT);
  pinMode(motorBPWM, OUTPUT);
  stopMotor();
  analogWrite(motorBPWM, 0);
  digitalWrite(motorBIn3, LOW);
  digitalWrite(motorBIn4, LOW);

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
