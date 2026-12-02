/*
  Redone V3 pen plotter, Arduino UNO R4 WiFi + L298N.
  115200 baud, newline-delimited CSV. Angles are unwrapped shaft degrees.
  AREF registers a physical rack mark after power-up. ZERO separately sets
  the drawing origin with the stationary pen at its known clearance pose.
*/

#include <Arduino.h>
#include <ctype.h>
#include <errno.h>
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
  int minPwm, maxPwm;
  float targetLimit, travelLimit, tolerance, wrongWayMargin;
};

// The interrupt counts both edges of one channel (x2).
// EMG30: 360 output-shaft counts at x4 gives a nominal 180 at x2.
// Pololu #5222: 12 motor-shaft counts at x4 and 248.98:1 gives about 1494 at x2.
// Current A bench: invert drive polarity and use PWM 70 for the next startup test.
// B uses the unloaded bench drive settings for initial on-machine tuning.
// The first larger CAD-based trial uses +/-12 mm rack and +/-12 degrees arm.
// Verify drive direction and output scales on the actual motors before assembled operation.
const AxisConfig configs[] = {
  {2, 10, 4, 5, 6, 180.0f, -1, 6.5f, 0.0f, 0.0f, 70, 80, 65.49f, 70.0f, 1.0f, 2.0f},
  {3, 11, 7, 8, 9, 1494.0f, -1, 7.0f, 0.0f, 0.0f, 40, 50, 12.0f, 14.0f, 0.6f, 1.0f},
};

struct AxisState {
  volatile long count;
  long zero;
  int appliedPwm;
  long bestCount;
  unsigned long directionStartedMs, poweredWithoutProgressSinceMs, trackingProgressMs;
  bool trackingLag;
  float previousPosition, integralPwm;
};

constexpr int AXIS_COUNT = 2;
AxisState axes[AXIS_COUNT] = {};
// MotorA_SoftLimits records f as decreasing raw counts. Its measured limits
// are in its own coordinate system and cannot be copied onto the drawing zero.
constexpr long RACK_MARK_R = -190, RACK_MARK_F = 121;
constexpr long RACK_STOP_R = -186, RACK_STOP_F = 117;
struct RackReference {
  bool valid, penFitted;
  long rawAtMark, machineAtMark, low, high;
};
RackReference rack = {};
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
// A needs at most half a 2-degree encoder count. On B, 0.6 degrees
// corresponds to about 0.52 mm near home, pending installed-motion tests.
constexpr float ANGLE_EPSILON_DEG = 0.0001f;
constexpr unsigned long TRACKING_STALL_MS = 850;
constexpr unsigned long DIRECTION_CHANGE_GRACE_MS = 70;
constexpr int FEEDBACK_MIN_PWM = 30;

enum class Mode { Unhomed, Ready, Running, Fault };

struct Waypoint {
  float targets[AXIS_COUNT];
  unsigned long durationMs;
  bool checkpoint;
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

long rackPosition(long rawCount) {
  return rack.machineAtMark - (rawCount - rack.rawAtMark);
}

bool pastPenWindow(long pos) {
  return rack.penFitted && (pos < rack.low || pos > rack.high);
}

const char* rackDriveTrip(long count, int pwm) {
  if (!rack.valid) return "A_REFERENCE_REQUIRED";
  const long pos = rackPosition(count);
  // Controller PWM is signed in the raw encoder frame. A negative command
  // increases the signed rack position. Outside a bare stop, permit retreat.
  if ((pwm < 0 && pos >= RACK_STOP_F) || (pwm > 0 && pos <= RACK_STOP_R)) {
    return "A_MACHINE_LIMIT";
  }
  if (pastPenWindow(pos) || (rack.penFitted &&
      ((pwm < 0 && pos >= rack.high) || (pwm > 0 && pos <= rack.low)))) {
    return "PEN_WORK_LIMIT";
  }
  return nullptr;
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
    axes[axis].trackingLag = false;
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
    state.poweredWithoutProgressSinceMs = nowMs;
    return true;
  }

  const long progress = (count - state.bestCount) * direction(pwm);
  if (progress > 0) state.bestCount = count;
  const bool powerContinues = abs(state.appliedPwm) >= FEEDBACK_MIN_PWM && abs(pwm) >= FEEDBACK_MIN_PWM;
  if (!powerContinues || progress > 0) state.poweredWithoutProgressSinceMs = nowMs;

  const AxisConfig& config = configs[axis];
  const float progressDegrees = progress * 360.0f / config.countsPerRevolution;
  const bool wrongWay = nowMs - state.directionStartedMs >= DIRECTION_CHANGE_GRACE_MS &&
                        progressDegrees <= -config.wrongWayMargin;
  const bool noFeedback = powerContinues &&
                          nowMs - state.poweredWithoutProgressSinceMs >= FEEDBACK_TIMEOUT_MS;
  return !wrongWay && !noFeedback;
}

bool inPositionBand(int axis, float error) {
  return fabsf(error) <= configs[axis].tolerance + ANGLE_EPSILON_DEG;
}

bool trackingOK(int axis, float target, float position, unsigned long nowMs) {
  AxisState& state = axes[axis];
  const float error = target - position;
  if (inPositionBand(axis, error)) {
    state.trackingLag = false;
    return true;
  }
  // Compare against the same setpoint so that its motion cannot look like feedback.
  if (!state.trackingLag || fabsf(error) < fabsf(target - state.previousPosition)) {
    state.trackingProgressMs = nowMs;
  }
  state.trackingLag = true;
  return nowMs - state.trackingProgressMs < TRACKING_STALL_MS;
}

int positionCommand(int axis, float position, float error, float stepSeconds) {
  AxisState& state = axes[axis];
  const AxisConfig& config = configs[axis];
  const float velocity = (position - state.previousPosition) / stepSeconds;
  state.previousPosition = position;
  if (inPositionBand(axis, error)) {
    state.integralPwm = 0.0f;
    return 0;
  }

  const float limit = config.maxPwm;
  const float proportionalDerivative = config.kp * error - config.kd * velocity;
  const float integral = constrain(state.integralPwm + config.ki * error * stepSeconds, -limit, limit);
  const float output = proportionalDerivative + integral;
  if (fabsf(output) <= limit || output * error < 0.0f) state.integralPwm = integral;
  const int pwm = static_cast<int>(constrain(proportionalDerivative + state.integralPwm, -limit, limit));
  if (abs(pwm) < config.minPwm) return direction(pwm) * config.minPwm;
  return pwm;
}

// Interpolate both axes on a shared clock. Only user waypoints require
// measured settling, and RUN requires the final waypoint to be one of them.
void control(unsigned long nowMs, float stepSeconds, const long counts[AXIS_COUNT]) {
  if (mode != Mode::Running) return;
  if (nowMs - lastPingMs >= LINK_TIMEOUT_MS) {
    fail("LINK_TIMEOUT");
    return;
  }

  while (!plan[segment].checkpoint && nowMs - segmentStartedMs >= plan[segment].durationMs) {
    for (int axis = 0; axis < AXIS_COUNT; ++axis) segmentStart[axis] = plan[segment].targets[axis];
    segmentStartedMs += plan[segment].durationMs;
    ++segment;
  }
  const Waypoint& waypoint = plan[segment];
  const unsigned long elapsedMs = nowMs - segmentStartedMs;
  const bool atCheckpoint = elapsedMs >= waypoint.durationMs;
  if (atCheckpoint && elapsedMs - waypoint.durationMs >= SETTLE_TIMEOUT_MS) {
    fail("SETTLE_TIMEOUT");
    return;
  }
  const float fraction = atCheckpoint ? 1.0f : static_cast<float>(elapsedMs) / waypoint.durationMs;

  int commands[AXIS_COUNT] = {};
  bool bothInBand = true;
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    const AxisConfig& config = configs[axis];
    const float position = positionDegrees(axis, counts[axis]);
    if (fabsf(position) >= config.travelLimit) {
      fail("TRAVEL_LIMIT");
      return;
    }
    const float target = segmentStart[axis] + fraction * (waypoint.targets[axis] - segmentStart[axis]);
    const float error = target - position;
    const bool tracks = trackingOK(axis, target, position, nowMs);
    if (!inPositionBand(axis, error)) bothInBand = false;
    commands[axis] = positionCommand(axis, position, error, stepSeconds);

    if (!feedbackOK(axis, commands[axis], counts[axis], nowMs)) {
      // A lost/wrong A count also invalidates the physical rack position.
      if (axis == 0) rack.valid = false;
      fail("ENCODER");
      return;
    }
    if (!tracks) {
      fail("TRACKING");
      return;
    }
  }

  if (const char* reason = rackDriveTrip(counts[0], commands[0])) {
    fail(reason);
    return;
  }
  for (int axis = 0; axis < AXIS_COUNT; ++axis) drive(axis, commands[axis]);
  if (!atCheckpoint || !bothInBand) {
    settling = false;
  } else if (!settling) {
    settleStartedMs = nowMs;
    settling = true;
  } else if (nowMs - settleStartedMs >= SETTLE_TIME_MS) {
    ++segment;
    if (segment == planCount) {
      stop(Mode::Ready);
      Serial.println("DONE");
    } else {
      for (int axis = 0; axis < AXIS_COUNT; ++axis) segmentStart[axis] = waypoint.targets[axis];
      segmentStartedMs = nowMs;
      settling = false;
    }
  }
}

const char* skipSpaces(const char* cursor) {
  while (isspace(static_cast<unsigned char>(*cursor))) ++cursor;
  return cursor;
}

float measuredStartLimit(int axis) {
  const AxisConfig& config = configs[axis];
  const float degreesPerCount = 360.0f / config.countsPerRevolution;
  // Match the outermost encoder position that can pass a boundary checkpoint.
  const float count = floorf((config.targetLimit + config.tolerance + ANGLE_EPSILON_DEG) /
                            degreesPerCount);
  return fmaxf(config.targetLimit, count * degreesPerCount);
}

bool parseWaypoint(const char* cursor, Waypoint& waypoint) {
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    char* end;
    const float value = strtof(cursor, &end);
    if (end == cursor || !isfinite(value) || fabsf(value) > measuredStartLimit(axis) + ANGLE_EPSILON_DEG) {
      return false;
    }
    cursor = skipSpaces(end);
    if (*cursor != ',') return false;
    waypoint.targets[axis] = value;
    ++cursor;
  }
  cursor = skipSpaces(cursor);
  if (!isdigit(static_cast<unsigned char>(*cursor))) return false;
  char* end;
  const unsigned long milliseconds = strtoul(cursor, &end, 10);
  if (milliseconds < MIN_SEGMENT_MS || milliseconds > MAX_SEGMENT_MS) return false;
  cursor = skipSpaces(end);
  waypoint.checkpoint = true;
  if (*cursor == ',') {
    cursor = skipSpaces(cursor + 1);
    if (*cursor != '0' && *cursor != '1') return false;
    waypoint.checkpoint = *cursor == '1';
    cursor = skipSpaces(cursor + 1);
  }
  if (*cursor != '\0') return false;
  if (waypoint.checkpoint) {
    for (int axis = 0; axis < AXIS_COUNT; ++axis) {
      if (fabsf(waypoint.targets[axis]) > configs[axis].targetLimit + ANGLE_EPSILON_DEG) return false;
    }
  }
  waypoint.durationMs = milliseconds;
  return true;
}

bool planWithinTargetLimits(const long counts[AXIS_COUNT]) {
  if (!plan[planCount - 1].checkpoint) return false;
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    float previous = positionDegrees(axis, counts[axis]);
    if (fabsf(previous) > measuredStartLimit(axis) + ANGLE_EPSILON_DEG) return false;
    const float limit = configs[axis].targetLimit + ANGLE_EPSILON_DEG;
    for (size_t index = 0; index < planCount; ++index) {
      const float target = plan[index].targets[axis];
      // Outside the command band, interpolation may only hold or move inward.
      if (fabsf(target) > limit &&
          (fabsf(previous) <= limit || previous * target < 0.0f ||
           fabsf(target) > fabsf(previous) + ANGLE_EPSILON_DEG)) {
        return false;
      }
      previous = target;
    }
  }
  return true;
}

const char* rackPlanError(long rawStart) {
  if (!rack.valid) return "A_REFERENCE_REQUIRED";
  const long start = rackPosition(rawStart);
  if (pastPenWindow(start)) return "PEN_WORK_LIMIT";
  const float zero = rackPosition(axes[0].zero);
  const float countPerDegree = configs[0].countsPerRevolution / 360.0f;
  float previous = start;
  for (size_t i = 0; i < planCount; ++i) {
    const float target = zero - plan[i].targets[0] * countPerDegree;
    // Bare rack coast can leave the start past a stop. Intermediate samples
    // may then hold or approach the interior; checkpoints must be inside.
    if ((target > rack.high && (plan[i].checkpoint || target > previous)) ||
        (target < rack.low && (plan[i].checkpoint || target < previous))) {
      return rack.penFitted ? "PEN_WORK_LIMIT" : "A_MACHINE_LIMIT";
    }
    previous = target;
  }
  return nullptr;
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

bool parseStartCounts(const char* cursor, long counts[AXIS_COUNT]) {
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    char* end;
    errno = 0;
    counts[axis] = strtol(cursor, &end, 10);
    if (end == cursor || errno == ERANGE) return false;
    cursor = skipSpaces(end);
    if (axis + 1 < AXIS_COUNT) {
      if (*cursor != ',') return false;
      ++cursor;
    }
  }
  return *cursor == '\0';
}

bool stationary(const long counts[AXIS_COUNT]) {
  return counts[0] == observedCounts[0] && counts[1] == observedCounts[1] &&
         millis() - lastEncoderChangeMs >= ZERO_QUIET_MS;
}

bool parseRackReference(const char* args, RackReference& ref) {
  if (!args) return false;
  char* end;
  errno = 0;
  ref.machineAtMark = strtol(args, &end, 10);
  if (end == args || errno == ERANGE || *end != ',' ||
      ref.machineAtMark < RACK_MARK_R || ref.machineAtMark > RACK_MARK_F) return false;
  const char* config = end + 1;
  if (strcmp(config, "BARE") == 0) {
    ref.penFitted = false;
    ref.low = RACK_STOP_R;
    ref.high = RACK_STOP_F;
    return true;
  }
  long limits[2];
  if (strncmp(config, "PEN,", 4) != 0 || !parseStartCounts(config + 4, limits) ||
      limits[0] <= RACK_STOP_R || limits[0] >= limits[1] || limits[1] >= RACK_STOP_F) return false;
  ref.penFitted = true;
  ref.low = limits[0];
  ref.high = limits[1];
  return true;
}

void handleLine(char* command) {
  char* argument = strchr(command, ',');
  if (argument) *argument++ = '\0';
  const bool isAdd = strcmp(command, "ADD") == 0;
  const bool isRun = strcmp(command, "RUN") == 0;
  const bool isRef = strcmp(command, "AREF") == 0;
  if (!isAdd && !isRun && !isRef && argument) {
    error("LINE", "UNEXPECTED_ARGUMENT");
    return;
  }
  if (strcmp(command, "HELLO") == 0) {
    Serial.print("HELLO,3,");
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
  if (isRef || strcmp(command, "ZERO") == 0) {
    if (mode == Mode::Running) {
      error(command, "BUSY");
      return;
    }
    long counts[AXIS_COUNT];
    readCounts(counts);
    if (isRef) {
      stop(Mode::Unhomed);
      rack.valid = false;
    }
    if (!stationary(counts)) {
      error(command, "ENCODER_MOVING");
      return;
    }
    if (isRef) {
      RackReference ref = {};
      if (!parseRackReference(argument, ref)) {
        error(command, "ARGUMENT_OR_LIMIT");
        return;
      }
      ref.rawAtMark = counts[0];
      ref.valid = true;
      rack = ref;
      ok(command);
      return;
    }
    if (!rack.valid) {
      error(command, "A_REFERENCE_REQUIRED");
      return;
    }
    if (pastPenWindow(rackPosition(counts[0]))) {
      stop(Mode::Unhomed);
      error(command, "PEN_WORK_LIMIT");
      return;
    }
    for (int axis = 0; axis < AXIS_COUNT; ++axis) axes[axis].zero = counts[axis];
    stop(Mode::Ready);
    ok(command);
    return;
  }

  const bool isClear = strcmp(command, "CLEAR") == 0;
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
    long expected[AXIS_COUNT];
    if (!argument || !parseStartCounts(argument, expected)) {
      error(command, "ARGUMENT");
      return;
    }
    long counts[AXIS_COUNT];
    readCounts(counts);
    for (int axis = 0; axis < AXIS_COUNT; ++axis) {
      if (counts[axis] - axes[axis].zero != expected[axis]) {
        stop(Mode::Unhomed);
        error(command, "START_CHANGED");
        return;
      }
      const float position = positionDegrees(axis, counts[axis]);
      if (fabsf(position) >= configs[axis].travelLimit) {
        error(command, "TRAVEL_LIMIT");
        return;
      }
      segmentStart[axis] = position;
      axes[axis].previousPosition = position;
    }
    if (!planWithinTargetLimits(counts)) {
      error(command, "ARGUMENT_OR_LIMIT");
      return;
    }
    if (const char* reason = rackPlanError(counts[0])) {
      error(command, reason);
      return;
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
  Serial.print(',');
  if (rack.valid) Serial.print(rackPosition(counts[0]));
  else Serial.print('?');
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
  // Check the PWM already on the pins even between PID ticks and before
  // processing more serial input. An encoder edge can cross a stop before
  // the solver next requests PWM (including when the solver would reverse).
  if (mode == Mode::Running || mode == Mode::Ready) {
    long counts[AXIS_COUNT];
    readCounts(counts);
    if (const char* reason = rackDriveTrip(counts[0], axes[0].appliedPwm)) {
      fail(reason);
    }
  }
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
