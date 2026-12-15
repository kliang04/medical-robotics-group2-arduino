#pragma once
#include <cstdint>
#include <iostream>
#include <string>
using byte = uint8_t;
using __FlashStringHelper = char;
#define F(s) s
#define constrain(x,a,b) ((x)<(a)?(a):((x)>(b)?(b):(x)))
enum {OUTPUT, INPUT_PULLUP, CHANGE};
inline void pinMode(int,int){}
inline int digitalRead(int){return 0;}
inline void digitalWrite(int,int){}
inline void analogWrite(int,int){}
inline int digitalPinToInterrupt(int i){return i;}
inline void attachInterrupt(int,void(*)(),int){}
inline void interrupts(){}
inline void noInterrupts(){}
uint32_t ticks;
uint32_t millis(){return ticks;}
struct Port {
  std::string input;
  void begin(int){}
  bool available(){return !input.empty();}
  char read(){char c=input.front();input.erase(0,1);return c;}
  void write(char c){std::cout<<c;}
  void print(byte v){std::cout<<int(v);}
  template<class T> void print(T v){std::cout<<v;}
  void println(){write('\n');}
  template<class T> void println(T v){print(v);println();}
} Serial;
