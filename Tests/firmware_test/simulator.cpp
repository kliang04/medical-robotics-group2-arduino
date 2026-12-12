#include "Arduino.h"
#include <sstream>

#include PLOTTER_SKETCH

namespace {
uint64_t nowUs;
int pins[20], peak[20], writes[2];
void (*handlers[20])();
bool masked, dropCompletion, uidFails, rngFails, rngZero;
size_t quota = 256;
uint8_t pending;
std::deque<uint8_t> rx;
uint32_t rxEvents;
size_t acceptedWrites;
bool windowScan;
uint32_t bootWord = 0x01234567;
struct Injection {
  std::string at;
  unsigned output, input;
  std::string edges;
  unsigned occurrence;
} injection;

bool deferDelivery, coastRestore;
PID testPID[2];

void dispatch() {
  if (masked || deferDelivery) return;
  while (pending) {
    const unsigned axis = pending & 1 ? 0 : 1;
    pending &= ~(1u << axis);
    handlers[configs[axis].encoderA]();
  }
}
void edge(unsigned axis, bool increasing) {
  const auto& c = configs[axis];
  // B may move independently before A generates the interrupt.
  pins[c.encoderB] = increasing ? pins[c.encoderA] : !pins[c.encoderA];
  pins[c.encoderA] = !pins[c.encoderA];
  pending |= 1u << axis;
  dispatch();
}
unsigned lastOutput, scan;
bool startupScan, swapSlots;
void inject(const char* location, unsigned output) {
  if (injection.at != location || injection.output != output || !injection.occurrence) return;
  if (--injection.occurrence != 0) return;
  unsigned axis = injection.input;
  int original = pins[configs[axis].encoderB];
  unsigned edgeCount = 0;
  for (char e : injection.edges) {
    if (e == '/') {
      if (edgeCount == 2) pins[configs[axis].encoderB] = original;
      axis = 1-axis;
      original = pins[configs[axis].encoderB];
      edgeCount = 0;
    } else if (e == '~') {
      // Quadrature direction phase alone does not raise the CHANGE interrupt.
      pins[configs[axis].encoderB] ^= 1;
    } else {
      edge(axis,e == '+');
      ++edgeCount;
    }
  }
  if (edgeCount == 2) pins[configs[axis].encoderB] = original;
}
bool beginPort(void*) { return true; }
bool uid(void*, uint8_t* out) {
  for (unsigned i = 0; i < 16; ++i) out[i] = i*17;
  return !uidFails;
}
bool randomInit(void*) { return !rngFails; }
bool randomRead(void*, uint32_t* out) {
  for (unsigned i = 0; i < 4; ++i) out[i] = rngZero ? 0 : bootWord ^ (i%2 && bootWord != 0xAAAAAAAAu ? 0x88888888u : 0);
  return true;
}
struct ReadInterrupts {
  bool enabled(int) { return true; }
  void disable(int vector) { if (vector == 1) inject("RX_READ",0); }
  void publish() {}
  void enable(int) {}
};
S2UartBuffer readBuffer;

int readByte(void*) {
  if (!rx.empty()) readBuffer.receive(rx.front());
  readBuffer.receiveEventError(rxEvents);
  rxEvents = 0;
  ReadInterrupts irq;
  const int result = readBuffer.read(irq,0,1);
  if (result == -2) {
    rx.clear();
    return result;
  }
  if (!rx.empty()) rx.pop_front();
  return result;
}
size_t writeBytes(void*, const uint8_t* bytes, size_t len) {
  if (masked || travel.phase() == Phase::Pulse || travel.phase() == Phase::Starting) std::abort();
  const auto accepted = std::min(quota,len);
  if (!accepted) return 0;
  ++acceptedWrites;
  readBuffer.startTransmit();
  if (!dropCompletion) readBuffer.transmitComplete();
  std::cout.write(reinterpret_cast<const char*>(bytes),accepted);
  return accepted;
}
bool txComplete(void*) { return readBuffer.complete(); }
bool irqEnabled(void*) { return !masked; }

void raw(unsigned axis, int32_t target) {
  for (;;) {
    const auto s = travel.snapshot();
    const int32_t current = int32_t(axis == 0 ? s.rawA : s.rawB);
    if (current == target) return;
    edge(axis,current < target);
  }
}
void follow(unsigned firstAxis = 0) {
  if (travel.phase() != Phase::Running) return;
  const auto& w = plan[segment];
  const float fraction = std::min(1.0f,float(millis()-segmentAt)/w.ms);
  const auto s = travel.snapshot();
  const auto rel = relative(s.position);
  const int32_t old[] = {rel.a,rel.b};
  const int32_t counts[] = {int32_t(s.rawA),int32_t(s.rawB)};
  for (unsigned i = firstAxis; i < 2; ++i) {
    const float target = segmentStart[i]+fraction*(angle(i ? w.b : w.a)-segmentStart[i]);
    if (!pins[configs[i].enable]) continue;
    const int32_t delta = int32_t(lroundf(target*configs[i].countsPerRevolution/360))-old[i];
    const int rawDirection = pins[configs[i].input2] ? 1 : -1;
    if (delta * rawDirection > 0) raw(i,counts[i]+delta);
  }
}
// Drive A only from the simulated H-bridge, independently of its target.
// A powered step can coast two more counts, then spring back one count. A
// premature reversal can therefore see an old-direction edge while EN is on.
void followRackInertia(bool rebound, bool cornerLoad = false) {
  static int previous = 0, tail = 0;
  static uint32_t nextEdge = 0, cutAt = 0;
  static unsigned tailIndex = 0;
  static bool poweredEdge = false, springOnly = false;
  if (travel.phase() != Phase::Running) {
    previous = tail = 0;
    poweredEdge = false;
    return;
  }
  follow(1);
  const uint32_t us = micros();
  const int drive = pins[6] ? (pins[5] ? 1 : -1) : 0;
  if (previous != drive) {
    if (previous && poweredEdge) {
      const auto counts = relative(travel.snapshot().position);
      // A preloaded rack near the top right retracts one count when EN falls.
      // This plant responds to bridge outputs and measured position only.
      springOnly = cornerLoad && counts.a >= 90 && counts.b >= 90;
      tail = previous;
      cutAt = us;
      tailIndex = 0;
    }
    nextEdge = us + 27000;
    poweredEdge = false;
    previous = drive;
  }
  const uint32_t tailTimes[] = {20000, 65000, 100000};
  if (tail && us-cutAt >= (springOnly ? 35000u : tailTimes[tailIndex])) {
    const int32_t before = int32_t(travel.snapshot().rawA);
    edge(0, (springOnly || tailIndex == 2 ? -tail : tail) > 0);
    if (springOnly) {
      std::cout << "SIM,SPRING," << segment << "," << us-cutAt << "," << before << ","
                << int32_t(travel.snapshot().rawA) << "," << drive << "\n";
      tail = 0;
    } else if (++tailIndex == (rebound ? 3u : 2u)) tail = 0;
  }
  if (drive && int32_t(us-nextEdge) >= 0) {
    edge(0,drive > 0);
    poweredEdge = true;
    nextEdge = us + 17000;
  }
}
// Inject once into an actually unpowered axis on the right side of the
// field square. Timestamp from the observed bridge output, not the PID target.
void fieldDrift(bool injectA, bool injectB) {
  static int lastDrive[2]{}, cutDirection[2]{};
  static uint32_t cutAt[2]{};
  static bool injected[2]{};
  for (unsigned i = 0; i < 2; ++i) {
    if (travel.phase() != Phase::Running) {
      injected[i] = false;
      lastDrive[i] = cutDirection[i] = 0;
      continue;
    }
    const int drive = pins[configs[i].enable] ? (pins[configs[i].input2] ? 1 : -1) : 0;
    if (lastDrive[i] && !drive) {
      cutDirection[i] = lastDrive[i];
      cutAt[i] = micros();
    }
    lastDrive[i] = drive;
    if (segment < 30 || drive || injected[i] ||
        !(i ? injectB : injectA) || !cutDirection[i]) continue;
    const uint32_t age = micros() - cutAt[i];
    if (age < (i ? 2000000u : 175000u)) continue;
    const auto before = travel.snapshot();
    edge(i,cutDirection[i] < 0);
    const auto after = travel.snapshot();
    std::cout << "SIM,DRIFT," << i << "," << segment << "," << age << ","
              << (i ? before.rawB : before.rawA) << "," << (i ? after.rawB : after.rawA) << "\n";
    injected[i] = true;
  }
}
void pump(unsigned count = 24) { while (count--) loop(); }

void pidModel(bool pOnly) {
  const float intervals[] = {.004f,.005f,.007f};
  for (unsigned axis=0; axis<2; ++axis) {
    PID controller{};
    auto c = configs[axis];
    if (pOnly) c.ki = c.kd = 0;
    float position = 0, speed = 0;
    const float quantum = 360.0f/c.countsPerRevolution;
    for (unsigned tick=0; tick<450; ++tick) {
      const float dt = intervals[tick%3];
      const float target = tick < 160 ? (axis ? 7 : 16) :
                           tick < 340 ? (axis ? -7 : -12) : 0;
      const float measured = lroundf(position/quantum)*quantum;
      const int pwm = pidDrive(controller,c,target,measured,dt);
      std::cout << "MODEL," << axis << ',' << tick << ',' << target << ',' << measured
                << ',' << pwm << ',' << controller.integral << ',' << controller.velocity << '\n';
      const float effort = copysignf(fmaxf(0,abs(pwm)-(axis ? 18 : 26)),float(pwm));
      speed += (effort*(axis ? 6 : 7)-speed*(axis ? 18 : 20))*dt;
      position += speed*dt;
    }
  }
}
}

uint32_t millis() { return uint32_t(nowUs / 1000); }
uint32_t micros() {
  if (masked && startupScan && scan == 0) inject("TIMESTAMP",lastOutput);
  return uint32_t(nowUs);
}
void pinMode(int, int) {}
int digitalRead(int pin) { return pins[pin]; }
void digitalWrite(int pin, int value) {
  pins[pin] = value;
  if ((pin == 5 || pin == 8) && (pins[pin-1] || value)) {
    lastOutput = pin == 5 ? 0 : 1;
    startupScan = true;
    scan = 0;
    inject("BEFORE",lastOutput);
  }
}
void analogWrite(int pin, int value) {
  const unsigned axis = pin == 6 ? 0 : 1;
  if (value) { ++writes[axis]; inject("WRITE",axis); }
  const bool stopping = pins[pin] && !value;
  pins[pin] = value;
  if (stopping) {
    inject("COAST_OFF",axis);
    coastRestore = axis == injection.output;
  }
  peak[pin] = std::max(peak[pin],value);
}
int digitalPinToInterrupt(int pin) { return pin; }
void attachInterrupt(int pin, void (*handler)(), int) { handlers[pin] = handler; }
uint32_t boardMask(void*) { const bool old = masked; masked = true; return old; }
void boardRestore(void*, uint32_t old) {
  if (!old && scan >= 4) startupScan = false;
  if (!old && masked && coastRestore && injection.at == "COAST_RESTORE") {
    inject("COAST_RESTORE",injection.output);
  }
  if (!old && masked && coastRestore && injection.at == "COAST_DELAY") {
    deferDelivery = true;
    inject("COAST_DELAY",injection.output);
  }
  if (!old) coastRestore = false;
  masked = old;
  dispatch();
}
void boardDrain(void*) {
  if (startupScan) inject("DRAIN",lastOutput);
  boardRestore(nullptr,0);
  if (windowScan) {
    windowScan = false;
    inject("WINDOW",0);
  }
}
uint8_t boardPending(void*) {
  if (!startupScan) {
    const uint8_t captured = pending;
    if (!masked && deferDelivery) {
      deferDelivery = false;
      dispatch();
    }
    if (injection.at == "WINDOW" && injection.occurrence == 1) windowScan = true;
    else if (injection.at == "WINDOW" && injection.occurrence > 1) --injection.occurrence;
    // Capture the pending bit before injecting the masked rebound.
    inject("MASKED_WINDOW",0);
    return captured;
  }
  const unsigned step = ++scan;
  if (step == 4) inject("FINAL",lastOutput);
  const uint8_t first = swapSlots ? 2 : 1;
  uint8_t result = pending & first;
  if (step == 4) inject("FINALMID",lastOutput);
  result |= pending & (3 ^ first);
  if (step == 1) inject("SCAN1",lastOutput);
  if (step == 2) inject("SCAN2",lastOutput);
  return result;
}
uint8_t boardLevels(void*) {
  return pins[2] | pins[10]<<1 | pins[3]<<2 | pins[11]<<3;
}
void boardBarrier(void*) { inject("AFTER",lastOutput); }
S2Link::Port simPort() {
  return {beginPort,uid,randomInit,randomRead,readByte,writeBytes,txComplete,irqEnabled,nullptr};
}

int main(int argc, char** argv) {
  for (int i=1; i<argc; ++i) {
    const std::string arg = argv[i];
    if (arg=="uid") uidFails=true;
    else if (arg=="rng") rngFails=true;
    else if (arg=="zero") rngZero=true;
    else if (arg=="boot2") ++bootWord;
    else if (arg=="boot-a") bootWord = 0xAAAAAAAAu;
    else if (arg=="reverse-slots") swapSlots=true;
  }
  setup();
  std::string line;
  while (std::getline(std::cin,line)) {
    if (line.compare(0,4,"SIM ") != 0) {
      for (unsigned char byte : line) rx.push_back(byte);
      rx.push_back('\n');
      pump(unsigned(line.size()/64)+24);
    } else {
      std::istringstream input(line.substr(4));
      std::string action;
      input >> action;
      if (action=="WAIT" || action=="FOLLOW" || action=="INERTIA" || action=="TICK" || action=="SILENCE") {
        uint32_t duration;
        if (!(input>>duration)) return 2;
        std::string tail;
        if (action=="INERTIA" && input>>tail && tail!="NO_REBOUND" &&
            tail!="DRIFT_A" && tail!="DRIFT_B" && tail!="DRIFT_AB" && tail!="CORNER_LOAD") return 2;
        if (action=="TICK") { nowUs+=duration; pump(); }
        else for (uint32_t i=0;i<duration;++i) {
          nowUs+=1000;
          if (action=="FOLLOW") follow();
          else if (action=="INERTIA") {
            followRackInertia(tail.empty() || tail=="CORNER_LOAD",tail=="CORNER_LOAD");
            if (tail.rfind("DRIFT_",0) == 0) fieldDrift(tail!="DRIFT_B",tail!="DRIFT_A");
          }
          pump(4);
        }
      } else if (action=="COUNTS" || action=="RAW_COUNTS") {
        int32_t a,b;
        if (!(input>>a>>b)) return 2;
        if (action=="COUNTS") {
          const auto s = travel.snapshot();
          const auto p = relative(s.position);
          a += int32_t(s.rawA)-p.a;
          b += int32_t(s.rawB)-p.b;
        }
        raw(0,a);
        raw(1,b);
        pump();
      } else if (action=="RXLOSS") {
        std::string reason;
        if (!(input>>reason)) return 2;
        for (unsigned char byte : std::string("STOP\n")) rx.push_back(byte);
        if (reason=="ring") {
          while (!rx.empty()) {
            readBuffer.receive(rx.front());
            rx.pop_front();
          }
          // STOP and the flood are pending when the producer overruns the ring.
          for (unsigned i = 5; i < 512; ++i) readBuffer.receive('x');
        } else if (reason=="overflow") {
          rxEvents = 0x20;
        } else if (reason=="framing") {
          rxEvents = 0x10;
        } else if (reason=="break") {
          rxEvents = 0x40;
        } else if (reason=="combined") {
          rxEvents = 0x79;
        } else return 2;
        nowUs += 5000;  // A control update is due in the same loop.
        pump(1);
      } else if (action=="CLOCK") {
        if (!(input>>nowUs)) return 2;
      } else if (action=="PID") {
        unsigned axis, pOnly;
        float target, measured, dt, initialIntegral;
        if (!(input>>axis>>target>>measured>>dt>>pOnly>>initialIntegral) || axis>1 || dt<=0)
          return 2;
        auto c = configs[axis];
        if (pOnly) c.ki = c.kd = 0;
        if (initialIntegral < 100) testPID[axis].integral = initialIntegral;
        const int pwm = pidDrive(testPID[axis],c,target,measured,dt);
        std::cout << "PID," << axis << ',' << pwm << ',' << testPID[axis].integral
                  << ',' << testPID[axis].velocity << '\n';
      } else if (action=="PID_RESET") {
        for (auto& p : testPID) p = {};
      } else if (action=="HISTORY") {
        std::cout << "HISTORY";
        for (const auto& f : feedback)
          std::cout << ',' << f.pid.initialized << ',' << f.pid.integral << ',' << f.pid.velocity;
        std::cout << '\n';
      } else if (action=="PID_MODEL") {
        unsigned pOnly;
        if (!(input>>pOnly) || pOnly>1) return 2;
        pidModel(pOnly != 0);
      } else if (action=="SEQ") {
        if (!(input>>sequence)) return 2;
      } else if (action=="SEED") {
        uint32_t a, b, e;
        if (!(input>>a>>b>>e)) return 2;
        travel.seedSimulator(a,b,e);
      } else if (action=="WIDE_STATE") {
        current.rawA = current.rawB = current.e = UINT32_MAX;
        current.position = {INT32_MIN+1,INT32_MIN+1};
        current.valid = true;
        current.phase = Phase::Running;
        current.pwmA = -80;
        current.pwmB = -50;
        generation = job = runQ = UINT32_MAX;
        sequence = UINT32_MAX-1;
        targets[0] = -65490;
        targets[1] = -12000;
        segment = 119;
        configured = referenced = true;
        strcpy(active.id,"FFFFFFFFFFFFFFFF");
        paper = {s2travel::KeatsASpan,s2travel::KeatsBSpan};
        mask = 31;
        telemetry(Priority::Sample,UINT32_MAX);
        link.service(micros(),{true,false,false});
        link.service(micros(),{true,false,false});
        link.service(micros(),{true,false,false});
      } else if (action=="EDGE" || action=="EDGE_AT") {
        if (action=="EDGE_AT") {
          uint32_t duration;
          if (!(input>>duration)) return 2;
          nowUs += duration;
        }
        unsigned axis;
        std::string edges;
        if (!(input>>axis>>edges) || axis>1) return 2;
        for (char e : edges) edge(axis,e=='+');
        pump();
      } else if (action=="MASK") {
        unsigned flag;
        if (!(input>>flag)) return 2;
        boardRestore(nullptr,flag);
      } else if (action=="TX") {
        int drop;
        if (!(input>>quota>>drop)) return 2;
        if (dropCompletion && !drop) readBuffer.transmitComplete();
        dropCompletion = drop;
        pump();
      } else if (action=="COMPLETE") {
        readBuffer.transmitComplete();
        pump();
      } else if (action=="LEASE") {
        std::cout << "LEASE," << runQ << ',' << heartbeat << ',' << leaseAt << '\n';
      } else if (action=="LINK") {
        std::cout << "\nLINK," << unsigned(link.txFault()) << ',' << generation << ','
                  << armedQ << ',' << planCount << ',' << acceptedWrites << '\n';
      } else if (action=="INJECT") {
        if (!(input>>injection.at>>injection.output>>injection.input>>injection.edges>>injection.occurrence)
            || injection.output>1 || injection.input>1) return 2;
      } else if (action=="RXHEX") {
        unsigned byte;
        while (input >> std::hex >> byte) {
          if (byte > 255) return 2;
          rx.push_back(uint8_t(byte));
        }
        if (!input.eof()) return 2;
        pump(unsigned(rx.size()/64)+24);
      } else if (action=="PUMP") {
        unsigned count;
        if (!(input>>count)) return 2;
        pump(count);
      } else if (action=="A_OUTPUTS" || action=="B_OUTPUTS") {
        const bool a = action=="A_OUTPUTS";
        const auto& c = configs[a ? 0 : 1];
        std::cout << action << ',' << pins[c.input1] << ',' << pins[c.input2] << ',' << pins[c.enable] << '\n';
      } else if (action=="REPORT") {
        std::cout << "SIM," << millis() << ',' << pins[6] << ',' << peak[6] << ',' << pins[9] << ',' << peak[9] << '\n';
        std::cout << "PWM," << pins[6] << ',' << pins[9] << ',' << peak[6] << ',' << peak[9] << '\n';
        std::cout << "WRITES," << writes[0] << ',' << writes[1] << '\n';
        std::cout << "PINS," << pins[4] << ',' << pins[5] << ',' << pins[6] << ','
                  << pins[7] << ',' << pins[8] << ',' << pins[9] << '\n';
      } else return 2;
    }
    std::cout.flush();
  }
}
