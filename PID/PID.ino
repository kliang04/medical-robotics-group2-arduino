/*
  Motor A position PID - UNO R4 WiFi.
  Encoder A/B: D2/D10. Driver IN1/IN2/ENA: D4/D5/D6.
  Motor B stays disabled. Serial Monitor/Plotter: 115200 baud.

  Retains your current settings: PID enabled, Kp=2.5, Ki=Kd=0.
  COUNTS_PER_REV=360 is your current value, NOT a verified calibration.
  It means encoder counts per OUTPUT-shaft revolution, including gearbox.
  Set it from verified specifications or a measurement; do not multiply
  an output-shaft count by the gearbox ratio a second time.

  Startup position is zero; this incremental encoder does not home.
  Counts and a wrapped display angle are printed in loop(). PID keeps
  the continuous angle internally to avoid a discontinuity at a full turn.
  If the shaft moves but Counts does not accumulate, stop motor power
  and diagnose the encoder before tuning. Calibration mode disables PID
  drive and continues displaying Counts, Target and Current.
*/

#include <Arduino.h>
#include <math.h>

const int encoderA = 2;
const int encoderB = 10;

const int mA_pinIn1 = 4;
const int mA_pinIn2 = 5;
const int mA_pinEnA = 6;
const int mB_pinIn3 = 7;
const int mB_pinIn4 = 8;
const int mB_pinEnB = 9;

const bool CALIBRATION_MODE = false; // false: PID enabled; true: read only
const float COUNTS_PER_REV = 360.0f; // UNVERIFIED: your current value
const int MOTOR_SIGN = -1;  // Change to -1 if feedback direction is reversed
const int MAX_PWM = 100;   // Initial test limit; 8-bit PWM full range is 255

float targetAngle = 30.0f; // Degrees relative to the position at startup
float Kp = 4.1f;
float Ki = 0.0f;
float Kd = 0.0f;

volatile long counter = 0;
float integral = 0.0f;
float previousError = 0.0f;
bool firstControl = true;

const unsigned long CONTROL_INTERVAL_US = 5000; // Approximately 200 Hz
const unsigned long PRINT_INTERVAL_MS = 50;    // Approximately 20 Hz
unsigned long previousControlUs = 0;
unsigned long previousPrintMs = 0;

void updateEncoder();
void driveMotor(float command);

void setup() {
  pinMode(mA_pinIn1, OUTPUT);
  pinMode(mA_pinIn2, OUTPUT);
  pinMode(mA_pinEnA, OUTPUT);
  pinMode(mB_pinIn3, OUTPUT);
  pinMode(mB_pinIn4, OUTPUT);
  pinMode(mB_pinEnB, OUTPUT);

  analogWrite(mA_pinEnA, 0);
  analogWrite(mB_pinEnB, 0);
  digitalWrite(mA_pinIn1, LOW);
  digitalWrite(mA_pinIn2, LOW);
  digitalWrite(mB_pinIn3, LOW);
  digitalWrite(mB_pinIn4, LOW);

  pinMode(encoderA, INPUT_PULLUP);
  pinMode(encoderB, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(encoderA), updateEncoder, CHANGE);

  Serial.begin(115200);
  previousControlUs = micros();
}

void loop() {
  unsigned long nowUs = micros();
  unsigned long elapsedUs = nowUs - previousControlUs;
  if (elapsedUs < CONTROL_INTERVAL_US) return;

  float deltaT = elapsedUs / 1000000.0f; // Actual elapsed time, in seconds
  previousControlUs = nowUs;

  // Copy the ISR-updated count without an interrupted multi-byte read.
  noInterrupts();
  long position = counter;
  interrupts();

  float currentAngle = position * 360.0f / COUNTS_PER_REV;
  float displayAngle = fmodf(currentAngle, 360.0f); // Within (-360, 360)

  if (!CALIBRATION_MODE) {
    float error = targetAngle - currentAngle;
    float derivative = 0.0f;
    if (!firstControl) {
      derivative = (error - previousError) / deltaT;
    }
    firstControl = false;

    // Conditional integration limits windup when output is saturated.
    // Use non-negative gains; change MOTOR_SIGN to correct direction.
    if (Ki > 0.0f) {
      float nextIntegral = integral + error * deltaT;
      float integralLimit = MAX_PWM / Ki;
      nextIntegral = constrain(nextIntegral, -integralLimit, integralLimit);

      float trial = Kp * error + Ki * nextIntegral + Kd * derivative;
      if ((trial >= -MAX_PWM && trial <= MAX_PWM) ||
          (trial > MAX_PWM && error < 0.0f) ||
          (trial < -MAX_PWM && error > 0.0f)) {
        integral = nextIntegral;
      }
    } else {
      integral = 0.0f;
    }

    float output = Kp * error + Ki * integral + Kd * derivative;
    output = constrain(output, -float(MAX_PWM), float(MAX_PWM));

    driveMotor(output);
    previousError = error;
  }

  unsigned long nowMs = millis();
  if (nowMs - previousPrintMs >= PRINT_INTERVAL_MS) {
    previousPrintMs = nowMs;

    // position and currentAngle are local to loop(), so print them here.
    // Bound the display; PID above still uses continuous currentAngle.
    Serial.print("Counts:");
    Serial.print(position);
    Serial.print("\tTarget:");
    Serial.print(targetAngle, 2);
    Serial.print("\tCurrent:");
    Serial.println(displayAngle, 2);
  }
}

void updateEncoder() {
  // CHANGE on channel A counts both A edges (x2 decoding).
  if (digitalRead(encoderA) != digitalRead(encoderB)) {
    counter++;
  } else {
    counter--;
  }
}

void driveMotor(float command) {
  command *= MOTOR_SIGN;
  int pwm = (int)constrain(fabsf(command), 0.0f, float(MAX_PWM));

  // Disable drive before changing direction inputs.
  analogWrite(mA_pinEnA, 0);
  if (pwm == 0) {
    digitalWrite(mA_pinIn1, LOW);
    digitalWrite(mA_pinIn2, LOW);
  } else if (command > 0.0f) {
    digitalWrite(mA_pinIn1, HIGH);
    digitalWrite(mA_pinIn2, LOW);
  } else {
    digitalWrite(mA_pinIn1, LOW);
    digitalWrite(mA_pinIn2, HIGH);
  }
  analogWrite(mA_pinEnA, pwm);
}
