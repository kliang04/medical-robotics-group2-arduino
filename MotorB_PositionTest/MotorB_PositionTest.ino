/*
  First Motor B position test on Arduino UNO R4 WiFi.
  Encoder A/B: D3/D11. Driver IN3/IN4/ENB: D7/D8/D9.
  Motor A is disabled on D4/D5/D6. Serial Monitor: 115200 baud.

  Counts per revolution assumes the Pololu 250:1 #5222 gearbox and
  both edges of encoder channel A. Verify this against the actual motor.
  Send g to request +10 degrees from the current position. Send s to stop.
  The driver is idle at startup and after a completed or aborted test.
*/

#include <Arduino.h>
#include <math.h>

const int ENCODER_A = 3;
const int ENCODER_B = 11;
const int MOTOR_IN3 = 7;
const int MOTOR_IN4 = 8;
const int MOTOR_ENABLE_B = 9;
const int MOTOR_IN1 = 4;
const int MOTOR_IN2 = 5;
const int MOTOR_ENABLE_A = 6;

const float COUNTS_PER_REV = 1494.0f;
const int MOTOR_SIGN = -1;
const float TARGET_ANGLE = 10.0f;
const float KP = 4.0f;
const int MAX_PWM = 35;
const float TARGET_TOLERANCE = 2.0f;
const float TRAVEL_LIMIT = 15.0f;
const unsigned long TEST_TIMEOUT_MS = 1000;
const unsigned long SETTLE_TIME_MS = 150;
const unsigned long FEEDBACK_TIMEOUT_MS = 300;
const unsigned long CONTROL_INTERVAL_US = 5000;
const unsigned long PRINT_INTERVAL_MS = 50;

volatile long encoderCount = 0;
long startCount = 0;
long previousCount = 0;
int appliedCommand = 0;
bool active = false;
bool inTargetBand = false;
unsigned long startedAtMs = 0;
unsigned long enteredBandAtMs = 0;
unsigned long lastMovementMs = 0;
unsigned long lastControlUs = 0;
unsigned long lastPrintMs = 0;

void updateEncoder() {
  encoderCount += digitalRead(ENCODER_A) != digitalRead(ENCODER_B) ? 1 : -1;
}

long readEncoder() {
  noInterrupts();
  long count = encoderCount;
  interrupts();
  return count;
}

void driveMotor(int command) {
  if (command == appliedCommand) return;

  int direction = (command > 0) - (command < 0);
  int previousDirection = (appliedCommand > 0) - (appliedCommand < 0);
  if (direction != previousDirection) {
    analogWrite(MOTOR_ENABLE_B, 0);
    digitalWrite(MOTOR_IN3, direction > 0 ? HIGH : LOW);
    digitalWrite(MOTOR_IN4, direction < 0 ? HIGH : LOW);
  }
  analogWrite(MOTOR_ENABLE_B, abs(command));
  appliedCommand = command;
}

void stopTest(const char* message) {
  driveMotor(0);
  active = false;
  Serial.println(message);
}

void setup() {
  pinMode(MOTOR_ENABLE_A, OUTPUT);
  pinMode(MOTOR_ENABLE_B, OUTPUT);
  digitalWrite(MOTOR_ENABLE_A, LOW);
  analogWrite(MOTOR_ENABLE_B, 0);

  pinMode(MOTOR_IN1, OUTPUT);
  pinMode(MOTOR_IN2, OUTPUT);
  pinMode(MOTOR_IN3, OUTPUT);
  pinMode(MOTOR_IN4, OUTPUT);
  digitalWrite(MOTOR_IN1, LOW);
  digitalWrite(MOTOR_IN2, LOW);
  digitalWrite(MOTOR_IN3, LOW);
  digitalWrite(MOTOR_IN4, LOW);

  pinMode(ENCODER_A, INPUT_PULLUP);
  pinMode(ENCODER_B, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(ENCODER_A), updateEncoder, CHANGE);
  Serial.begin(115200);
}

void loop() {
  while (Serial.available()) {
    char command = Serial.read();
    if (command == 's') {
      stopTest("Stopped");
      while (Serial.available()) Serial.read();
      return;
    }
    if (command == 'g' && !active) {
      startCount = readEncoder();
      previousCount = startCount;
      startedAtMs = millis();
      lastMovementMs = startedAtMs;
      inTargetBand = false;
      active = true;
    }
  }

  unsigned long nowUs = micros();
  if (nowUs - lastControlUs < CONTROL_INTERVAL_US) return;
  lastControlUs = nowUs;

  unsigned long nowMs = millis();
  long count = readEncoder();
  long relativeCount = count - startCount;
  float current = relativeCount * 360.0f / COUNTS_PER_REV;
  if (active) {
    if (count != previousCount) lastMovementMs = nowMs;
    previousCount = count;

    float error = TARGET_ANGLE - current;
    if (fabsf(current) >= TRAVEL_LIMIT || current <= -1.0f) {
      stopTest("Travel or feedback direction limit");
    } else if (nowMs - startedAtMs >= TEST_TIMEOUT_MS) {
      stopTest("Test time limit");
    } else if (fabsf(error) <= TARGET_TOLERANCE) {
      driveMotor(0);
      if (!inTargetBand) enteredBandAtMs = nowMs;
      inTargetBand = true;
      if (nowMs - enteredBandAtMs >= SETTLE_TIME_MS) stopTest("Target reached");
    } else {
      inTargetBand = false;
      int pwm = constrain(int(KP * error), -MAX_PWM, MAX_PWM);
      if (abs(pwm) >= 30 && nowMs - lastMovementMs >= FEEDBACK_TIMEOUT_MS) {
        stopTest("No encoder movement");
      } else {
        driveMotor(MOTOR_SIGN * pwm);
      }
    }
  }

  if (nowMs - lastPrintMs >= PRINT_INTERVAL_MS) {
    lastPrintMs = nowMs;
    Serial.print("Counts:");
    Serial.print(relativeCount);
    Serial.print("\tTarget:");
    Serial.print(TARGET_ANGLE, 2);
    Serial.print("\tCurrent:");
    Serial.println(current, 2);
  }
}
