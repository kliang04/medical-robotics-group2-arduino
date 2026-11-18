/*
  Two-axis position bench test for Arduino UNO R4 WiFi and L298N.
  A encoder D2/D10, driver IN1/IN2/ENA D4/D5/D6.
  B encoder D3/D11, driver IN3/IN4/ENB D7/D8/D9.

  At 115200 baud with newline, send a,b in output-shaft degrees from
  the startup zero. Each pair sets both targets. From zero, 10,0 tests
  A alone, 0,10 tests B alone, and 10,10 tests both together. A second
  pair during a move is ignored.
  Send s to stop both motors or clear a fault. Send z while stationary
  to set the current positions as zero and clear a fault. All replies
  are numeric actualA,actualB pairs for the Week 5 serial parser.

  Run this bench test with the mechanism disengaged. The limits are
  relative to zero; they do not establish a home position. B's nominal
  1494 counts/revolution assumes Pololu #5222 and x2 decoding.
*/

#include <Arduino.h>
#include <ctype.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

namespace {

struct AxisConfig {
  int encoderA, encoderB;
  int input1, input2, enable;
  float countsPerRevolution;
  int motorSign;
  float kp;  // Both axes currently use Ki=Kd=0.
  int minPwm, maxPwm;
  float targetLimit;
  float travelLimit;
  float tolerance;
  float wrongWayMargin;
};

const AxisConfig configs[] = {
  {2, 10, 4, 5, 6, 360.0f, +1, 6.5f, 0, 100, 30.0f, 35.0f, 1.0f, 2.0f},
  {3, 11, 7, 8, 9, 1494.0f, -1, 7.0f, 40, 50, 10.0f, 15.0f, 2.0f, 1.0f},
};

struct AxisState {
  volatile long count;
  long zero;
  float target;
  int appliedPwm;
  long bestCount;
  unsigned long directionStartedMs;
  unsigned long lastProgressMs;
};

constexpr int AXIS_COUNT = 2;
AxisState axes[AXIS_COUNT] = {};

constexpr unsigned long CONTROL_INTERVAL_US = 5000;
constexpr unsigned long PRINT_INTERVAL_MS = 50;
constexpr unsigned long TEST_TIMEOUT_MS = 1000;
constexpr unsigned long SETTLE_TIME_MS = 150;
constexpr unsigned long FEEDBACK_TIMEOUT_MS = 300;
constexpr unsigned long DIRECTION_CHANGE_GRACE_MS = 70;
constexpr int FEEDBACK_MIN_PWM = 30;

bool moving = false;
bool faulted = false;
bool settling = false;
unsigned long moveStartedMs = 0;
unsigned long settleStartedMs = 0;
unsigned long lastControlUs = 0;
unsigned long lastPrintMs = 0;
char inputLine[48];
size_t inputLength = 0;
bool invalidLine = false;

void encoderAChanged() {
  axes[0].count += digitalRead(configs[0].encoderA) != digitalRead(configs[0].encoderB) ? 1 : -1;
}

void encoderBChanged() {
  axes[1].count += digitalRead(configs[1].encoderA) != digitalRead(configs[1].encoderB) ? 1 : -1;
}

void readCounts(long counts[AXIS_COUNT]) {
  noInterrupts();
  counts[0] = axes[0].count;
  counts[1] = axes[1].count;
  interrupts();
}

float positionDegrees(int axis, long count) {
  return (count - axes[axis].zero) * 360.0f / configs[axis].countsPerRevolution;
}

int direction(int pwm) {
  return (pwm > 0) - (pwm < 0);
}

void drive(int axis, int pwm) {
  AxisState& state = axes[axis];
  const AxisConfig& config = configs[axis];
  if (pwm == state.appliedPwm) return;

  if (direction(pwm) != direction(state.appliedPwm)) {
    analogWrite(config.enable, 0);
    int hardwareDirection = config.motorSign * direction(pwm);
    digitalWrite(config.input1, hardwareDirection > 0 ? HIGH : LOW);
    digitalWrite(config.input2, hardwareDirection < 0 ? HIGH : LOW);
  }
  if (pwm != 0) analogWrite(config.enable, abs(pwm));
  state.appliedPwm = pwm;
}

void stop(bool fault) {
  for (int axis = 0; axis < AXIS_COUNT; ++axis) drive(axis, 0);
  moving = false;
  settling = false;
  faulted = fault;
}

bool feedbackOK(int axis, int pwm, long count, unsigned long nowMs) {
  AxisState& state = axes[axis];
  if (pwm == 0 || direction(pwm) != direction(state.appliedPwm)) {
    state.bestCount = count;
    state.directionStartedMs = nowMs;
    state.lastProgressMs = nowMs;
    return true;
  }

  long progress = (count - state.bestCount) * direction(pwm);
  if (progress > 0) {
    state.bestCount = count;
    state.lastProgressMs = nowMs;
  }
  const AxisConfig& config = configs[axis];
  float progressDegrees = progress * 360.0f / config.countsPerRevolution;
  bool wrongWay = nowMs - state.directionStartedMs >= DIRECTION_CHANGE_GRACE_MS &&
                  progressDegrees <= -config.wrongWayMargin;
  bool noFeedback = abs(pwm) >= FEEDBACK_MIN_PWM &&
                    nowMs - state.lastProgressMs >= FEEDBACK_TIMEOUT_MS;
  return !wrongWay && !noFeedback;
}

void control(unsigned long nowMs, const long counts[AXIS_COUNT]) {
  if (!moving) return;
  if (nowMs - moveStartedMs >= TEST_TIMEOUT_MS) {
    stop(true);
    return;
  }

  int commands[AXIS_COUNT] = {};
  bool bothInBand = true;
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    const AxisConfig& config = configs[axis];
    float position = positionDegrees(axis, counts[axis]);
    if (fabsf(position) >= config.travelLimit) {
      stop(true);
      return;
    }

    float error = axes[axis].target - position;
    if (fabsf(error) > config.tolerance) {
      bothInBand = false;
      const int pwm = constrain(static_cast<int>(config.kp * fabsf(error)), config.minPwm, config.maxPwm);
      commands[axis] = error < 0.0f ? -pwm : pwm;
    }
    if (!feedbackOK(axis, commands[axis], counts[axis], nowMs)) {
      stop(true);
      return;
    }
  }

  for (int axis = 0; axis < AXIS_COUNT; ++axis) drive(axis, commands[axis]);
  if (!bothInBand) {
    settling = false;
  } else if (!settling) {
    settleStartedMs = nowMs;
    settling = true;
  } else if (nowMs - settleStartedMs >= SETTLE_TIME_MS) {
    stop(false);
  }
}

const char* skipSpaces(const char* cursor) {
  while (isspace(static_cast<unsigned char>(*cursor))) ++cursor;
  return cursor;
}

bool parsePair(const char* line, float targets[AXIS_COUNT]) {
  if (strspn(line, "0123456789+-.eE, \t\r") != strlen(line)) return false;
  const char* cursor = line;
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    char* end;
    float value = strtof(cursor, &end);
    if (end == cursor || !isfinite(value) || fabsf(value) > configs[axis].targetLimit) return false;
    targets[axis] = value;
    cursor = skipSpaces(end);
    if (axis == 0) {
      if (*cursor != ',') return false;
      ++cursor;
    }
  }
  return *cursor == '\0';
}

void handleLine(const char* line) {
  const char* cursor = skipSpaces(line);
  if (*cursor == 's' && *skipSpaces(cursor + 1) == '\0') {
    stop(false);
    for (int queued = Serial.available(); queued > 0; --queued) Serial.read();
    return;
  }
  if (moving) return;

  if (*cursor == 'z' && *skipSpaces(cursor + 1) == '\0') {
    long counts[AXIS_COUNT];
    readCounts(counts);
    for (int axis = 0; axis < AXIS_COUNT; ++axis) axes[axis].zero = counts[axis];
    faulted = false;
    return;
  }

  float targets[AXIS_COUNT];
  if (faulted || !parsePair(cursor, targets)) return;
  for (int axis = 0; axis < AXIS_COUNT; ++axis) axes[axis].target = targets[axis];
  moveStartedMs = millis();
  moving = true;
}

void readSerial() {
  // Limit work per loop so input traffic cannot starve the control timer.
  for (int i = 0; i < 64 && Serial.available() > 0; ++i) {
    char ch = static_cast<char>(Serial.read());
    if (ch == '\n') {
      if (!invalidLine) {
        inputLine[inputLength] = '\0';
        handleLine(inputLine);
      }
      inputLength = 0;
      invalidLine = false;
    } else if (ch == '\0' || inputLength == sizeof(inputLine) - 1) {
      invalidLine = true;
    } else if (!invalidLine) {
      inputLine[inputLength++] = ch;
    }
  }
}

}  // namespace

void setup() {
  for (const AxisConfig& config : configs) {
    pinMode(config.enable, OUTPUT);
    digitalWrite(config.enable, LOW);
    pinMode(config.input1, OUTPUT);
    pinMode(config.input2, OUTPUT);
    digitalWrite(config.input1, LOW);
    digitalWrite(config.input2, LOW);
    pinMode(config.encoderA, INPUT_PULLUP);
    pinMode(config.encoderB, INPUT_PULLUP);
  }
  attachInterrupt(digitalPinToInterrupt(configs[0].encoderA), encoderAChanged, CHANGE);
  attachInterrupt(digitalPinToInterrupt(configs[1].encoderA), encoderBChanged, CHANGE);
  Serial.begin(115200);
}

void loop() {
  readSerial();
  unsigned long nowUs = micros();
  if (nowUs - lastControlUs < CONTROL_INTERVAL_US) return;
  lastControlUs = nowUs;

  unsigned long nowMs = millis();
  long counts[AXIS_COUNT];
  readCounts(counts);
  control(nowMs, counts);

  // Send one short CSV row per interval over the UNO R4 WiFi's UART bridge.
  if (nowMs - lastPrintMs >= PRINT_INTERVAL_MS) {
    lastPrintMs = nowMs;
    Serial.print(positionDegrees(0, counts[0]), 2);
    Serial.print(',');
    Serial.println(positionDegrees(1, counts[1]), 2);
  }
}
