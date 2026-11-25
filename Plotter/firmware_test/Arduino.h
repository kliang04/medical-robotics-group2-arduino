#pragma once

#include <algorithm>
#include <deque>
#include <iostream>
#include <string>

using std::min;

constexpr int LOW = 0;
constexpr int HIGH = 1;
constexpr int OUTPUT = 1;
constexpr int INPUT_PULLUP = 2;
constexpr int CHANGE = 3;

template <typename T>
T constrain(T value, T low, T high) {
  return std::max(low, std::min(value, high));
}

unsigned long millis();
unsigned long micros();
void noInterrupts();
void interrupts();
void pinMode(int pin, int mode);
int digitalRead(int pin);
void digitalWrite(int pin, int value);
void analogWrite(int pin, int value);
int digitalPinToInterrupt(int pin);
void attachInterrupt(int pin, void (*handler)(), int mode);

struct HostSerial {
  std::deque<char> input;

  void begin(int) {}
  int available() const { return static_cast<int>(input.size()); }
  int read();
  void print(float value, int digits);

  template <typename T>
  void print(const T& value) { std::cout << value; }

  void println() { std::cout << '\n'; }

  template <typename T>
  void println(const T& value) {
    print(value);
    println();
  }
};

extern HostSerial Serial;
