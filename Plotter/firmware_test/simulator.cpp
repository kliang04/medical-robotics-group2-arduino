// Desktop simulation of the real sketch, with a clock and encoder inputs.
#include "Arduino.h"

#include <iomanip>
#include <sstream>

#include PLOTTER_SKETCH

namespace {
unsigned long clockMs = 0;
int pins[20] = {};
int peakPwm[20] = {};
void (*handlers[20])() = {};
}

HostSerial Serial;

unsigned long millis() { return clockMs; }
unsigned long micros() { return clockMs * 1000; }
void noInterrupts() {}
void interrupts() {}
void pinMode(int, int) {}
int digitalRead(int pin) { return pins[pin]; }
void digitalWrite(int pin, int value) { pins[pin] = value; }
void analogWrite(int pin, int value) {
  pins[pin] = value;
  peakPwm[pin] = std::max(peakPwm[pin], value);
}
int digitalPinToInterrupt(int pin) { return pin; }
void attachInterrupt(int pin, void (*handler)(), int) { handlers[pin] = handler; }

int HostSerial::read() {
  const int value = input.front();
  input.pop_front();
  return value;
}

void HostSerial::print(float value, int digits) {
  std::ostringstream formatted;
  formatted << std::fixed << std::setprecision(digits) << value;
  std::cout << formatted.str();
}

namespace {
void send(const std::string& line) {
  for (char ch : line) Serial.input.push_back(ch);
  Serial.input.push_back('\n');
  while (Serial.available()) loop();
}

void setRelativeCount(int axis, long target) {
  const int channelA = configs[axis].encoderA;
  const int channelB = configs[axis].encoderB;
  while (axes[axis].count - axes[axis].zero != target) {
    pins[channelA] = !pins[channelA];
    const bool increasing = axes[axis].count - axes[axis].zero < target;
    pins[channelB] = increasing ? !pins[channelA] : pins[channelA];
    handlers[channelA]();
  }
}

void followSetpoint() {
  if (mode != Mode::Running) return;
  for (int axis = 0; axis < AXIS_COUNT; ++axis) {
    float target = segmentStart[axis];
    if (segment < planCount) {
      const auto& waypoint = plan[segment];
      const float fraction = std::min(1.0f, static_cast<float>(clockMs - segmentStartedMs)
                                            / waypoint.durationMs);
      target += fraction * (waypoint.targets[axis] - target);
    }
    setRelativeCount(axis, lroundf(target * configs[axis].countsPerRevolution / 360.0f));
  }
}
}

int main() {
  setup();
  std::string line;
  while (std::getline(std::cin, line)) {
    if (line.rfind("SIM ", 0) != 0) {
      send(line);
      continue;
    }
    std::istringstream input(line.substr(4));
    std::string action;
    input >> action;
    if (action == "COUNTS") {
      long count;
      for (int axis = 0; axis < AXIS_COUNT; ++axis) {
        if (!(input >> count)) return 2;
        setRelativeCount(axis, count);
      }
    } else if (action == "REPORT") {
      std::cout << "SIM," << clockMs;
      for (const auto& config : configs) {
        std::cout << ',' << pins[config.enable] << ',' << peakPwm[config.enable];
      }
      std::cout << '\n';
    } else {
      unsigned long duration;
      if (!(input >> duration) || duration % 5 != 0 ||
          (action != "WAIT" && action != "FOLLOW" && action != "SILENCE")) return 2;
      const auto end = clockMs + duration;
      while (clockMs < end) {
        clockMs += 5;
        if (action != "SILENCE" && clockMs % 250 == 0) send("PING");
        if (action == "FOLLOW") followSetpoint();
        loop();
      }
    }
  }
}
