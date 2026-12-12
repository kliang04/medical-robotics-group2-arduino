#pragma once
#include <algorithm>
#include <cstdint>
#include <deque>
#include <iostream>
#include <string>
#include "S2Link.h"

constexpr int LOW = 0, HIGH = 1, OUTPUT = 1, INPUT_PULLUP = 2, CHANGE = 3;

template <typename T>
T constrain(T value, T low, T high) {
  return std::max(low, std::min(value, high));
}

// Views of the same simulated clock, each wrapping at its own 32-bit limit.
uint32_t millis();
uint32_t micros();
void pinMode(int pin, int mode);
int digitalRead(int pin);
void digitalWrite(int pin, int value);
void analogWrite(int pin, int value);
int digitalPinToInterrupt(int pin);
void attachInterrupt(int pin, void (*handler)(), int mode);
uint32_t boardMask(void*);
void boardRestore(void*, uint32_t);
void boardDrain(void*);
uint8_t boardLevels(void*);
uint8_t boardPending(void*);
void boardBarrier(void*);
S2Link::Port simPort();
