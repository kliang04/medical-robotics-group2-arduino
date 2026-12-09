#include <Arduino.h>
#include "S2Link.h"
#include "S2Travel.h"
#include <math.h>
#if defined(ARDUINO_UNOWIFIR4)
#include <pwm.h>
#endif

namespace {
using namespace s2travel;
using Priority = S2Link::Priority;
#if defined(ARDUINO_UNOWIFIR4)
S2UnoPort port;
S2Link link(port.interface());
#else
S2Link link(simPort());
#endif

struct AxisConfig {
  int encoderA, encoderB, input1, input2, enable;
  int countsPerRevolution, minPwm, maxPwm;
  float kp, ki, kd, integralLimit, tolerance;
};
constexpr AxisConfig configs[] = {
  {2,10,4,5,6,180,70,80,6.5f,.20f,.010f,16,1},
  {3,11,7,8,9,1494,40,50,7,.25f,.020f,10,.6f},
};
#if defined(ARDUINO_UNOWIFIR4)
PwmOut pwmA(configs[0].enable), pwmB(configs[1].enable);
PwmOut* const pwmChannels[] = {&pwmA,&pwmB};
uint32_t pwmMux[2], pwmPeriods[2];
bool pwmFailure;

volatile uint32_t& enablePfs(unsigned axis) {
  const auto pin = g_pin_cfg[configs[axis].enable].pin;
  return R_PFS->PORT[pin >> 8].PIN[pin & BSP_IO_PRV_8BIT_MASK].PmnPFS;
}
void writeEnableMux(unsigned axis, uint32_t cfg) {
  R_BSP_PinAccessEnable();
  enablePfs(axis) = cfg;
  R_BSP_PinAccessDisable();
}
// Disconnect the timer and drive EN low immediately. The timer's buffered
// duty update otherwise takes effect on a subsequent PWM cycle.
void writeEN(void*, Axis axis, uint8_t pwm) {
  const unsigned i = unsigned(axis);
  if (pwm && !pwmFailure) {
    if (pwmChannels[i]->pulseWidth_raw(int(pwmPeriods[i]*pwm/255u))) {
      if (!(enablePfs(i) & IOPORT_CFG_PERIPHERAL_PIN)) writeEnableMux(i,pwmMux[i]);
      return;
    }
    pwmFailure = true;
    writeEnableMux(1-i,IOPORT_CFG_PORT_DIRECTION_OUTPUT);
  }
  writeEnableMux(i,IOPORT_CFG_PORT_DIRECTION_OUTPUT);
}
#else
void writeEN(void*, Axis axis, uint8_t pwm) { analogWrite(configs[unsigned(axis)].enable,pwm); }
#endif
void disableEN(void*, Axis axis) {
#if defined(ARDUINO_UNOWIFIR4)
  writeEnableMux(unsigned(axis),IOPORT_CFG_PORT_DIRECTION_OUTPUT);
#else
  writeEN(nullptr,axis,0);
#endif
}
void writeDirection(void*, Axis axis, int32_t direction) {
  const auto& c = configs[unsigned(axis)];
  const int sign = axis == Axis::A ? direction : -direction;
  digitalWrite(c.input1,sign > 0 ? HIGH : LOW);
  digitalWrite(c.input2,sign < 0 ? HIGH : LOW);
}
uint32_t timeUs(void*) { return micros(); }
Guard travel({nullptr,boardMask,boardRestore,boardDrain,boardLevels,boardPending,
              boardBarrier,writeEN,writeDirection,timeUs,nullptr,disableEN});

constexpr unsigned MaxPlan = 120;
struct Waypoint { int32_t a, b; uint16_t ms; bool checkpoint; };
struct Profile {
  char id[17];
  uint32_t raw[2];
  Tool tool;
  bool hard;
  int32_t sign[2], scale[2], offset[2], bounds[4], zero[2], guard[4];
};
struct PID {
  float last, velocity, integral;
  bool initialized;
};
struct Feedback {
  PID pid;
  float best, oldIntegral;
  uint32_t progressAt, trackingAt;
  int sign;
};
Profile active, candidate;
P guardConfig;
Snapshot current;
Evidence evidence;
Waypoint plan[MaxPlan];
Feedback feedback[2];
Point paper, queuedStart, start;
Window work, drawing, envelope;
uint32_t markRaw[5][2];
uint8_t mask;
bool configured, referenced, stoppedSession, replyTxFailed, resetRequired;
uint8_t verifyAxes, stalledAxes;
uint32_t faultAt, probeGeneration, stoppedAt;
int32_t jogProof, armedProof;
uint32_t generation, lastQ, heartbeat, leaseAt, printAt, sequence;
// Keep only telemetry whose TX has completed during the current RUN. A
// pending sample is never replaced by a later periodic sample while running.
struct RunSample { uint32_t n, at; };
constexpr unsigned SamplePeriodMs = 50, RunSampleMaxAgeMs = 300;
constexpr unsigned RunSampleSlots = 1 + RunSampleMaxAgeMs/SamplePeriodMs;
RunSample runSamples[RunSampleSlots], pendingSample;
unsigned sampleCount, sampleHead;
uint32_t acknowledgedN;
bool samplePending;
uint32_t armedQ, armedAt, armedE, jogQ, runQ, job, queueE;
uint32_t planMs, segmentAt, settleAt, controlAt;
unsigned planCount, expected, segment;
bool settling;
int8_t lastRackDrive, rackRecovery;  // Shaft direction: -1, 0, +1.
int32_t targets[2];
float segmentStart[2];
Budget jog;
Fault reported;

char line[S2Link::MaxData+1], frame[S2Link::MaxData+1];
char lastRequest[S2Link::MaxData+1], lastReply[S2Link::MaxData+1];
const char* fields[26];
size_t length;
const char* const marks[] = {"AMIN","AMAX","BMIN","BMAX","ZERO"};
const char* const faults[] = {"-","WINDOW","ENCODER","PRESTART_MOTION","REVERSE",
  "OTHER_AXIS","COAST","NO_FEEDBACK","UNSTABLE","LINK_TIMEOUT","TRACKING",
  "TRAVEL_LIMIT","TX_TIMEOUT","RX_ERROR","CONTROL_TIME","INTERNAL"};

const char* boot() { return link.identity().status == S2Link::InitStatus::Ready ? link.identity().boot : "-"; }
bool same(const char* a, const char* b) { return strcmp(a,b) == 0; }
const char* mode(Phase phase) {
  switch (phase) {
    case Phase::Fault: return "FAULT";
    case Phase::Starting:
    case Phase::Pulse: return "JOG";
    case Phase::Settling: return "SETTLING";
    case Phase::Running: return "RUN";
    default: return configured ? "READY" : "IDLE";
  }
}

void put(char c) { if (length < S2Link::MaxData) frame[length++] = c; else length = S2Link::MaxData+1; }
void word(const char* s) { while (*s) put(*s++); }
void begin(const char* s) { length = 0; word(s); }
void field(const char* s) { put(','); word(s); }
void decimal(uint64_t n) {
  static char digits[20];
  unsigned size = 0;
  do {
    const uint64_t quotient = n / 10;
    digits[size++] = char('0' + n - quotient*10);
    n = quotient;
  } while (n);
  while (size) put(digits[--size]);
}
void number(uint32_t n) { put(','); decimal(n); }
void signedField(int64_t n) {
  put(',');
  if (n < 0) put('-');
  decimal(n < 0 ? uint64_t(0)-uint64_t(n) : uint64_t(n));
}
bool send(Priority priority, bool cache = false) {
  if (length <= S2Link::MaxData) {
    frame[length] = 0;
    if (cache) strcpy(lastReply,frame);
    if (link.tryTx(frame,priority)) return true;
  }
  if (priority != Priority::Telemetry) replyTxFailed = true;
  return false;
}
void context(const char* name) { begin(name); field(boot()); number(generation); }
void requestReply(const char* op, uint32_t q) {
  begin("OK"); field(op); field(boot()); number(generation); number(q);
}
void error(const char* op, uint32_t q, const char* reason, bool cache = false) {
  context("ERR"); number(q); field(op); field(reason); send(Priority::Reply,cache);
}
void clearPlan() {
  planMs = planCount = expected = runQ = job = 0;
  samplePending = false;
  sampleCount = sampleHead = heartbeat = 0;
}
void clearPID() {
  for (auto& f : feedback) f = {};
  targets[0] = targets[1] = 0;
  settling = false;
  lastRackDrive = rackRecovery = 0;
}
void revoke(Fault reason = Fault::None) {
  travel.revoke(reason);
  clearPlan();
  clearPID();
  armedQ = jogQ = 0;
  configured = stoppedSession = false;
  mask = 0;
  lastReply[0] = 0;
  link.discardTelemetry();
}
void reportFault() {
  const Fault fault = travel.fault();
  if (fault == Fault::None || fault == reported) return;
  const uint32_t op = jogQ ? jogQ : runQ;
  if (fault == Fault::NoFeedback) {
    if (jogQ) stalledAxes |= 1u << unsigned(jog.axis);
    if (verifyAxes & stalledAxes) resetRequired = true;
    verifyAxes |= stalledAxes;
    stalledAxes = 0;
    faultAt = millis();
    referenced = false;
    paper = {};
  }
  revoke(fault);
  reported = fault;
  context("FAULT"); number(op); field(faults[unsigned(fault)]);
  send(Priority::Fault);
}

bool uintField(const char* s, uint32_t& n) {
  if (!*s || (*s == '0' && s[1])) return false;
  n = 0;
  while (*s) {
    const unsigned digit = unsigned(*s++ - '0');
    if (digit > 9 || n > (UINT32_MAX-digit)/10) return false;
    n = 10*n + digit;
  }
  return true;
}
bool intField(const char* s, int32_t& n) {
  const bool neg = *s == '-';
  uint32_t u;
  if (!uintField(s+neg,u) || u > uint32_t(INT32_MAX)+neg || (neg && !u)) return false;
  n = neg ? int32_t(-int64_t(u)) : int32_t(u);
  return true;
}
bool hexField(const char* s, unsigned width) {
  for (unsigned i=0; i<width; ++i)
    if (!((*s >= '0' && *s <= '9') || (*s >= 'A' && *s <= 'F'))) return false;
    else ++s;
  return !*s;
}
bool parseInts(unsigned first, int32_t* out, unsigned count) {
  for (unsigned i=0; i<count; ++i)
    if (!intField(fields[first+i],out[i])) return false;
  return true;
}
int64_t roundRatio(int64_t n, uint32_t d) {
  return (n + (n < 0 ? -int64_t(d/2) : int64_t(d/2))) / d;
}
Point relative(Point p) { return {paper.a-p.a,p.b-paper.b}; }
float countDegrees(unsigned axis, int32_t counts) { return (360.0f*counts)/configs[axis].countsPerRevolution; }
float angle(int32_t mdeg) { return mdeg / 1000.0f; }

// Keep the interrupt-protected snapshot temporary off the command, JOG and
// telemetry callers' stacks when they proceed to their deeper guard paths.
[[gnu::noinline]] void refreshPosition() { current = travel.snapshot(); }

[[gnu::noinline]] void telemetry(Priority priority, uint32_t now) {
  if (runQ && priority == Priority::Telemetry && samplePending) return;
  if (priority != Priority::Sample) refreshPosition();
  context("STATE");
  number(++sequence); number(now); field(mode(current.phase)); number(current.e);
  number(current.rawA); number(current.rawB);
  if (runQ) { signedField(targets[0]); signedField(targets[1]); }
  else { field("-"); field("-"); }
  if (current.valid) {
    const int64_t za = referenced ? paper.a : 0, zb = referenced ? paper.b : 0;
    signedField((za-current.position.a)*2000);
    signedField(roundRatio((current.position.b-zb)*360000,1494));
  } else { field("-"); field("-"); }
  signedField(current.pwmA); signedField(current.pwmB);
  number(runQ ? job : 0); number(runQ ? runQ : jogQ);
  if (runQ) number(segment); else field("-");
  field(configured ? active.id : "-"); number(mask); field(faults[unsigned(current.fault)]);
  if (send(priority) && priority == Priority::Telemetry && current.phase == Phase::Running && runQ) {
    pendingSample = {sequence,now};
    samplePending = true;
  }
}

void completedRunSample() {
  if (!samplePending || !link.isIdle()) return;
  runSamples[sampleHead] = pendingSample;
  sampleHead = (sampleHead+1) % RunSampleSlots;
  if (sampleCount < RunSampleSlots) ++sampleCount;
  samplePending = false;
}

void renewRun(uint32_t h, uint32_t n, uint32_t now) {
  if (!runQ || travel.phase() != Phase::Running || h <= heartbeat ||
      (heartbeat && (n == acknowledgedN || n-acknowledgedN >= 0x80000000u))) return;
  for (unsigned i=0; i<sampleCount; ++i) {
    if (runSamples[i].n != n || now-runSamples[i].at > RunSampleMaxAgeMs) continue;
    heartbeat = h;
    acknowledgedN = n;
    leaseAt = runSamples[i].at;
    if (h == UINT32_MAX) travel.revoke(Fault::Internal);
    return;
  }
}

[[gnu::noinline]] bool parseProfile() {
  auto& p = candidate;
  if (!hexField(fields[6],16) || !uintField(fields[7],p.raw[0]) ||
      !uintField(fields[8],p.raw[1])) return false;
  strcpy(p.id,fields[6]);
  if (same(fields[9],"PEN")) p.tool = Tool::Pen;
  else if (same(fields[9],"BARE")) p.tool = Tool::Bare;
  else return false;
  p.hard = !same(fields[14],"-");
  if (p.hard ? !parseInts(14,p.offset,2) : !same(fields[15],"-")) return false;
  if (!p.hard) p.offset[0] = p.offset[1] = 0;
  return parseInts(10,p.sign,2) && parseInts(12,p.scale,2) &&
         parseInts(16,p.bounds,4) && parseInts(20,p.zero,2) && parseInts(22,p.guard,4);
}

[[gnu::noinline]] bool profileAxis(unsigned i, int32_t anchor) {
  const unsigned j = i*2;
  const auto& p = candidate;
  const int64_t lo = p.bounds[j], hi = p.bounds[j+1], z = p.zero[i];
  const int64_t innerLo = lo+p.guard[j], innerHi = hi-p.guard[j+1];
  const int inset = i == 0 && p.tool == Tool::Pen;
  const int32_t span = i ? KeatsBSpan : KeatsASpan;
  // With no absolute hard datum, fit the measured width in the axis travel budget.
  const int64_t hardLo = (p.hard ? (i ? -58 : -186) : 0)+inset;
  const int64_t hardHi = (p.hard ? (i ? 58 : 117) : span)-inset;
  const int64_t offsetLo = hardLo-lo, offsetHi = hardHi-hi;
  if (offsetLo > offsetHi || (p.hard && (p.offset[i] < offsetLo || p.offset[i] > offsetHi)) ||
      innerLo > 0 || innerHi < 0 || z < innerLo || z > innerHi ||
      p.guard[j] < travel.reserve(Axis(i),-1) || p.guard[j+1] < travel.reserve(Axis(i),1) ||
      (p.sign[i] != -1 && p.sign[i] != 1) || p.scale[i] < 1 || p.scale[i] > 10000000 ||
      lo < -span || hi > span || innerLo >= innerHi) return false;
  const Range bounds{int32_t(lo+anchor),int32_t(hi+anchor)};
  const Range inner{int32_t(innerLo+anchor),int32_t(innerHi+anchor)};
  if (i == 0) {
    guardConfig.aLo = bounds.lo; guardConfig.aHi = bounds.hi;
    guardConfig.gAneg = p.guard[j]; guardConfig.gApos = p.guard[j+1];
    guardConfig.zA = int32_t(z+anchor); envelope.a = inner;
  } else {
    guardConfig.bLo = bounds.lo; guardConfig.bHi = bounds.hi;
    guardConfig.gBneg = p.guard[j]; guardConfig.gBpos = p.guard[j+1];
    guardConfig.zB = int32_t(z+anchor); envelope.b = inner;
  }
  return true;
}
bool diff(uint32_t raw, uint32_t anchor, unsigned axis, int32_t expectedDiff) {
  int64_t d;
  return rawDelta(raw,anchor,d) && (axis ? d : -d) == expectedDiff;
}
bool sameAssembly(const Profile& p, const Profile& base) {
  return p.tool == base.tool && p.hard == base.hard &&
         !memcmp(p.sign,base.sign,sizeof p.sign) && !memcmp(p.scale,base.scale,sizeof p.scale) &&
         !memcmp(p.offset,base.offset,sizeof p.offset);
}
bool sameGeometry(const Profile& p, const Profile& base) {
  return sameAssembly(p,base) &&
         !memcmp(p.bounds,base.bounds,sizeof p.bounds) && !memcmp(p.guard,base.guard,sizeof p.guard);
}
[[gnu::noinline]] bool cfgMatches() {
  const auto& p = candidate;
  // Paper B zero is neutral within two counts of its permanent witness, including on REUSE.
  if (p.zero[1] < -2 || p.zero[1] > 2) return false;
  if (same(fields[5],"REUSE"))
    return p.raw[0] == current.rawA && p.raw[1] == current.rawB;
  if (same(fields[5],"NEW")) {
    if (mask != 31 || p.raw[0] != markRaw[4][0] || p.raw[1] != markRaw[4][1] ||
        p.zero[0] || p.zero[1]) return false;
    for (unsigned i=0; i<4; ++i)
      if (!diff(markRaw[i][i/2],p.raw[i/2],i/2,p.bounds[i])) return false;
    return true;
  }
  if (!referenced || same(p.id,active.id) || memcmp(p.raw,active.raw,sizeof p.raw) ||
      !sameAssembly(p,active)) return false;
  if (same(fields[5],"EDIT")) {
    for (unsigned i=0; i<4; ++i) {
      if (mask & (1u << i)) {
        if (!diff(markRaw[i][i/2],p.raw[i/2],i/2,p.bounds[i])) return false;
      } else if (p.bounds[i] != active.bounds[i]) return false;
    }
    if (!(mask & 16)) return !memcmp(p.zero,active.zero,sizeof p.zero);
  } else if (mask != 16 || !sameGeometry(p,active)) return false;
  return diff(markRaw[4][0],p.raw[0],0,p.zero[0]) &&
         diff(markRaw[4][1],p.raw[1],1,p.zero[1]);
}
[[gnu::noinline]] void cfgReply(uint32_t q) {
  const auto& p = active;
  requestReply("CFG",q); field(p.id); number(p.raw[0]); number(p.raw[1]);
  field(p.tool == Tool::Pen ? "PEN" : "BARE");
  for (int32_t n : p.sign) signedField(n);
  for (int32_t n : p.scale) signedField(n);
  for (int32_t n : p.offset) { if (p.hard) signedField(n); else field("-"); }
  for (int32_t n : p.bounds) signedField(n);
  for (int32_t n : p.zero) signedField(n);
  for (int32_t n : p.guard) signedField(n);
  send(Priority::Reply,true);
}
[[gnu::noinline]] bool fitProfileAtAnchor() {
  int64_t a, b;
  if (!rawDelta(candidate.raw[0],current.rawA,a) || !rawDelta(candidate.raw[1],current.rawB,b))
    return false;
  a = current.position.a-a;
  b += current.position.b;
  return a >= -KeatsASpan && a <= KeatsASpan && b >= -KeatsBSpan && b <= KeatsBSpan &&
         profileAxis(0,int32_t(a)) && profileAxis(1,int32_t(b));
}
[[gnu::noinline]] const char* configure(uint32_t q) {
  if (verifyAxes) return (verifyAxes & 1) ? "VERIFY_A" : "VERIFY_B";
  if (!cfgMatches()) return "CONFIG";
  if (referenced && same(candidate.id,active.id) &&
      (!same(fields[5],"REUSE") || !sameGeometry(candidate,active) ||
       memcmp(candidate.zero,active.zero,sizeof active.zero))) return "CONFIG";
  if (!fitProfileAtAnchor()) return "CONFIG";
  // REUSE explicitly binds the saved geometry to the current witness. Fresh
  // MARKs still constrain NEW/EDIT/PAPER; a normal STOP retains the old bounds.
  const bool rebind = same(fields[5],"REUSE") && !configured && !mask &&
      current.phase == Phase::Local && !travel.windowContains(guardConfig);
  if (rebind) {
    // A witnessed rebind translates an established assembly. Changing its
    // physical extent requires a new survey; measured guard increases are OK.
    if (referenced && (!sameAssembly(candidate,active) ||
        memcmp(candidate.bounds,active.bounds,sizeof active.bounds) ||
        memcmp(candidate.zero,active.zero,sizeof active.zero))) return "LIMIT";
    if (millis()-current.changedMs < 300 || millis()-stoppedAt < 300) return "STALE";
  }
  if (!travel.keatsInstall(guardConfig,current,rebind))
    return travel.fresh(current.e) ? "LIMIT" : "STALE";
  travel.saveReserves(guardConfig);
  active = candidate;
  paper = {guardConfig.zA,guardConfig.zB};
  work = envelope;
  drawing = work;
  // Keep the near-home IK branch within 55 physical degrees of both the
  // neutral witness and paper zero, rounded inward to a full encoder count.
  const int32_t cap = int32_t(55000000LL * 1494 / (360LL * active.scale[1]));
  const int32_t witness = paper.b - active.zero[1];
  drawing.b.lo = (witness > paper.b ? witness : paper.b) - cap;
  drawing.b.hi = (witness < paper.b ? witness : paper.b) + cap;
  if (drawing.b.lo < work.b.lo) drawing.b.lo = work.b.lo;
  if (drawing.b.hi > work.b.hi) drawing.b.hi = work.b.hi;
  configured = referenced = true;
  mask = 0;
  clearPID();
  if (travel.fault() != Fault::None) return "FAULT";
  cfgReply(q);
  return nullptr;
}

enum class Command { Unknown, Jog, Mark, Cfg, Unfault, Calbegin, Clear, Add, Run };
const char* const operations[] = {"?","JOG","MARK","CFG","UNFAULT","CALBEGIN","CLEAR","ADD","RUN"};
const unsigned widths[] = {0,10,6,26,5,5,7,10,8};
struct Arguments { uint32_t e,job,index,ms,count; int32_t values[2]; unsigned key; };
Arguments args;
Command pendingCommand;
[[gnu::noinline]] bool parseCommand(Command cmd, unsigned width) {
  switch (cmd) {
    case Command::Jog:
      args.key = same(fields[5],"A") ? 0 : same(fields[5],"B") ? 1 : 2;
      jogProof = 0;
      if (width == 11 && (!intField(fields[10],jogProof) || (jogProof != -2 && jogProof != -1 &&
          (jogProof < 1 || jogProof > (args.key == 1 ? KeatsBSpan : KeatsASpan))))) return false;
      return uintField(fields[4],args.e) && intField(fields[6],args.values[0]) &&
             uintField(fields[7],args.index) && uintField(fields[8],args.ms) &&
             uintField(fields[9],args.count);
    case Command::Mark:
      for (args.key=0; args.key<5 && !same(fields[5],marks[args.key]); ++args.key) {}
      return uintField(fields[4],args.e) && args.key < 5;
    case Command::Cfg:
      return uintField(fields[4],args.e) && (same(fields[5],"NEW") ||
             same(fields[5],"REUSE") || same(fields[5],"PAPER") || same(fields[5],"EDIT")) && parseProfile();
    case Command::Unfault:
    case Command::Calbegin:
      return uintField(fields[4],args.e);
    case Command::Clear:
      return uintField(fields[4],args.e) && hexField(fields[5],16) && uintField(fields[6],args.count);
    case Command::Add:
      return uintField(fields[4],args.job) && uintField(fields[5],args.index) &&
             parseInts(6,args.values,2) && uintField(fields[8],args.ms) && uintField(fields[9],args.count);
    case Command::Run:
      return uintField(fields[4],args.job) && uintField(fields[5],args.count) &&
             uintField(fields[6],args.e) && hexField(fields[7],16);
    default: return false;
  }
}
[[gnu::noinline]] bool targetFits(int32_t a, int32_t b) {
  return targetEnvelope(paper,a,b,1000,envelope) && drawing.contains(envelope);
}
[[gnu::noinline]] bool planFits() {
  if (!planCount || !plan[planCount-1].checkpoint || !drawing.contains(current.position)) return false;
  for (unsigned i=0; i<planCount; ++i)
    if (!targetFits(plan[i].a,plan[i].b)) return false;
  return true;
}
[[gnu::noinline]] const char* upload(Command cmd, uint32_t q, uint32_t now) {
  if (!configured) return "CONFIG";
  if (cmd == Command::Clear) {
    if (!same(active.id,fields[5])) return "CONFIG";
    if (!args.count || args.count > MaxPlan) return "ARG";
    if (!drawing.contains(current.position)) return "LIMIT";
    clearPlan();
    job = q; queueE = args.e; queuedStart = current.position; expected = args.count;
    requestReply("CLEAR",q); number(job); number(expected);
  } else if (!expected || args.job != job || queueE != current.e) return "QUEUE";
  else if (cmd == Command::Add) {
    if (args.index != planCount || planCount >= expected) return "QUEUE";
    if (args.ms < 5 || args.ms > 10000 || args.count > 1 || planMs+args.ms > 120000 ||
        (planCount+1 == expected && !args.count)) return "ARG";
    if (!targetFits(args.values[0],args.values[1])) return "LIMIT";
    plan[planCount++] = {args.values[0],args.values[1],uint16_t(args.ms),args.count != 0};
    planMs += args.ms;
    requestReply("ADD",q); number(job); number(args.index);
  } else {
    if (args.count != expected || planCount != expected) return "QUEUE";
    if (!same(active.id,fields[7])) return "CONFIG";
    if (!planFits()) return "LIMIT";
    if (!travel.beginRun(args.e,queuedStart,now,&drawing)) return "STALE";
    start = relative(current.position);
    clearPID();
    segmentStart[0] = countDegrees(0,start.a); segmentStart[1] = countDegrees(1,start.b);
    targets[0] = start.a*2000; targets[1] = int32_t(roundRatio(int64_t(start.b)*360000,1494));
    segmentAt = now; controlAt = micros(); segment = 0; runQ = q;
    leaseAt = now;
    requestReply("RUN",q); number(job);
  }
  send(Priority::Reply,true);
  return nullptr;
}

[[gnu::noinline]] const char* acceptJog(uint32_t q) {
  if (args.key > 1 || (args.values[0] != 1 && args.values[0] != -1) ||
      !args.index || args.index > (args.key ? 50u : 80u) || !args.ms ||
      !args.count || args.count > 20u)
    return "ARG";
  jog = {Axis(args.key),args.values[0],uint8_t(args.index),args.ms,int32_t(args.count),
         travel.reserve(Axis(args.key),args.values[0])};
  if (!jogPreset(jog)) return "LIMIT";
  if (referenced && !work.contains(current.position)) {
    const Range limits = args.key ? work.b : work.a;
    const int32_t point = args.key ? current.position.b : current.position.a;
    if (work.a.lo >= work.a.hi || work.b.lo >= work.b.hi || !inwardPulse(jog) ||
        (jog.direction > 0 ? point >= limits.lo || int64_t(point)+jog.step > limits.hi
                           : point <= limits.hi || int64_t(point)-jog.step < limits.lo))
      return "LIMIT";
  }
  if (!travel.budgetFits(jog,current.position,jog.pwm,jogProof,q)) return "LIMIT";
  armedProof = jogProof;
  armedQ = jogQ = q; armedAt = micros(); armedE = args.e;
  probeGeneration = generation;
  link.discardTelemetry();
  return nullptr;
}
[[gnu::noinline]] const char* unfault(uint32_t q, uint32_t now) {
  if (travel.fault() != Fault::NoFeedback || !stoppedSession) return "FAULT";
  if (resetRequired) return "RESET_REQUIRED";
  if (now-faultAt < 300 || !travel.clearNoFeedback(args.e,now)) return "STALE";
  reported = Fault::None;
  clearPlan();
  clearPID();
  referenced = configured = false;
  mask = 0;
  requestReply("UNFAULT",q);
  send(Priority::Reply,true);
  return nullptr;
}
[[gnu::noinline]] const char* execute(Command cmd, uint32_t q, uint32_t now) {
  if (cmd == Command::Unfault) return unfault(q,now);
  if (travel.fault() != Fault::None) return "FAULT";
  if (!stoppedSession) return "SESSION";
  refreshPosition();
  if (!current.valid) return "LIMIT";
  if (cmd != Command::Add && (args.e != current.e || !travel.fresh(args.e))) return "STALE";
  if (cmd >= Command::Clear) return upload(cmd,q,now);
  clearPlan();
  if (cmd == Command::Calbegin) {
    if (now-stoppedAt < 300 || !travel.reopenTeaching(args.e,now)) return "STALE";
    configured = referenced = false;
    mask = 0;
    clearPID();
    requestReply("CALBEGIN",q); number(args.e); number(current.rawA); number(current.rawB); number(sequence);
    send(Priority::Reply,true);
    return nullptr;
  }
  if (cmd == Command::Cfg) return configure(q);
  if (cmd == Command::Mark) {
    if (!travel.keatsMark(args.key,args.e,current))
      return travel.fresh(args.e) ? "LIMIT" : "STALE";
    configured = false;
    mask |= 1u << args.key;
    markRaw[args.key][0] = current.rawA; markRaw[args.key][1] = current.rawB;
    requestReply("MARK",q); field(marks[args.key]); number(current.e);
    number(current.rawA); number(current.rawB); number(mask);
    send(Priority::Reply,true);
    return nullptr;
  }
  return acceptJog(q);
}

char request[S2Link::MaxData+1];
[[gnu::noinline]] void business(Command cmd, unsigned width) {
  const char* op = operations[unsigned(cmd)];
  uint32_t gen = 0, q = 0;
  const bool qValid = width > 3 && uintField(fields[3],q) && q;
  const bool uploadOp = cmd >= Command::Clear;
  if ((width != widths[unsigned(cmd)] && !(cmd == Command::Jog && width == 11)) || !qValid || !hexField(fields[1],32) ||
      !uintField(fields[2],gen)) {
    if (uploadOp && width > 2 && same(fields[1],boot()) && gen == generation && !runQ) clearPlan();
    error(op,qValid ? q : 0,"ARG"); return;
  }
  if (!same(fields[1],boot()) || gen != generation) { error(op,q,"SESSION"); return; }
  if (q == lastQ && same(request,lastRequest)) {
    if (lastReply[0] && !link.tryTx(lastReply)) replyTxFailed = true;
    return;
  }
  if (q == lastQ || lastQ == UINT32_MAX || q != lastQ+1) {
    if (uploadOp && !runQ) clearPlan();
    error(op,q,"SEQ"); return;
  }
  if (!parseCommand(cmd,width)) {
    if (uploadOp && !runQ) clearPlan();
    error(op,q,"ARG"); return;
  }
  lastQ = q;
  strcpy(lastRequest,request);
  lastReply[0] = 0;
  if (lastQ == UINT32_MAX) { travel.revoke(Fault::Internal); return; }
  if (jogQ || runQ) { error(op,q,"BUSY",true); return; }
  pendingCommand = cmd;
}
[[gnu::noinline]] void handle(uint32_t now) {
  if (same(line,"STOP")) {
    revoke();
    lastQ = heartbeat = 0;
    lastRequest[0] = 0;
    if (generation != UINT32_MAX) ++generation;
    if (generation == UINT32_MAX) travel.revoke(Fault::Internal);
    stoppedAt = now;
    stoppedSession = link.motionAllowed() && generation != UINT32_MAX;
    begin("OK,STOP"); field(boot()); number(generation); field(mode(travel.phase()));
    // Reopen of the host handle must not forget a bound or learned direction.
    if (travel.known(0) || travel.known(1) || travel.known(2) || travel.known(3) ||
        travel.reserve(Axis::A,-1)>3 || travel.reserve(Axis::A,1)>3 ||
        travel.reserve(Axis::B,-1)>12 || travel.reserve(Axis::B,1)>12) {
      for (unsigned i=0;i<4;++i) {
        if (travel.known(i)) number(travel.boundRaw(i)); else field("-");
        number(travel.reserve(Axis(i/2),i%2 ? 1 : -1));
      }
    }
    send(Priority::Stop);
    return;
  }
  if (same(line,"HELLO")) {
    begin("HELLO,4,120,KEATS2");
    field(link.motionAllowed() ? link.identity().uid : "-"); field(boot());
    send(Priority::Reply);
    return;
  }
  strcpy(request,line);
  unsigned width = 1;
  fields[0] = line;
  bool bad = !*line;
  for (char* p=line; *p; ++p) {
    if (*p == ',') {
      if (width == 26) { bad = true; break; }
      *p = 0; fields[width++] = p+1;
    } else if (*p <= ' ' || *p > '~') bad = true;
  }
  for (unsigned i=0; i<width; ++i) if (!*fields[i]) bad = true;
  unsigned op = 1;
  while (op <= unsigned(Command::Run) && !same(fields[0],operations[op])) ++op;
  if (bad) {
    if (op <= unsigned(Command::Run)) {
      uint32_t q = 0, gen;
      if (width > 3 && !uintField(fields[3],q)) q = 0;
      if (op >= unsigned(Command::Clear) && !runQ && width > 2 && same(fields[1],boot()) &&
          uintField(fields[2],gen) && gen == generation) clearPlan();
      error(operations[op],q,"ARG");
    } else { begin("ERR,LINE,ARG"); send(Priority::Reply); }
    return;
  }
  if (same(fields[0],"PING")) {
    uint32_t g,h,n;
    if (width == 5 && same(fields[1],boot()) && uintField(fields[2],g) && g == generation &&
        uintField(fields[3],h) && uintField(fields[4],n)) renewRun(h,n,now);
    return;
  }
  if (op <= unsigned(Command::Run)) business(Command(op),width);
  else { begin("ERR,LINE,ARG"); send(Priority::Reply); }
}

[[gnu::noinline]] void emitProbeDiagnostic(bool faultWindow=false) {
  const bool a = evidence.budget.axis == Axis::A;
  const int32_t origin = a ? evidence.start.a : evidence.start.b;
  begin("DIAG"); field(boot()); number(probeGeneration); number(evidence.goQ);
  field(a ? "A" : "B");
  if (evidence.edgeSeen) number(evidence.firstUs); else field("-1");
  number(evidence.offUs);
  signedField(evidence.peak-origin);
  signedField((a ? evidence.end.a : evidence.end.b)-origin);
  if (faultWindow) {
    field(faults[unsigned(travel.fault())]);
    field(travel.diagnosticCut());
    signedField(evidence.trip-origin);
    signedField(evidence.off-origin);
  }
  // Best effort on the dedicated sample slot. Diagnostics never grant a
  // motion request, extend a lease, or prevent an urgent STOP/FAULT reply.
  if (length <= S2Link::MaxData) {
    frame[length] = 0;
    link.tryTx(frame,Priority::Sample);
  }
}

[[gnu::noinline]] void serviceJog(uint32_t us) {
  if (armedQ) {
    if (!travel.fresh(armedE) || us-armedAt >= 80000) {
      const bool timeout = us-armedAt >= 80000;
      const uint32_t q = armedQ;
      armedQ = 0;
      if (timeout) travel.revoke(Fault::TxTimeout);
      else { jogQ = 0; error("JOG",q,"STALE",q == lastQ); }
    } else if (link.isIdle()) {
      const uint32_t q = armedQ;
      armedQ = 0;
      if (!travel.keatsStart(q,armedE,jog,armedProof) && travel.fault() == Fault::None) {
        jogQ = 0;
        error("JOG",q,"STALE",q == lastQ);
      }
    }
    return;
  }
  if (!jogQ || !travel.sample(evidence) || evidence.goQ != jogQ || !evidence.stable) return;
  refreshPosition();
  if (current.e != evidence.e) { travel.revoke(Fault::Unstable); return; }
  const bool a = jog.axis == Axis::A;
  verifyAxes &= ~(1u << unsigned(jog.axis));
  const int32_t increased = travel.reserve(jog.axis,jog.direction)-jog.reserve;
  if (referenced && increased > 0) {
    // Retain the tightened envelope for low-power inward recovery. A
    // new validated CFG is required before work can authorize drawing.
    Range& limits = a ? work.a : work.b;
    if (jog.direction > 0) limits.hi -= increased;
    else limits.lo += increased;
    if (configured) {
      configured = false;
      clearPlan();
      link.discardTelemetry();
    }
  }
  const int32_t origin = a ? evidence.start.a : evidence.start.b;
  requestReply("JOG",jogQ); number(evidence.e); number(current.rawA); number(current.rawB);
  signedField(jog.direction*(evidence.trip-origin));
  signedField(jog.direction*(evidence.off-origin));
  signedField(jog.direction*(evidence.peak-origin));
  signedField(jog.direction*((a ? evidence.end.a : evidence.end.b)-origin));
  number(evidence.offUs); field(evidence.step ? "STEP" : "TIMER");
  send(Priority::Reply,jogQ == lastQ);
  emitProbeDiagnostic();
  jogQ = 0;
}

// The rack resolves 2 degrees per encoder count. While moving, a small lead
// can be taken up by the ramp; at a checkpoint both axes must actually settle.
constexpr float RackCountDeg = 360.0f / configs[0].countsPerRevolution;
constexpr float RackLeadDeg = 3 * RackCountDeg;

int pidDrive(PID& p, const AxisConfig& c, float target, float y, float dt, bool hold = false) {
  const float err = target-y;
  const bool history = p.initialized;
  if (history) p.velocity += dt/(.040f+dt)*((y-p.last)/dt-p.velocity);
  p.last = y; p.initialized = true;
  if (hold || fabsf(err) <= c.tolerance) { p.integral = 0; return 0; }
  const float proportional = c.kp*err, derivative = -c.kd*p.velocity;
  if (history) {
    const float trial = constrain(p.integral+c.ki*err*dt,-c.integralLimit,c.integralLimit);
    const float output = proportional+trial+derivative;
    if (!((output > c.maxPwm && err > 0) || (output < -c.maxPwm && err < 0))) p.integral = trial;
  }
  const float output = proportional+p.integral+derivative;
  if (output*err <= 0) return 0;
  const int magnitude = int(constrain(fabsf(output),float(c.minPwm),float(c.maxPwm)));
  return err > 0 ? magnitude : -magnitude;
}
[[gnu::noinline]] int calculateDrive(unsigned i, uint32_t now, float dt, float target, float y, bool hold = false) {
  auto& f = feedback[i];
  const auto& c = configs[i];
  const bool inBand = hold || fabsf(target-y) <= c.tolerance;
  if (!f.pid.initialized || inBand || fabsf(target-y) < fabsf(target-f.pid.last)) f.trackingAt = now;
  else if (now-f.trackingAt >= 850) { travel.revoke(Fault::Tracking); return 0; }
  f.oldIntegral = f.pid.integral;
  return pidDrive(f.pid,c,target,y,dt,hold);
}
void verifyProgress(unsigned i, uint32_t now, float position, int pwm, int requested) {
  auto& f = feedback[i];
  if (!pwm && requested) f.pid.integral = f.oldIntegral;
  const int sign = (pwm > 0) - (pwm < 0);
  if (!sign || sign != f.sign || sign*(position-f.best) > 0) {
    f.best = position;
    f.progressAt = now;
  } else if (now-f.progressAt >= 300) {
    stalledAxes |= 1u << i;
    travel.revoke(Fault::NoFeedback);
  }
  f.sign = sign;
}
[[gnu::noinline]] void finishControl(uint32_t now, bool atTarget) {
  if (!atTarget) { settling = false; return; }
  if (!settling) { settling = true; settleAt = now; return; }
  if (now-settleAt < 150 || now-current.changedMs < 50) return;
  if (segment+1 < planCount) {
    segmentStart[0] = angle(plan[segment].a); segmentStart[1] = angle(plan[segment].b);
    ++segment; segmentAt = now; settling = false;
    rackRecovery = 0;
    return;
  }
  if (!travel.finishRun(&current,current.e)) { settling = false; return; }
  telemetry(Priority::Sample,now);
  if (!replyTxFailed) {
    context("DONE"); number(runQ); number(job); number(sequence); number(now);
    send(Priority::Reply);
  }
  clearPID();
  clearPlan();
}
float driveTarget[2], drivePosition[2];
int driveRequest[2];
bool driveCheckpoint;
[[gnu::noinline]] bool prepareControl(uint32_t now, uint32_t us) {
  if (!runQ || travel.phase() != Phase::Running) return false;
  const uint32_t dt = us-controlAt;
  if (dt < 5000) return false;
  if (dt > 25000) { travel.revoke(Fault::ControlTime); return false; }
  controlAt = us;
  while (!plan[segment].checkpoint && now-segmentAt >= plan[segment].ms) {
    segmentAt += plan[segment].ms;
    segmentStart[0] = angle(plan[segment].a); segmentStart[1] = angle(plan[segment].b);
    ++segment;
  }
  const auto& w = plan[segment];
  const uint32_t elapsed = now-segmentAt;
  if (elapsed >= w.ms+2000u) { travel.revoke(Fault::Tracking); return false; }
  const bool checkpoint = elapsed >= w.ms;
  const float fraction = checkpoint ? 1 : float(elapsed)/w.ms;
  const float ta = segmentStart[0]+fraction*(angle(w.a)-segmentStart[0]);
  const float tb = segmentStart[1]+fraction*(angle(w.b)-segmentStart[1]);
  targets[0] = lroundf(ta*1000); targets[1] = lroundf(tb*1000);
  refreshPosition();
  const Point p = relative(current.position);
  if (!current.valid || !drawing.contains(current.position)) {
    travel.revoke(current.valid ? Fault::TravelLimit : Fault::Encoder);
    return false;
  }
  drivePosition[0] = countDegrees(0,p.a); drivePosition[1] = countDegrees(1,p.b);
  const float center = checkpoint ? roundf(ta/RackCountDeg)*RackCountDeg : ta;
  driveTarget[0] = checkpoint && settling ? center : ta;
  driveTarget[1] = tb;
  const float errorA = ta-drivePosition[0];
  const float deltaA = angle(w.a)-segmentStart[0];
  bool holdA = (checkpoint || deltaA == 0) ? fabsf(driveTarget[0]-drivePosition[0]) <= RackCountDeg
                                          : errorA*deltaA < 0 && fabsf(errorA) <= RackLeadDeg;
  if (checkpoint) {
    const float remaining = center-drivePosition[0];
    if (rackRecovery*remaining <= 0) rackRecovery = 0;
    // Springback took an unpowered rack out of its capture band on the
    // approach side. On this retry, keep driving past the entry count.
    const float previous = feedback[0].pid.last;
    if (!current.pwmA && !holdA && lastRackDrive*remaining > 0 &&
        lastRackDrive*(drivePosition[0]-previous) < 0 && fabsf(center-previous) <= RackCountDeg)
      rackRecovery = lastRackDrive;
    if (rackRecovery) holdA = false;
  }
  driveRequest[0] = calculateDrive(0,now,dt*.000001f,rackRecovery ? center : ta,drivePosition[0],holdA);
  if (travel.fault() != Fault::None) return false;
  driveRequest[1] = calculateDrive(1,now,dt*.000001f,tb,drivePosition[1]);
  driveCheckpoint = checkpoint;
  return travel.fault() == Fault::None;
}
[[gnu::noinline]] void checkControl(uint32_t now) {
  refreshPosition();
  if (current.pwmA) lastRackDrive = current.pwmA > 0 ? 1 : -1;
  verifyProgress(0,now,drivePosition[0],current.pwmA,driveRequest[0]);
  verifyProgress(1,now,drivePosition[1],current.pwmB,driveRequest[1]);
  const Point measured = relative(current.position);
  finishControl(now,driveCheckpoint && !rackRecovery &&
                fabsf(driveTarget[0]-countDegrees(0,measured.a)) <= RackCountDeg &&
                fabsf(driveTarget[1]-countDegrees(1,measured.b)) <= configs[1].tolerance &&
                !current.pwmA && !current.pwmB && travel.fault() == Fault::None);
}
void onLinkFault(void*, uint32_t) {
  const bool rx = link.txFault() == S2Link::TxFault::None;
  travel.revoke(rx ? Fault::RxError : Fault::TxTimeout);
  if (rx) link.acknowledgeRxFault();
}
void encoderEdge(Axis axis) {
  const auto& c = configs[unsigned(axis)];
  const int level = digitalRead(c.encoderA);
  travel.edge(axis,level != digitalRead(c.encoderB) ? 1 : -1,millis(),level);
}
void encoderA() { encoderEdge(Axis::A); }
void encoderB() { encoderEdge(Axis::B); }
} // namespace

void setup() {
  for (const auto& c : configs) {
    pinMode(c.input1,OUTPUT); pinMode(c.input2,OUTPUT); pinMode(c.enable,OUTPUT);
    writeEN(nullptr,Axis(&c-configs),0);
    writeDirection(nullptr,Axis(&c-configs),0);
    pinMode(c.encoderA,INPUT_PULLUP); pinMode(c.encoderB,INPUT_PULLUP);
  }
#if defined(ARDUINO_UNOWIFIR4)
  for (unsigned i=0; i<2; ++i) {
    if (!pwmChannels[i]->begin(490.0f,0.0f)) pwmFailure = true;
    pwmPeriods[i] = pwmChannels[i]->get_timer()->get_period_raw();
    pwmMux[i] = enablePfs(i) & (IOPORT_CFG_PERIPHERAL_PIN | R_PFS_PORT_PIN_PmnPFS_PSEL_Msk);
    if (!(pwmMux[i] & IOPORT_CFG_PERIPHERAL_PIN) || !pwmPeriods[i]) pwmFailure = true;
    disableEN(nullptr,Axis(i));
  }
#endif
  travel.beginKeats();
#if defined(ARDUINO_UNOWIFIR4)
  if (pwmFailure) travel.revoke(Fault::Internal);
#endif
  attachInterrupt(digitalPinToInterrupt(configs[0].encoderA),encoderA,CHANGE);
  attachInterrupt(digitalPinToInterrupt(configs[1].encoderA),encoderB,CHANGE);
  link.init();
}

void loop() {
  const uint32_t now = millis();
  travel.service(now);
  if (runQ && now-leaseAt >= 1000) travel.revoke(Fault::LinkTimeout);
  const auto phase = travel.phase();
  link.service(micros(),{true,phase == Phase::Starting,phase == Phase::Pulse},nullptr,nullptr,onLinkFault);
  reportFault();
  if (link.linkFault()) return;
  completedRunSample();
  if (travel.takeFaultProbe(evidence)) emitProbeDiagnostic(true);
  for (unsigned i=0; i<2 && link.rxPoll(line); ++i) {
    pendingCommand = Command::Unknown;
    handle(now);
    if (pendingCommand != Command::Unknown) {
      if (const char* reason = execute(pendingCommand,lastQ,now)) {
        if (pendingCommand >= Command::Clear) clearPlan();
        error(operations[unsigned(pendingCommand)],lastQ,reason,true);
      }
    }
    reportFault();
    if (replyTxFailed) break;
  }
  if (!replyTxFailed) serviceJog(micros());
  if (!replyTxFailed && prepareControl(millis(),micros()) &&
      travel.runDrive(-driveRequest[0],driveRequest[1],current.e)) checkControl(millis());
#if defined(ARDUINO_UNOWIFIR4)
  if (pwmFailure && (travel.fault() == Fault::None || travel.fault() == Fault::NoFeedback))
    travel.revoke(Fault::Internal);
#endif
  reportFault();
  if (expected && !runQ && !travel.fresh(queueE)) clearPlan();
  if (now-printAt >= SamplePeriodMs) {
    printAt = now;
    if (!armedQ) telemetry(Priority::Telemetry,now);
    else ++sequence;
  }
  if (replyTxFailed) { replyTxFailed = false; revoke(); }
}
