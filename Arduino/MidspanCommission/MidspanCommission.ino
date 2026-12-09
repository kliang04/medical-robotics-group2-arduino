#include <Arduino.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#include <string.h>

struct Axis {
  uint8_t encoder, phase, in1, in2, enable;
  int window, maxMs, maxStep, minReserve, driveSign, localSign;
};
const Axis axes[] = {
  {2, 10, 4, 5, 6, 8, 35, 2, 3, 1, -1},
  {3, 11, 7, 8, 9, 18, 45, 6, 4, -1, 1},
};
constexpr int maxPwm = 80;
constexpr uint32_t quietUs = 300000, settleLimitUs = 1500000;
constexpr uint32_t linkUs = 1000000, armUs = 2000000;

enum Mode { LOCKED, IDLE, ARMED, PULSE, SETTLING, FAULT };
const char* modeNames[] = {"LOCKED", "IDLE", "ARMED", "PULSE", "SETTLING", "FAULT"};
Mode mode = LOCKED;

struct Position {
  int32_t value[2];
  uint32_t epoch;
};
volatile uint32_t raw[2] = {}, epoch = 0;
uint32_t origin[2] = {};
volatile bool haveWindow = false, sessionActive = false;
volatile bool windowFault = false, lockedMotion = false;
bool stopConfirmed = false;
int limits[4];
char sid[9] = "";
// Retain accepted IDs until reset. Exhaustion fails closed.
uint32_t usedIds[128];
size_t usedCount = 0;
uint32_t sequence = 0, pingAt = 0, armedAt = 0, pulseAt = 0;
bool seenPing = false;
Position observed = {}, armedPosition = {};
uint32_t changedAt = 0;

struct Request {
  uint32_t number;
  int axis, dir, pwm, ms, step, reserve;
} request;

struct Sample {
  char sid[9];
  int32_t start, trip, off;
  uint32_t offUs;
  const char* trigger;
} sample;

enum Watch { NONE, STARTING, POWERED, COAST };
volatile Watch watch = NONE;
volatile bool wrongWay = false, otherMoved = false;
volatile bool feedback = false, stepReached = false;
volatile int32_t stepTrip = 0;
volatile int32_t peak = 0, rebound = 0;
volatile bool coastExceeded = false;

char rx[256];
size_t rxSize = 0;
bool discard = false, trailingCR = false;

constexpr size_t txSlots = 8, frameSize = 160;
char tx[txSlots][frameSize];
size_t txHead = 0, txCount = 0, txOffset = 0;
char sampleFrame[frameSize] = "";
size_t sampleOffset = 0;

int32_t local(int a, uint32_t count) {
  return static_cast<int32_t>(axes[a].localSign < 0 ? origin[a] - count : count - origin[a]);
}

bool inside(int axis, int32_t position) {
  return position >= limits[2 * axis] && position <= limits[2 * axis + 1];
}

void encoderEdge(int a) {
  const Axis& axis = axes[a];
  const int delta = digitalRead(axis.encoder) != digitalRead(axis.phase) ? 1 : -1;
  raw[a] += delta;
  ++epoch;
  if (haveWindow) {
    if (!inside(0, local(0, raw[0])) || !inside(1, local(1, raw[1]))) windowFault = true;
    if (!sessionActive) lockedMotion = true;
  }
  if (watch == NONE || watch == STARTING) return;
  if (a != request.axis) {
    otherMoved = true;
    return;
  }
  const int32_t position = local(a, raw[a]);
  if (watch == POWERED) {
    if (delta * axis.localSign != request.dir) {
      wrongWay = true;
    } else if (micros() - pulseAt < uint32_t(request.ms) * 1000) {
      feedback = true;
      if (!stepReached && int64_t(request.dir) * (int64_t(position) - sample.start) >= request.step) {
        stepTrip = position;
        stepReached = true;
      }
    }
    return;
  }
  const int64_t retreat = int64_t(request.dir) * (int64_t(peak) - position);
  if (retreat < 0) peak = position;
  if (retreat > rebound) rebound = retreat > INT32_MAX ? INT32_MAX : int32_t(retreat);
  if (int64_t(request.dir) * (int64_t(position) - sample.off) > request.reserve ||
      int64_t(request.dir) * (int64_t(position) - sample.start) > request.step + request.reserve ||
      position < limits[2 * a] || position > limits[2 * a + 1]) coastExceeded = true;
}

void edgeA() { encoderEdge(0); }
void edgeB() { encoderEdge(1); }

Position snapshot() {
  noInterrupts();
  Position p = {{local(0, raw[0]), local(1, raw[1])}, epoch};
  interrupts();
  return p;
}

void reply(const char* format, ...) {
  if (txCount == txSlots) return;
  va_list args;
  va_start(args, format);
  vsnprintf(tx[(txHead + txCount) % txSlots], frameSize, format, args);
  va_end(args);
  ++txCount;
}

void serviceTx() {
  // UART writes can wait for a TX interrupt. Run only from loop's
  // interrupt-enabled tail, after motion service and outside motor startup/power.
  if (mode == PULSE || watch == STARTING || watch == POWERED) return;
  const bool sendSample = sampleOffset || (!txCount && sampleFrame[0]);
  if (!sendSample && !txCount) return;
  const int capacity = Serial.availableForWrite();
  const char* line = sendSample ? sampleFrame : tx[txHead];
  size_t& offset = sendSample ? sampleOffset : txOffset;
  const size_t length = strlen(line);
  const size_t remaining = length - offset;
  if (!remaining) return;
  // UNO R4 WiFi's UART inherits Print's zero-capacity default. Probe with
  // a bounded write and use its return value to track actual progress.
  const size_t limit = capacity > 0 ? size_t(capacity) : 16;
  const size_t chunk = remaining < limit ? remaining : limit;
  offset += Serial.write(reinterpret_cast<const uint8_t*>(line + offset), chunk);
  if (offset != length) return;
  offset = 0;
  if (sendSample) {
    sampleFrame[0] = 0;
  } else {
    txHead = (txHead + 1) % txSlots;
    --txCount;
  }
}

void outputsOff() {
  for (const Axis& axis : axes) analogWrite(axis.enable, 0);
  for (const Axis& axis : axes) {
    digitalWrite(axis.in1, LOW);
    digitalWrite(axis.in2, LOW);
  }
}

void cutPower(const char* trigger, int32_t trip) {
  const int a = request.axis;
  analogWrite(axes[a].enable, 0);
  noInterrupts();
  sample.offUs = micros();
  sample.off = local(a, raw[a]);
  sample.trip = trip;
  sample.trigger = trigger;
  peak = sample.off;
  rebound = 0;
  coastExceeded = !inside(a, sample.off) || int64_t(request.dir) * (int64_t(sample.off) - sample.start) >
                  request.step + request.reserve;
  watch = COAST;
  observed = {{local(0, raw[0]), local(1, raw[1])}, epoch};
  interrupts();
  changedAt = sample.offUs;
  outputsOff();
  mode = SETTLING;
}

bool finishSample(bool stable) {
  noInterrupts();
  if (stable && (epoch != observed.epoch || windowFault || otherMoved || coastExceeded)) {
    interrupts();
    return false;
  }
  const int32_t farthest = peak, retreat = rebound;
  const int32_t last = local(request.axis, raw[request.axis]);
  watch = NONE;
  interrupts();
  snprintf(sampleFrame, sizeof sampleFrame,
           "SAMPLE,%s,%lu,%c,%d,%s,%ld,%ld,%ld,%ld,%ld,%ld,%lu,%s\n",
           sample.sid, (unsigned long)request.number, 'A' + request.axis, request.dir,
           sample.trigger, (long)sample.start, (long)sample.trip, (long)sample.off,
           (long)farthest, (long)retreat, (long)last, (unsigned long)sample.offUs,
           stable ? "STABLE" : "TRUNCATED");
  return true;
}

void revoke(const char* trigger, const char* fault) {
  sessionActive = false;
  if (mode == PULSE) {
    const Position p = snapshot();
    cutPower(trigger, p.value[request.axis]);
  } else {
    outputsOff();
  }
  if (mode == SETTLING) finishSample(false);
  mode = fault || mode == FAULT ? FAULT : LOCKED;
  sid[0] = 0;
  seenPing = false;
  if (fault) reply("FAULT,%s\n", fault);
}

void serviceMotion() {
  const Position p = snapshot();
  const uint32_t now = micros();
  if (p.epoch != observed.epoch) changedAt = now;
  observed = p;

  if (mode == FAULT) return;
  if (windowFault || lockedMotion) {
    revoke("FAULT", windowFault ? "WINDOW" : "LOCKED_MOTION");
    return;
  }
  if (mode == LOCKED) return;
  if ((seenPing || mode == IDLE) && now - pingAt >= linkUs) {
    revoke("LINK", nullptr);
    return;
  }
  if (!inside(0, p.value[0]) || !inside(1, p.value[1])) {
    revoke("FAULT", "WINDOW");
    return;
  }
  if (mode == ARMED && now - armedAt >= armUs) mode = IDLE;
  if (mode != PULSE && mode != SETTLING) return;

  const int32_t current = p.value[request.axis];
  if (otherMoved) {
    revoke("FAULT", "OTHER_AXIS");
  } else if (wrongWay) {
    revoke("FAULT", "REVERSE");
  } else if (mode == PULSE) {
    if (stepReached) {
      cutPower("STEP", stepTrip);
    } else if (now - pulseAt >= uint32_t(request.ms) * 1000) {
      if (!feedback) revoke("FAULT", "NO_FEEDBACK");
      else cutPower("TIMER", current);
    }
  } else if (coastExceeded) {
    revoke("FAULT", "COAST");
  } else if (now - sample.offUs >= settleLimitUs) {
    revoke("FAULT", "UNSTABLE");
  } else if (now - changedAt >= quietUs && now - sample.offUs >= quietUs) {
    if (finishSample(true)) mode = IDLE;
  }
}

bool parseUnsigned(const char* s, uint32_t& value) {
  value = 0;
  if (!*s) return false;
  for (; *s; ++s) {
    if (*s < '0' || *s > '9') return false;
    const uint32_t digit = *s - '0';
    if (value > (UINT32_MAX - digit) / 10) return false;
    value = value * 10 + digit;
  }
  return true;
}

bool parseSmall(const char* s, int& value, int magnitude) {
  const bool negative = *s == '-';
  uint32_t number;
  if (!parseUnsigned(s + negative, number) || number > uint32_t(magnitude)) return false;
  value = negative ? -int(number) : int(number);
  return true;
}

bool parseSid(const char* s, uint32_t& id) {
  if (strlen(s) != 8) return false;
  id = 0;
  for (; *s; ++s) {
    if (*s >= '0' && *s <= '9') id = (id << 4) | (*s - '0');
    else if (*s >= 'A' && *s <= 'F') id = (id << 4) | (*s - 'A' + 10);
    else return false;
  }
  return true;
}

bool openWindow(char** fields, uint32_t now) {
  uint32_t id;
  int proposed[4];
  if (mode != LOCKED || !stopConfirmed || !parseSid(fields[1], id) ||
      usedCount == sizeof usedIds / sizeof usedIds[0]) return false;
  for (size_t i = 0; i < usedCount; ++i) {
    if (usedIds[i] == id) return false;
  }
  for (int i = 0; i < 4; ++i) {
    if (!parseSmall(fields[i + 2], proposed[i], axes[i / 2].window)) return false;
    if (i % 2 ? proposed[i] < 0 : proposed[i] > 0) return false;
    if (haveWindow && (i % 2 ? proposed[i] > limits[i] : proposed[i] < limits[i])) return false;
  }
  if (!haveWindow && now - changedAt < quietUs) return false;
  noInterrupts();
  bool valid = !windowFault && !lockedMotion;
  if (haveWindow) {
    for (int a = 0; a < 2; ++a) {
      const int32_t position = local(a, raw[a]);
      if (position < proposed[2 * a] || position > proposed[2 * a + 1]) valid = false;
    }
  } else if (epoch != observed.epoch) {
    valid = false;
  } else {
    origin[0] = raw[0];
    origin[1] = raw[1];
  }
  if (valid) {
    memcpy(limits, proposed, sizeof limits);
    haveWindow = true;
    sessionActive = true;
  }
  interrupts();
  if (!valid) return false;
  stopConfirmed = false;
  strcpy(sid, fields[1]);
  usedIds[usedCount++] = id;
  sequence = 0;
  pingAt = now;
  seenPing = false;
  mode = IDLE;
  return true;
}

bool budget(int a, int dir, int step, int reserve, int32_t position) {
  const int32_t available = dir > 0 ? limits[2 * a + 1] - position : position - limits[2 * a];
  return available >= step + reserve;
}

bool armRequest(char** fields, uint32_t now) {
  uint32_t n;
  if (mode != IDLE || sampleFrame[0] || !seenPing || now - pingAt >= linkUs ||
      !parseUnsigned(fields[2], n) || sequence == UINT32_MAX || n != sequence + 1 ||
      now - changedAt < quietUs) return false;
  if (strcmp(fields[3], "A") && strcmp(fields[3], "B")) return false;
  const int a = fields[3][0] - 'A';
  const Axis& axis = axes[a];
  int dir, pwm, ms, step, reserve;
  if (!parseSmall(fields[4], dir, 1) || !dir ||
      !parseSmall(fields[5], pwm, maxPwm) || pwm <= 0 ||
      !parseSmall(fields[6], ms, axis.maxMs) || ms <= 0 ||
      !parseSmall(fields[7], step, axis.maxStep) || step <= 0 ||
      !parseSmall(fields[8], reserve, 2 * axis.window) || reserve < axis.minReserve) return false;
  const Position p = snapshot();
  if (p.epoch != observed.epoch || !inside(0, p.value[0]) || !inside(1, p.value[1]) ||
      !budget(a, dir, step, reserve, p.value[a])) return false;
  request = {n, a, dir, pwm, ms, step, reserve};
  sequence = n;
  armedPosition = p;
  armedAt = now;
  mode = ARMED;
  return true;
}

#if defined(ARDUINO_UNOWIFIR4)
uint8_t encoderPendingMask() {
  uint8_t pending = 0;
  // UNO R4 WiFi maps D2 to ICU IRQ1 and D3 to ICU IRQ0.
  for (uint32_t link : R_ICU->IELSR) {
    const uint32_t event = link & R_ICU_IELSR_IELS_Msk;
    if (!(link & R_ICU_IELSR_IR_Msk)) continue;
    if (event == ELC_EVENT_ICU_IRQ1) pending |= 1;
    if (event == ELC_EVENT_ICU_IRQ0) pending |= 2;
  }
  return pending;
}

void startCommitBoundary() { __DMB(); }
void drainStartingInterrupts() {
  interrupts();
  __ISB();
}
#endif

uint8_t encoderLevels() {
  uint8_t levels = 0;
  for (const Axis& axis : axes) {
    levels = (levels << 1) | (digitalRead(axis.encoder) == HIGH);
    levels = (levels << 1) | (digitalRead(axis.phase) == HIGH);
  }
  return levels;
}

bool abortStart(int active) {
  analogWrite(axes[active].enable, 0);
  analogWrite(axes[1 - active].enable, 0);
  for (const Axis& axis : axes) {
    digitalWrite(axis.in1, LOW);
    digitalWrite(axis.in2, LOW);
  }
  watch = NONE;
  interrupts();
  sessionActive = false;
  sid[0] = 0;
  seenPing = false;
  mode = FAULT;
  reply("FAULT,%s\n", windowFault ? "WINDOW" : "PRESTART_MOTION");
  return false;
}

bool go(const char* number, uint32_t now) {
  uint32_t n;
  if (mode != ARMED || !parseUnsigned(number, n) || n != sequence) return false;
  mode = IDLE;
  const int a = request.axis;
  const Axis& axis = axes[a];
  const int hardware = axis.driveSign * request.dir;
  strcpy(sample.sid, sid);
  noInterrupts();
  const uint8_t startLevels = encoderLevels();
  const Position p = {{local(0, raw[0]), local(1, raw[1])}, epoch};
  if (windowFault || lockedMotion || now - armedAt >= armUs ||
      !seenPing || now - pingAt >= linkUs || now - changedAt < quietUs ||
      p.epoch != armedPosition.epoch || !inside(0, p.value[0]) || !inside(1, p.value[1]) ||
      !budget(a, request.dir, request.step, request.reserve, p.value[a])) {
    interrupts();
    return false;
  }

  digitalWrite(axis.in1, hardware > 0 ? HIGH : LOW);
  digitalWrite(axis.in2, hardware < 0 ? HIGH : LOW);
  sample.start = p.value[a];
  wrongWay = false;
  otherMoved = false;
  feedback = false;
  stepReached = false;
  watch = STARTING;
  pulseAt = micros();
  const uint8_t pendingAtTimestamp = encoderPendingMask();
  const uint8_t levelsBeforeWrite = encoderLevels();
  const uint8_t pendingBeforeWrite = encoderPendingMask();
  if (pendingAtTimestamp || levelsBeforeWrite != startLevels || pendingBeforeWrite) {
    return abortStart(a);
  }

  analogWrite(axis.enable, request.pwm);
  // Keep both ICU latches intact until each has been read after this boundary.
  // A clean scan excludes earlier edges even though the slots are read in order.
  startCommitBoundary();
  const uint8_t levelsAfterBoundary = encoderLevels();
  const uint8_t pendingAfterBoundary = encoderPendingMask();
  if (levelsAfterBoundary != startLevels || pendingAfterBoundary) return abortStart(a);

  // Deliver IRQs that raced the scan while STARTING blocks feedback.
  // Pending edges in the next masked interval belong after the boundary.
  drainStartingInterrupts();
  noInterrupts();
  if (epoch != p.epoch) return abortStart(a);
  watch = POWERED;
  mode = PULSE;
  interrupts();
  return true;
}

void command() {
  char* fields[9] = {rx};
  size_t count = 1;
  for (char* s = rx; *s; ++s) {
    if (*s != ',') continue;
    if (count == 9) return;
    *s = 0;
    fields[count++] = s + 1;
  }
  const char* op = fields[0];
  if (!strcmp(op, "STOP") && count == 1) {
    revoke("STOP", nullptr);
    stopConfirmed = mode == LOCKED;
    // Keep partially written frames intact and queue the ACK before a new sample.
    if (txCount == txSlots) --txCount;
    reply("OK,STOP\n");
    return;
  }
  serviceMotion();
  const uint32_t now = micros();
  if (!strcmp(op, "PING") && count == 2) {
    if (sid[0] && !strcmp(sid, fields[1])) {
      pingAt = now;
      seenPing = true;
    }
    return;
  }
  // Under transmit backpressure no new command may arm or energize.
  if (txCount >= txSlots - 2) return;
  if (!strcmp(op, "HELLO") && count == 1) {
    reply("HELLO,MC,1\n");
  } else if (!strcmp(op, "STATE?") && count == 1) {
    const Position p = snapshot();
    if (haveWindow) reply("STATE,%s,%ld,%ld\n", modeNames[mode], (long)p.value[0], (long)p.value[1]);
    else reply("STATE,%s,?,?\n", modeNames[mode]);
  } else if (!strcmp(op, "OPEN")) {
    if (count == 6 && openWindow(fields, now)) reply("OK,%s,OPEN\n", sid);
    else reply("ERR,OPEN,REJECTED\n");
  } else if (!strcmp(op, "ALIGN") || !strcmp(op, "ARM") || !strcmp(op, "GO")) {
    if (count < 2 || !sid[0] || strcmp(sid, fields[1])) {
      reply("ERR,%s,SID\n", op);
    } else if (!strcmp(op, "ALIGN") && count == 2 && mode == IDLE &&
               seenPing && now - changedAt >= quietUs) {
      const Position p = snapshot();
      if (p.epoch == observed.epoch && inside(0, p.value[0]) && inside(1, p.value[1]))
        reply("ALIGNED,%s,%ld,%ld\n", sid, (long)p.value[0], (long)p.value[1]);
      else reply("ERR,ALIGN,MOVING\n");
    } else if (!strcmp(op, "ARM") && count == 9 && armRequest(fields, now)) {
      reply("ARMED,%s,%lu\n", sid, (unsigned long)sequence);
    } else if (!strcmp(op, "GO") && count == 3 && go(fields[2], now)) {
      // SAMPLE is the completion event. There is no GO acknowledgment.
    } else {
      reply("ERR,%s,REJECTED\n", op);
    }
  } else {
    reply("ERR,COMMAND,UNKNOWN\n");
  }
}

void setup() {
  for (const Axis& axis : axes) {
    pinMode(axis.enable, OUTPUT);
    digitalWrite(axis.enable, LOW);
    pinMode(axis.in1, OUTPUT);
    pinMode(axis.in2, OUTPUT);
    pinMode(axis.encoder, INPUT_PULLUP);
    pinMode(axis.phase, INPUT_PULLUP);
  }
  outputsOff();
  attachInterrupt(digitalPinToInterrupt(axes[0].encoder), edgeA, CHANGE);
  attachInterrupt(digitalPinToInterrupt(axes[1].encoder), edgeB, CHANGE);
  changedAt = micros();
  Serial.begin(115200);
}

void loop() {
  serviceMotion();
  for (int i = 0; i < 32 && Serial.available(); ++i) {
    const int byte = Serial.read();
    if (byte == '\n') {
      if (!discard && rxSize) {
        rx[rxSize] = 0;
        command();
      }
      rxSize = 0;
      discard = trailingCR = false;
    } else if (byte == '\r' && !trailingCR) {
      trailingCR = true;
    } else if (trailingCR || byte < 32 || byte > 126 || rxSize == 255) {
      discard = true;
    } else if (!discard) {
      rx[rxSize++] = char(byte);
    }
    serviceMotion();
  }
  serviceTx();
}
