/*
  Redone V3 pen plotter, Arduino UNO R4 WiFi + L298N.
  115200 baud, newline-delimited CSV. Angles are unwrapped shaft degrees.
  Set ZERO only after physically aligning the stationary mechanism.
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
  float kp, ki, kd;
  int maxPwm;
  float targetLimit, travelLimit, tolerance, wrongWayMargin;
};

// The interrupt counts both edges of one channel (x2).
// EMG30: 360 output-shaft counts at x4 gives a nominal 180 at x2.
// Pololu #5222: 12 motor-shaft counts at x4 and 248.98:1 gives about 1494 at x2.
// A uses the positive drive polarity from the 18 November Group 2 bench handoff.
// Verify drive direction and output scales on the actual motors before assembled operation.
const AxisConfig configs[] = {
  {2, 10, 4, 5, 6, 180.0f, +1, 6.5f, 0.0f, 0.0f, 100, 27.29f, 30.0f, 1.0f, 2.0f},
  {3, 11, 7, 8, 9, 1494.0f, -1, 6.0f, 0.0f, 0.0f, 50, 5.0f, 7.0f, 2.0f, 1.0f},
};

struct AxisState {
  volatile long count;
  long zero;
  int appliedPwm;
  long bestCount;
  unsigned long directionStartedMs, lastProgressMs;
  float previousPosition, integralPwm;
};

constexpr int AXIS_COUNT = 2;
AxisState axes[AXIS_COUNT] = {};
constexpr size_t MAX_WAYPOINTS = 120;
constexpr unsigned long MIN_SEGMENT_MS = 100;
constexpr unsigned long MAX_SEGMENT_MS = 10000;
constexpr unsigned long MAX_PLAN_MS = 120000;
constexpr unsigned long CONTROL_INTERVAL_US = 5000;
constexpr unsigned long PRINT_INTERVAL_MS = 50;
constexpr unsigned long LINK_TIMEOUT_MS = 1000;
constexpr unsigned long ZERO_QUIET_MS = 250;
constexpr unsigned long SETTLE_TIME_MS = 150;
constexpr unsigned long SETTLE_TIMEOUT_MS = 2000;
constexpr unsigned long FEEDBACK_TIMEOUT_MS = 300;
constexpr unsigned long DIRECTION_CHANGE_GRACE_MS = 70;
constexpr int FEEDBACK_MIN_PWM = 30;

enum class Mode { Unhomed, Ready, Running, Fault };

struct Waypoint {
  float targets[AXIS_COUNT];
  unsigned long durationMs;
};

void stop(Mode nextMode);
bool parseWaypoint(const char* cursor, Waypoint& waypoint);

Mode mode = Mode::Unhomed;
Waypoint plan[MAX_WAYPOINTS];
size_t planCount = 0, segment = 0;
unsigned long planDurationMs = 0;
float segmentStart[AXIS_COUNT] = {};
unsigned long segmentStartedMs = 0, lastPingMs = 0, settleStartedMs = 0;
bool settling = false;
long observedCounts[AXIS_COUNT] = {};
unsigned long lastEncoderChangeMs = 0, lastControlUs = 0, lastPrintMs = 0;
char inputLine[64];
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

void clearPlan() {
  planCount = 0;
  planDurationMs = 0;
}

void stop(Mode nextMode) {
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    drive(axis, 0);
    axes[axis].integralPwm = 0.0f;
  }
  clearPlan();
  mode = nextMode;
  settling = false;
}

void fail(const char* reason) {
  stop(Mode::Fault);
  Serial.print("FAULT,");
  Serial.println(reason);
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

int positionCommand(int axis, float position, float error, float stepSeconds) {
  AxisState& state = axes[axis];
  const AxisConfig& config = configs[axis];
  const float velocity = (position - state.previousPosition) / stepSeconds;
  state.previousPosition = position;
  if (fabsf(error) <= config.tolerance) {
    state.integralPwm = 0.0f;
    return 0;
  }

  const float limit = config.maxPwm;
  const float proportionalDerivative = config.kp * error - config.kd * velocity;
  const float integral = constrain(state.integralPwm + config.ki * error * stepSeconds, -limit, limit);
  const float output = proportionalDerivative + integral;
  if (fabsf(output) <= limit || output * error < 0.0f) state.integralPwm = integral;
  return static_cast<int>(constrain(proportionalDerivative + state.integralPwm, -limit, limit));
}

// Keep both axes on one waypoint clock, then settle at the last target.
void control(unsigned long nowMs, float stepSeconds, const long counts[AXIS_COUNT]) {
  if (mode != Mode::Running) return;
  if (nowMs - lastPingMs >= LINK_TIMEOUT_MS) {
    fail("LINK_TIMEOUT");
    return;
  }

  while (segment < planCount && nowMs - segmentStartedMs >= plan[segment].durationMs) {
    for (int axis = 0; axis < AXIS_COUNT; ++axis) segmentStart[axis] = plan[segment].targets[axis];
    segmentStartedMs += plan[segment].durationMs;
    ++segment;
  }
  const bool atFinalTarget = segment == planCount;
  if (atFinalTarget && nowMs - segmentStartedMs >= SETTLE_TIMEOUT_MS) {
    fail("SETTLE_TIMEOUT");
    return;
  }
  float fraction = 0.0f;
  if (!atFinalTarget) fraction = static_cast<float>(nowMs - segmentStartedMs) / plan[segment].durationMs;

  int commands[AXIS_COUNT] = {};
  bool bothInBand = true;
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    const AxisConfig& config = configs[axis];
    const float position = positionDegrees(axis, counts[axis]);
    if (fabsf(position) >= config.travelLimit) {
      fail("TRAVEL_LIMIT");
      return;
    }
    float target = segmentStart[axis];
    if (!atFinalTarget) target += fraction * (plan[segment].targets[axis] - target);
    const float error = target - position;
    if (fabsf(error) > config.tolerance) bothInBand = false;
    commands[axis] = positionCommand(axis, position, error, stepSeconds);

    if (!feedbackOK(axis, commands[axis], counts[axis], nowMs)) {
      fail("ENCODER");
      return;
    }
  }

  for (int axis = 0; axis < AXIS_COUNT; ++axis) drive(axis, commands[axis]);
  if (!atFinalTarget || !bothInBand) {
    settling = false;
  } else if (!settling) {
    settleStartedMs = nowMs;
    settling = true;
  } else if (nowMs - settleStartedMs >= SETTLE_TIME_MS) {
    stop(Mode::Ready);
    Serial.println("DONE");
  }
}

const char* skipSpaces(const char* cursor) {
  while (isspace(static_cast<unsigned char>(*cursor))) ++cursor;
  return cursor;
}

bool parseWaypoint(const char* cursor, Waypoint& waypoint) {
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    char* end;
    const float value = strtof(cursor, &end);
    if (end == cursor || !isfinite(value) || fabsf(value) > configs[axis].targetLimit) return false;
    cursor = skipSpaces(end);
    if (*cursor != ',') return false;
    waypoint.targets[axis] = value;
    ++cursor;
  }
  cursor = skipSpaces(cursor);
  if (!isdigit(static_cast<unsigned char>(*cursor))) return false;
  char* end;
  const unsigned long milliseconds = strtoul(cursor, &end, 10);
  if (*skipSpaces(end) != '\0' || milliseconds < MIN_SEGMENT_MS || milliseconds > MAX_SEGMENT_MS) return false;
  waypoint.durationMs = milliseconds;
  return true;
}

void ok(const char* command) {
  Serial.print("OK,");
  Serial.println(command);
}

void error(const char* command, const char* reason) {
  Serial.print("ERR,");
  Serial.print(command);
  Serial.print(',');
  Serial.println(reason);
}

void handleLine(char* command) {
  char* argument = strchr(command, ',');
  if (argument) *argument++ = '\0';
  const bool isAdd = strcmp(command, "ADD") == 0;
  if (!isAdd && argument) {
    error("LINE", "UNEXPECTED_ARGUMENT");
    return;
  }
  if (strcmp(command, "HELLO") == 0) {
    Serial.print("HELLO,1,");
    Serial.println(static_cast<unsigned int>(MAX_WAYPOINTS));
    return;
  }
  if (strcmp(command, "PING") == 0) {
    lastPingMs = millis();
    return;
  }
  if (strcmp(command, "STOP") == 0) {
    stop(Mode::Unhomed);
    ok(command);
    return;
  }
  if (strcmp(command, "ZERO") == 0) {
    if (mode == Mode::Running) {
      error(command, "BUSY");
      return;
    }
    long counts[AXIS_COUNT];
    readCounts(counts);
    if (counts[0] != observedCounts[0] || counts[1] != observedCounts[1] ||
        millis() - lastEncoderChangeMs < ZERO_QUIET_MS) {
      error(command, "ENCODER_MOVING");
      return;
    }
    for (int axis = 0; axis < AXIS_COUNT; ++axis) axes[axis].zero = counts[axis];
    stop(Mode::Ready);
    ok(command);
    return;
  }

  const bool isClear = strcmp(command, "CLEAR") == 0;
  const bool isRun = strcmp(command, "RUN") == 0;
  if (!isClear && !isAdd && !isRun) {
    error("LINE", "UNKNOWN_COMMAND");
    return;
  }
  if (mode != Mode::Ready) {
    error(command, "NOT_READY");
    return;
  }
  if (isClear) {
    clearPlan();
  } else if (isAdd) {
    Waypoint waypoint;
    if (!argument || !parseWaypoint(argument, waypoint)) {
      error(command, "ARGUMENT_OR_LIMIT");
      return;
    }
    if (planCount == MAX_WAYPOINTS || planDurationMs + waypoint.durationMs > MAX_PLAN_MS) {
      error(command, "PLAN_FULL");
      return;
    }
    plan[planCount++] = waypoint;
    planDurationMs += waypoint.durationMs;
  } else {
    if (planCount == 0) {
      error(command, "EMPTY_PLAN");
      return;
    }
    long counts[AXIS_COUNT];
    readCounts(counts);
    for (int axis = 0; axis < AXIS_COUNT; ++axis) {
      const float position = positionDegrees(axis, counts[axis]);
      if (fabsf(position) >= configs[axis].travelLimit) {
        error(command, "TRAVEL_LIMIT");
        return;
      }
      segmentStart[axis] = position;
      axes[axis].previousPosition = position;
    }
    segment = 0;
    segmentStartedMs = millis();
    lastPingMs = segmentStartedMs;
    mode = Mode::Running;
  }
  ok(command);
}

void readSerial() {
  // Limit work per loop so input traffic cannot starve the control timer.
  for (int i = 0; i < 64 && Serial.available() > 0; ++i) {
    char ch = static_cast<char>(Serial.read());
    if (ch == '\n') {
      if (invalidLine) {
        error("LINE", "TOO_LONG_OR_INVALID");
      } else if (inputLength > 0) {
        if (inputLine[inputLength - 1] == '\r') --inputLength;
        inputLine[inputLength] = '\0';
        if (inputLength > 0) handleLine(inputLine);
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

const char* modeName() {
  switch (mode) {
    case Mode::Unhomed: return "UNHOMED";
    case Mode::Ready: return "READY";
    case Mode::Running: return "RUNNING";
    case Mode::Fault: return "FAULT";
  }
  return "FAULT";
}

void printState(const long counts[AXIS_COUNT]) {
  Serial.print("STATE,");
  Serial.print(modeName());
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    Serial.print(',');
    Serial.print(positionDegrees(axis, counts[axis]), 3);
  }
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    Serial.print(',');
    Serial.print(counts[axis] - axes[axis].zero);
  }
  Serial.println();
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
  lastEncoderChangeMs = millis();
}

void loop() {
  readSerial();
  const unsigned long nowUs = micros();
  const unsigned long stepUs = nowUs - lastControlUs;
  if (stepUs < CONTROL_INTERVAL_US) return;
  lastControlUs = nowUs;

  const unsigned long nowMs = millis();
  long counts[AXIS_COUNT];
  readCounts(counts);
  if (counts[0] != observedCounts[0] || counts[1] != observedCounts[1]) {
    lastEncoderChangeMs = nowMs;
    for (int axis = 0; axis < AXIS_COUNT; ++axis) observedCounts[axis] = counts[axis];
  }

  control(nowMs, min(stepUs, 50000UL) * 1.0e-6f, counts);
  if (nowMs - lastPrintMs >= PRINT_INTERVAL_MS) {
    lastPrintMs = nowMs;
    printState(counts);
  }
}
