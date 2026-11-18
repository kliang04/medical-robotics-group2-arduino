// Group 2, Arduino UNO R4 WiFi. Serial Monitor: 115200 baud, New Line.
// F = absolute +10 degrees, R = absolute zero, +5 = 5 degrees from current position.
// S = stop, Z = set zero, ? = help.
// Adjust while idle: kp 6, min 0, max 50. Settings last until reset.
// B: Cout D3, Dout D11, IN3 D7, IN4 D8, ENB D9. A stays disabled.
#include <Arduino.h>
#include <ctype.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

constexpr int Cout = 3, Dout = 11, In3 = 7, In4 = 8, EnB = 9;
constexpr int In1 = 4, In2 = 5, EnA = 6;
constexpr float CountsPerRev = 1494.0f, Tolerance = 2.0f, TravelLimit = 15.0f;
float kp = 6.0f, target = 0.0f;
int minPwm = 0, maxPwm = 50, applied = 0;
volatile long totalCount = 0;
long zeroCount = 0, bestCount = 0, lastSeenCount = 0;
uint32_t lastChangeMs, startMs, progressMs, directionMs, bandMs, controlUs, printMs, stopMs;
bool active = false, inBand = false, reportAfterStop = false;
const char* result = "READY";
char line[48];
size_t length = 0;
bool badLine = false, busyLine = false;

void encoderChanged() {
  totalCount += digitalRead(Cout) != digitalRead(Dout) ? 1 : -1;
}

long readCount() {
  noInterrupts();
  long count = totalCount;
  interrupts();
  return count;
}

int signOf(int n) { return (n > 0) - (n < 0); }

void drive(int pwm) {
  if (pwm == applied) return;
  if (signOf(pwm) != signOf(applied)) {
    analogWrite(EnB, 0);
    digitalWrite(In3, pwm < 0 ? HIGH : LOW);
    digitalWrite(In4, pwm > 0 ? HIGH : LOW);
  }
  if (pwm != 0) analogWrite(EnB, abs(pwm));
  applied = pwm;
}

void showStatus(const char* label) {
  long net = readCount() - zeroCount;
  Serial.print(label);
  Serial.print(" result="); Serial.print(result);
  Serial.print(" target="); Serial.print(target);
  Serial.print(" angle="); Serial.print(net * (360.0f / CountsPerRev), 2);
  Serial.print(" net="); Serial.print(net);
  Serial.print(" pwm="); Serial.println(applied);
}

void settings() {
  Serial.print("SET kp="); Serial.print(kp, 3);
  Serial.print(" min="); Serial.print(minPwm);
  Serial.print(" max="); Serial.println(maxPwm);
}

void help() {
  settings();
  showStatus("STATUS");
  Serial.println("F: absolute +10 deg | R: return to 0 deg | +5: add 5 deg from current angle");
  Serial.println("S: stop | Z: set current zero | targets must be inside +/-15 deg");
  Serial.println("kp 6 | min 0 | max 50 | ?: settings and status");
  Serial.println("Limits: 0 < kp <= 20; 0 <= min <= max <= 80; max >= 1.");
}

void finish(const char* why) {
  drive(0);
  active = false;
  result = why;
  stopMs = millis();
  reportAfterStop = true;
  // Discard queued commands so an aborted or finished move cannot restart.
  for (int n = Serial.available(); n > 0; --n) Serial.read();
  if (length || badLine) busyLine = true;
  showStatus("END");
}

void startMove(float nextTarget) {
  if (fabsf(nextTarget) >= TravelLimit) {
    Serial.println("ERR target must be strictly inside +/-15 deg");
    return;
  }
  target = nextTarget;
  startMs = millis();
  inBand = false;
  active = true;
  result = "MOVING";
  reportAfterStop = false;
  showStatus("START");
}

void control(uint32_t now) {
  long count = readCount() - zeroCount;
  float angle = count * (360.0f / CountsPerRev);
  float error = target - angle;
  if (fabsf(angle) >= TravelLimit) { finish("TRAVEL"); return; }
  if (now - startMs >= 1000) { finish("TIMEOUT"); return; }
  if (fabsf(error) <= Tolerance) {
    drive(0);
    if (!inBand) bandMs = now;
    inBand = true;
    if (now - bandMs >= 150) finish("REACHED");
    return;
  }
  inBand = false;
  int magnitude = constrain(static_cast<int>(kp * fabsf(error)), minPwm, maxPwm);
  int pwm = error > 0 ? magnitude : -magnitude;
  int direction = signOf(pwm);
  if (direction != signOf(applied)) {
    bestCount = count;
    directionMs = progressMs = now;
  } else if (direction != 0) {
    long progress = (count - bestCount) * direction;
    if (progress > 0) { bestCount = count; progressMs = now; }
    if (now - directionMs >= 70 && progress * (360.0f / CountsPerRev) <= -1.0f) {
      finish("WRONGWAY"); return;
    }
    if (magnitude >= 30 && now - progressMs >= 300) { finish("STALL"); return; }
  }
  drive(pwm);
}

void command(char* input) {
  char* context = nullptr;
  char* key = strtok_r(input, " \t", &context);
  if (!key) return;
  char* arg = strtok_r(nullptr, " \t", &context);
  if (strtok_r(nullptr, " \t", &context)) { Serial.println("ERR extra arguments"); return; }
  if (!arg) {
    if (!strcmp(key, "s")) { finish("STOP"); return; }
    if (!strcmp(key, "?")) { help(); return; }
    const bool addFive = !strcmp(key, "+5");
    if (addFive || !strcmp(key, "f") || !strcmp(key, "r") || !strcmp(key, "z")) {
      if (millis() - lastChangeMs < 150 || (reportAfterStop && millis() - stopMs < 150)) {
        Serial.println("WAIT for shaft to settle"); return;
      }
      if (!strcmp(key, "z")) {
        zeroCount = readCount(); target = 0; result = "ZEROED";
        reportAfterStop = false; showStatus("STATUS");
      } else if (addFive) {
        const float current = (readCount() - zeroCount) * (360.0f / CountsPerRev);
        startMove(current + 5.0f);
      } else startMove(*key == 'f' ? 10.0f : 0.0f);
      return;
    }
  } else {
    char* end;
    if (!strcmp(key, "kp")) {
      double n = strtod(arg, &end);
      if (*end || !isfinite(n) || n <= 0 || n > 20 || static_cast<float>(n) <= 0) {
        Serial.println("ERR kp must be >0 and <=20"); return;
      }
      kp = static_cast<float>(n); settings(); return;
    }
    if (!strcmp(key, "min") || !strcmp(key, "max")) {
      long n = strtol(arg, &end, 10);
      if (*end || n < 0 || n > 80) { Serial.println("ERR PWM integer 0..80"); return; }
      if (!strcmp(key, "min") && n <= maxPwm) minPwm = n;
      else if (!strcmp(key, "max") && n >= 1 && n >= minPwm) maxPwm = n;
      else { Serial.println("ERR require min <= max and max >= 1"); return; }
      settings(); return;
    }
  }
  Serial.println("ERR unknown command; send ?");
}

void readSerial() {
  for (int i = 0; i < 32 && Serial.available(); ++i) {
    int c = Serial.read();
    if (active && (c == 'S' || c == 's') && length == 0 && !badLine) {
      finish("STOP"); length = 0; badLine = busyLine = false; return;
    }
    if (c == '\r' || c == '\n') {
      line[length] = '\0';
      if (badLine) Serial.println("ERR invalid input");
      else if ((active || busyLine) && length) Serial.println("BUSY; only S is accepted");
      else if (length) command(line);
      length = 0; badLine = busyLine = false;
    } else {
      if (active) busyLine = true;
      if (c < 0 || (!isprint(c) && c != '\t') || length >= sizeof(line) - 1) badLine = true;
      else line[length++] = static_cast<char>(tolower(c));
    }
  }
}

void setup() {
  pinMode(EnA, OUTPUT); digitalWrite(EnA, LOW);
  pinMode(EnB, OUTPUT); analogWrite(EnB, 0);
  pinMode(In1, OUTPUT); digitalWrite(In1, LOW);
  pinMode(In2, OUTPUT); digitalWrite(In2, LOW);
  pinMode(In3, OUTPUT); digitalWrite(In3, LOW);
  pinMode(In4, OUTPUT); digitalWrite(In4, LOW);
  pinMode(Cout, INPUT_PULLUP); pinMode(Dout, INPUT_PULLUP);
  attachInterrupt(digitalPinToInterrupt(Cout), encoderChanged, CHANGE);
  Serial.begin(115200);
  Serial.println("B POSITION TUNER ready. Select New Line and send ? for help.");
}

void loop() {
  uint32_t now = millis();
  long count = readCount();
  if (count != lastSeenCount) { lastSeenCount = count; lastChangeMs = now; }
  if (active && micros() - controlUs >= 5000) {
    controlUs = micros(); control(now);
  }
  readSerial();
  now = millis();
  if (active && now - printMs >= 100 && Serial.availableForWrite() >= 63) {
    printMs = now; showStatus("RUN");
  }
  if (!active && reportAfterStop && now - stopMs >= 500) {
    reportAfterStop = false; showStatus("AFTER_500MS");
  }
}
