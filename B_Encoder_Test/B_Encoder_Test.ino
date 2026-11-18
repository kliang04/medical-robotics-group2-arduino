// Arduino UNO R4 WiFi, Group 2 Motor B. Serial Monitor: 115200 baud.
// Send a single g for one pulse. Other characters (including line endings) are ignored.
#include <Arduino.h>

constexpr int Cout = 3, Dout = 11;
constexpr int In3 = 7, In4 = 8, EnB = 9;
constexpr int In1 = 4, In2 = 5, EnA = 6;
constexpr int PulsePwm = 80;
constexpr uint32_t PulseUs = 500000UL;

volatile uint32_t d3Edges = 0;
volatile int32_t signedCount = 0;
uint32_t d11Edges = 0;
int lastD11;

void onD3Change() {
  ++d3Edges;
  signedCount += digitalRead(Cout) != digitalRead(Dout) ? 1 : -1;
}

void pollD11() {
  const int level = digitalRead(Dout);
  if (level != lastD11) ++d11Edges;
  lastD11 = level;
}

void pulseOnce() {
  digitalWrite(In3, LOW);
  digitalWrite(In4, HIGH);
  noInterrupts();
  d3Edges = 0;
  signedCount = 0;
  interrupts();
  lastD11 = digitalRead(Dout);
  d11Edges = 0;
  const uint32_t start = micros();
  analogWrite(EnB, PulsePwm);
  while (micros() - start < PulseUs) pollD11();
  analogWrite(EnB, 0);
  const uint32_t elapsed = micros() - start;
  digitalWrite(In4, LOW);
  pollD11();
  noInterrupts();
  const uint32_t edges = d3Edges;
  const int32_t net = signedCount;
  interrupts();
  const uint32_t edgesD11 = d11Edges;
  // Drop any duplicate commands or line endings already waiting in the buffer.
  while (Serial.available()) Serial.read();
  Serial.print("DONE  duration_us="); Serial.print(elapsed);
  Serial.print("  D3_edges="); Serial.print(edges);
  Serial.print("  D11_edges="); Serial.print(edgesD11);
  Serial.print("  net="); Serial.println(net);
}

void setup() {
  pinMode(EnA, OUTPUT); digitalWrite(EnA, LOW);
  pinMode(EnB, OUTPUT); analogWrite(EnB, 0);
  pinMode(In1, OUTPUT); digitalWrite(In1, LOW);
  pinMode(In2, OUTPUT); digitalWrite(In2, LOW);
  pinMode(In3, OUTPUT); digitalWrite(In3, LOW);
  pinMode(In4, OUTPUT); digitalWrite(In4, LOW);
  pinMode(Cout, INPUT_PULLUP);
  pinMode(Dout, INPUT_PULLUP);
  lastD11 = digitalRead(Dout);
  attachInterrupt(digitalPinToInterrupt(Cout), onD3Change, CHANGE);
  Serial.begin(115200);
}

void loop() {
  if (Serial.available() && Serial.read() == 'g') pulseOnce();
}