#pragma once
#include <stdint.h>
#if defined(ARDUINO_UNOWIFIR4)
#include <Arduino.h>
#endif

namespace s2travel {
enum class Axis : uint8_t { A, B };
enum class Tool : uint8_t { Bare, Pen };
enum class Route : uint8_t { Teach, Reuse };
enum class Mark : uint8_t { AMin, AMax, BMin, BMax, Zero };
enum class Fault : uint8_t { None, Window, Encoder, PrestartMotion, Reverse, OtherAxis, Coast, NoFeedback, Unstable, LinkTimeout, Tracking, TravelLimit, TxTimeout, RxError, ControlTime, Internal };
enum class Phase : uint8_t { Locked, Local, Aligned, Starting, Pulse, Settling, Configured, Ready, Running, Fault };

struct Point { int32_t a, b; };
struct Range {
  int32_t lo, hi;
  bool contains(int64_t n) const { return n >= lo && n <= hi; }
  bool contains(Range r) const { return r.lo <= r.hi && contains(r.lo) && contains(r.hi); }
};
struct Window {
  Range a, b;
  bool contains(Point p) const { return a.contains(p.a) && b.contains(p.b); }
  bool contains(Window w) const { return a.contains(w.a) && b.contains(w.b); }
};
struct Snapshot {
  uint32_t rawA, rawB, e, edgeA, edgeB, changedMs;
  Point position;
  bool valid, machine;
  int16_t pwmA, pwmB;
  Phase phase;
  Fault fault;
};
struct P {
  uint64_t id;
  Tool tool;
  int32_t wa, wb, aLo, aHi, bLo, bHi, zA, zB, gAneg, gApos, gBneg, gBpos;
};
struct Budget {
  Axis axis;
  int32_t direction;
  uint8_t pwm;
  uint32_t ms;
  int32_t step, reserve;
};
constexpr int32_t KeatsASpan = 440;
constexpr int32_t KeatsBSpan = 500;
constexpr Window TeachingWindow{{-KeatsASpan,KeatsASpan},{-KeatsBSpan,KeatsBSpan}};
constexpr int32_t ACoastLimit = 15;
constexpr int32_t BLongCoastLimit = 20;
constexpr int32_t CoastMargin = 2;
constexpr int32_t ALongTrialExtra = 8;
inline uint32_t jogTime(Axis axis, int32_t step) {
  if (axis == Axis::A) return step == 2 ? 55 : step == 5 ? 70 : step == 10 ? 110 : 0;
  if (axis == Axis::B) return step == 1 ? 45 : step == 2 ? 55 : step == 5 ? 65 : step == 20 ? 120 : 0;
  return 0;
}
inline bool jogPreset(const Budget& b) {
  return b.ms && b.ms == jogTime(b.axis,b.step) && b.pwm == (b.axis == Axis::A ? 80 : 50);
}
inline bool longJog(const Budget& b) { return b.step == (b.axis == Axis::A ? 10 : 20); }
inline bool inwardPulse(const Budget& b) {
  return b.axis == Axis::A ? b.step == 2 && jogPreset(b)
                           : b.axis == Axis::B && b.pwm == 50 && b.ms == 45 && b.step == 1;
}
struct Evidence {
  uint32_t goQ, armQ, cellQ, e;
  Budget budget;
  Point start, end;
  int32_t trip, off, peak, rebound;
  uint32_t offUs, firstUs;
  bool step, stable, edgeSeen;
};
struct Capture { Point position; uint32_t e, goQ, cellQ; bool present; };

// All callbacks except revoked run with IRQs masked, except that drain
// deliberately enables interrupts to deliver both encoder IRQs.
struct IO {
  void* context;
  uint32_t (*mask)(void*);
  void (*restore)(void*, uint32_t);
  void (*drain)(void*);
  uint8_t (*levels)(void*);
  uint8_t (*pending)(void*);
  void (*barrier)(void*);
  void (*enable)(void*, Axis, uint8_t);
  void (*direction)(void*, Axis, int32_t); // machine direction; zero clears both pins
  uint32_t (*micros)(void*);
  void (*revoked)(void*, Fault);
  void (*disable)(void*, Axis) = nullptr;
};

#if defined(ARDUINO_UNOWIFIR4)
inline uint32_t boardMask(void*) {
  const uint32_t previous = __get_PRIMASK();
  __disable_irq();
  return previous;
}
inline void boardRestore(void*, uint32_t previous) { __set_PRIMASK(previous); }
inline void boardDrain(void*) { __enable_irq(); __ISB(); }
inline uint8_t boardPending(void*) {
  uint8_t mask = 0;
  for (unsigned slot = 0; slot < sizeof(R_ICU->IELSR) / sizeof(R_ICU->IELSR[0]); ++slot) {
    const uint32_t link = R_ICU->IELSR[slot];
    const uint32_t event = link & R_ICU_IELSR_IELS_Msk;
    if (event != ELC_EVENT_ICU_IRQ1 && event != ELC_EVENT_ICU_IRQ0) continue;
    if ((link & R_ICU_IELSR_IR_Msk) || NVIC_GetPendingIRQ(static_cast<IRQn_Type>(slot)))
      mask |= event == ELC_EVENT_ICU_IRQ1 ? 1 : 2;
  }
  return mask;
}
inline uint8_t boardLevels(void*) {
  return (digitalRead(2) == HIGH ? 1 : 0) | (digitalRead(10) == HIGH ? 2 : 0) |
         (digitalRead(3) == HIGH ? 4 : 0) | (digitalRead(11) == HIGH ? 8 : 0);
}
inline void boardBarrier(void*) { __DMB(); }
inline uint32_t boardMicros(void*) { return micros(); }
#endif

inline Window fixedWindow() { return {{-186, 117}, {-58, 58}}; }
inline bool rawDelta(uint32_t raw, uint32_t anchor, int64_t& out) {
  const uint32_t distance = raw - anchor;
  if (distance == 0x80000000u) return false;
  out = distance < 0x80000000u ? int64_t(distance) : int64_t(distance) - 4294967296LL;
  return true;
}
inline bool toMachine(Point w, uint32_t rawA, uint32_t rawB, uint32_t anchorA,
                      uint32_t anchorB, Point& out) {
  int64_t da, db;
  if (!rawDelta(rawA, anchorA, da) || !rawDelta(rawB, anchorB, db)) return false;
  da = int64_t(w.a) - da;
  db += w.b;
  if (da < INT32_MIN || da > INT32_MAX || db < INT32_MIN || db > INT32_MAX) return false;
  out = {int32_t(da), int32_t(db)};
  return true;
}

// Exact integer command units, e.g. millidegrees with unitsPerDegree=1000.
// Return floor/ceiling envelopes so testing containment rounds inward.
inline bool targetEnvelope(Point zero, int32_t a, int32_t b,
                           uint32_t unitsPerDegree, Window& out, bool paperAxes = false) {
  if (!unitsPerDegree) return false;
  const int64_t denominator = 360LL * unitsPerDegree;
  const int64_t numerators[] = {(paperAxes ? 180LL : -180LL) * a, 1494LL * b};
  const int32_t zeros[] = {zero.a, zero.b};
  Range result[2];
  for (unsigned i = 0; i < 2; ++i) {
    const int64_t center = zeros[i] + numerators[i] / denominator;
    const int64_t remainder = numerators[i] % denominator;
    const int64_t lo = center - (remainder < 0);
    const int64_t hi = center + (remainder > 0);
    if (lo < INT32_MIN || hi > INT32_MAX) return false;
    result[i] = {int32_t(lo), int32_t(hi)};
  }
  out = {result[0], result[1]};
  return true;
}

class Guard {
 public:
  explicit Guard(IO io, uint32_t now = 0) : io_(io), changed_(now) {}
  Guard(const Guard&) = delete;
  Guard& operator=(const Guard&) = delete;

  // Call once for each delivered CHANGE IRQ, with the x2 signed raw increment.
  // An IRQ whose A/B phase is ambiguous must pass zero. now is millis();
  // Pulse qualification timestamps the ISR independently through IO::micros.
  void edge(Axis axis, int32_t rawStep, uint32_t now, int countedLevel = -1) {
    const bool faultCoast = observeFault_ && io_.micros(io_.context) - cutUs_ < 300000u;
    const uint32_t edgeUs = phase_ == Phase::Pulse || phase_ == Phase::Settling || faultCoast
        ? io_.micros(io_.context) : 0;
    const uint32_t select = windowSelect_;
    if (select & 2u) windowSelect_ = select & 1u;
    const unsigned index = static_cast<unsigned>(axis);
    const int32_t direction = directions_[index];
    const bool run = phase_ == Phase::Running ||
                     (phase_ == Phase::Starting && resume_ == Phase::Running);
    const bool startingMotion = phase_ == Phase::Starting && (!run || axis == startAxis_);
    if (epoch_ == UINT32_MAX || (rawStep != -1 && rawStep != 1)) {
      latch(Fault::Encoder);
      shutdownEdge(axis);
      return;
    }
    if (keats_ && run && countedLevel >= 0) {
      // Each CHANGE IRQ must toggle the counted channel. The direction
      // channel can change independently without indicating a count.
      const uint8_t pin = index ? 4u : 1u;
      if (bool(runLevels_ & pin) == bool(countedLevel)) latch(Fault::Encoder);
      runLevels_ ^= pin;
    }
    ++epoch_;
    if (axis == Axis::A) { ++edgeA_; rawA_ += uint32_t(rawStep); }
    else { ++edgeB_; rawB_ += uint32_t(rawStep); }
    changed_ = now;
    if (!watch_) return;
    Point coordinate;
    const bool valid = keats_ ? bootPosition(rawA_-localA_,rawB_-localB_,coordinate) : aligned_
        ? toMachine(witness_, rawA_, rawB_, anchorA_, anchorB_, coordinate)
        : toMachine({0, 0}, rawA_, rawB_, localA_, localB_, coordinate);
    if (!valid) latch(Fault::Encoder);
    else if (!windows_[select & 1u].contains(coordinate)) latch(Fault::Window);
    else if (keats_ && run && !runWork_.contains(coordinate)) latch(Fault::TravelLimit);
    if (keats_ && valid && (fault_ == Fault::None || fault_ == Fault::NoFeedback)) {
      const int32_t x = value(coordinate, axis);
      if (x < low_[index]) low_[index] = x;
      if (x > high_[index]) high_[index] = x;
      if (high_[index] - low_[index] > (index ? KeatsBSpan : KeatsASpan)) latch(Fault::Window);
    }
    const int32_t machineStep = !keats_ && axis == Axis::A ? -rawStep : rawStep;
    if (startingMotion || (coastProtected_ & (1u << index))) latch(Fault::PrestartMotion);
    else if (run && !direction) stoppedEdge(index, machineStep);
    else if (run && direction != machineStep)
      latch(phase_ == Phase::Starting ? Fault::PrestartMotion : Fault::Reverse);
    const bool trackingPulse = phase_ == Phase::Pulse || phase_ == Phase::Settling || faultCoast;
    const bool timerCut = valid && trackingPulse && pulseEdge(axis, edgeUs, coordinate);
    if (keats_ && valid && axis == budget_.axis && (phase_ == Phase::Settling || faultCoast) &&
        edgeUs-cutUs_ < 300000u) {
      windowPeak_ = evidence_.peak;
      windowEnd_ = value(coordinate,axis);
    }
    if (keats_ && phase_ == Phase::Pulse &&
        ((fault_ == Fault::None && (stepHit_ || timerCut)) || fault_ == Fault::NoFeedback || fault_ == Fault::Reverse)) {
      const uint32_t saved = io_.mask(io_.context);
      stopPulse(now,coordinate);
      io_.restore(io_.context,saved);
    }
    if (phase_ == Phase::Settling && (fault_ == Fault::Coast || fault_ == Fault::Reverse))
      observeFault_ = true;
    shutdownEdge(axis);
  }

 private:
  void shutdownEdge(Axis axis) {
    if (!keats_ || fault_ == Fault::None || phase_ == Phase::Fault) return;
    const uint32_t saved = io_.mask(io_.context);
    offLocked(axis);
    phase_ = Phase::Fault;
    io_.restore(io_.context,saved);
  }

  // The KEATS guard is permanently in boot-local machine coordinates.
  static bool bootPosition(uint32_t a, uint32_t b, Point& p) {
    if (a == 0x80000000u || b == 0x80000000u) return false;
    p.a = a <= INT32_MAX ? int32_t(a) : -int32_t(uint32_t(0)-a);
    p.b = b <= INT32_MAX ? int32_t(b) : -int32_t(uint32_t(0)-b);
    return true;
  }

  [[gnu::noinline]] bool pulseEdge(Axis axis, uint32_t edgeUs, Point coordinate) {
    bool timerCut = false;
    if (axis != budget_.axis) latch(Fault::OtherAxis);
    else {
      const int32_t position = value(coordinate, axis);
      if (!evidence_.edgeSeen) {
        evidence_.firstUs = edgeUs - pulseUs_;
        evidence_.edgeSeen = true;
      }
      evidence_.end = coordinate;
      const int32_t progress = budget_.direction * (position - value(evidence_.start, axis));
      if (progress < 0 || (phase_ == Phase::Pulse &&
          budget_.direction * (position - evidence_.peak) < 0)) latch(Fault::Reverse);
      if (budget_.direction * (position - evidence_.peak) > 0) evidence_.peak = position;
      if (keats_) {
        // Retain measured overtravel even if STOP interrupts the settling window.
        const unsigned side = unsigned(axis)*2 + (budget_.direction > 0);
        int32_t extra = progress - budget_.step;
        if (phase_ != Phase::Pulse) {
          const int32_t tail = budget_.direction * (position - evidence_.trip);
          if (tail > extra) extra = tail;
        }
        if (extra > overshoot_[side]) overshoot_[side] = extra;
      }
      int32_t limit = budget_.reserve;
      if (keats_ && phase_ != Phase::Pulse) {
        if (axis == Axis::A) limit = ACoastLimit;
        if (axis == Axis::B && longJog(budget_)) limit = BLongCoastLimit;
      }
      if (progress > budget_.step && progress - budget_.step > limit) latch(Fault::Coast);
      if (phase_ != Phase::Pulse) {
        const int32_t coast = budget_.direction * (position - evidence_.trip);
        if (coast > limit) latch(Fault::Coast);
      } else if (pulseExpired(edgeUs)) {
        // An expired edge can advance the off position, never the qualified trip.
        if (keats_) timerCut = true;
        else latch(pulseFeedback_ ? Fault::Unstable : Fault::NoFeedback);
      } else if (fault_ == Fault::None) {
        if (progress > 0) {
          pulseFeedback_ = true;
          progressUs_ = edgeUs;
          if (keats_) evidence_.trip = position;
        }
        if (!stepHit_ && progress >= budget_.step) {
          evidence_.trip = position;
          stepHit_ = true;
        }
      }
      const int32_t retreat = budget_.direction * (evidence_.peak - position);
      if (retreat > evidence_.rebound) evidence_.rebound = retreat;
    }
    return timerCut;
  }

  bool pulseExpired(uint32_t us) const {
    const uint32_t last = pulseFeedback_ ? progressUs_ : pulseUs_;
    return us - pulseUs_ >= pulseDurationUs_ ||
           (keats_ && us-last >= (budget_.axis == Axis::A ? 35000u : 45000u));
  }

  [[gnu::noinline]] void stopPulse(uint32_t now, Point position) {
    const uint8_t levels = io_.levels(io_.context);
    offLocked(budget_.axis);
    io_.barrier(io_.context);
    const uint32_t disabled = io_.micros(io_.context);
    if (io_.levels(io_.context) != levels || io_.pending(io_.context)) latch(Fault::Unstable);
    evidence_.offUs = keats_ ? disabled - pulseUs_ : disabled;
    evidence_.off = value(position,budget_.axis);
    cutUs_ = disabled;
    windowEnd_ = evidence_.off;
    windowPeak_ = evidence_.peak;
    evidence_.step = stepHit_;
    if (!stepHit_ && (!keats_ || !pulseFeedback_ || fault_ != Fault::None)) evidence_.trip = evidence_.off;
    if (budget_.direction * (evidence_.off - evidence_.trip) > budget_.reserve) latch(Fault::Coast);
    if (!pulseFeedback_) latch(Fault::NoFeedback);
    diagnosticCut_ = fault_ == Fault::Reverse ? "FAULT" : stepHit_ ? "STEP" : "TIMER";
    observeFault_ = keats_ && (fault_ == Fault::NoFeedback || fault_ == Fault::Reverse || fault_ == Fault::Coast);
    offMs_ = now;
    phase_ = Phase::Settling;
  }

 public:
  void beginKeats() {
    Lock lock(*this);
    keats_ = watch_ = true;
    localA_ = rawA_;
    localB_ = rawB_;
    window() = TeachingWindow;
    phase_ = Phase::Local;
  }

#if !defined(ARDUINO_UNOWIFIR4)
  void seedSimulator(uint32_t a, uint32_t b, uint32_t e) {
    rawA_ = localA_ = a;
    rawB_ = localB_ = b;
    epoch_ = e;
  }
#endif

  [[gnu::noinline]] bool fresh(uint32_t e) const {
    Lock lock(*this);
    return quiet(e, 0);
  }

  [[gnu::noinline]] bool clearNoFeedback(uint32_t e, uint32_t now) {
    Lock lock(*this);
    if (!keats_ || fault_ != Fault::NoFeedback || phase_ != Phase::Fault ||
        epoch_ != e || now - changed_ < 300 || directions_[0] || directions_[1] ||
        pwm_[0] || pwm_[1] || io_.pending(io_.context)) return false;
    const uint8_t levels = io_.levels(io_.context);
    lock.drain();
    if (fault_ != Fault::NoFeedback || epoch_ != e || levels != io_.levels(io_.context) ||
        io_.pending(io_.context)) return false;
    resetTrials();
    fault_ = Fault::None;
    phase_ = Phase::Local;
    lock.release();
    return fault_ == Fault::None;
  }

  [[gnu::noinline]] bool takeFaultProbe(Evidence& out) {
    Lock lock(*this);
    if (!observeFault_ || io_.micros(io_.context)-cutUs_ < 300000u) return false;
    observeFault_ = false;
    out = evidence_;
    out.peak = windowPeak_;
    (out.budget.axis == Axis::A ? out.end.a : out.end.b) = windowEnd_;
    return true;
  }

  [[gnu::noinline]] bool keatsMark(unsigned mark, uint32_t e, const Snapshot& s) {
    Lock lock(*this);
    if (!quiet(e, 0, false)) return false;
    Window w = window();
    if (mark == 0 && s.position.a > w.a.lo) w.a.lo = s.position.a;
    if (mark == 1 && s.position.a < w.a.hi) w.a.hi = s.position.a;
    if (mark == 2 && s.position.b > w.b.lo) w.b.lo = s.position.b;
    if (mark == 3 && s.position.b < w.b.hi) w.b.hi = s.position.b;
    if (!w.contains(s.position) || !switchWindow(w,e,lock)) return false;
    known_ |= mark < 4 ? 1u << mark : 0;
    phase_ = Phase::Local;
    return true;
  }

  // Only explicit operator actions may replace taught bounds. Boot coordinates,
  // observed travel span and learned braking distances survive these operations.
  [[gnu::noinline]] bool reopenTeaching(uint32_t e, uint32_t now) {
    Lock lock(*this);
    if (!keats_ || (phase_ != Phase::Local && phase_ != Phase::Ready) ||
        !quiet(e,now) || pwm_[0] || pwm_[1] || now-changed_ < 300 ||
        !switchWindow(TeachingWindow,e,lock)) return false;
    known_ = 0;
    hasActive_ = pathValid_ = false;
    resetTrials();
    phase_ = Phase::Local;
    return true;
  }

  [[gnu::noinline]] bool keatsInstall(const P& p, const Snapshot& s, bool rebind = false) {
    Lock lock(*this);
    const Window w = outerOf(p);
    if (!quiet(s.e, 0, false) || pwm_[0] || pwm_[1] ||
        !(rebind ? TeachingWindow : window()).contains(w) || !w.contains(s.position) ||
        !switchWindow(w,s.e,lock)) return false;
    if (rebind) { pathValid_ = false; resetTrials(); }
    active_ = p;
    hasActive_ = true;
    known_ = 15;
    phase_ = Phase::Ready;
    return true;
  }

  int32_t reserve(Axis axis, int direction) const {
    const unsigned i = unsigned(axis)*2 + (direction > 0);
    const int32_t measured = overshoot_[i] + CoastMargin;
    const int32_t site = siteReserve_[i];
    const int32_t floor = i < 2 ? 3 : 12;
    const int32_t minimum = site > floor ? site : floor;
    return measured > minimum ? measured : minimum;
  }

  void saveReserves(const P& p) {
    const int32_t values[] = {p.gAneg,p.gApos,p.gBneg,p.gBpos};
    for (unsigned i=0; i<4; ++i)
      if (values[i] > siteReserve_[i]) siteReserve_[i] = values[i];
  }

  const char* diagnosticCut() const { return diagnosticCut_; }
  bool windowContains(const P& p) const { return window().contains(outerOf(p)); }
  bool known(unsigned side) const { return known_ & (1u << side); }
  uint32_t boundRaw(unsigned side) const {
    const Range r = limits(window(),Axis(side/2));
    const uint32_t x = uint32_t(side%2 ? r.hi : r.lo);
    return side/2 ? localB_+x : localA_+x;
  }
  [[gnu::noinline]] bool keatsStart(uint32_t q, uint32_t e, const Budget& b, int32_t proof=0) {
    Lock lock(*this);
    Point position;
    if (!quiet(e,0) || !bootPosition(rawA_-localA_,rawB_-localB_,position) ||
        !fits(b,position,b.pwm,proof,q)) return false;
    const int32_t x = value(position,b.axis);
    if (proof > 0) segmentEnd_ = x + b.direction*proof;
    segmentQ_ = (proof > 0 || proof == -2) ? q : 0;
    if (budget_.axis != b.axis || !pathValid_ || pathEpoch_ != e) {
      pathValid_ = false;
      pathLo_ = pathHi_ = x;
    }
    resume_ = phase_;
    sampleValid_ = false;
    budget_ = b;
    const int32_t start = value(position,b.axis);
    evidence_.goQ = q;
    evidence_.e = e;
    evidence_.budget = b;
    evidence_.start = evidence_.end = position;
    evidence_.trip = evidence_.peak = start;
    evidence_.off = evidence_.rebound = 0;
    evidence_.offUs = 0;
    evidence_.firstUs = 0;
    evidence_.step = evidence_.stable = evidence_.edgeSeen = false;
    stepHit_ = pulseFeedback_ = false;
    pulseDurationUs_ = b.ms * 1000u;
    return startLocked(b.axis,b.direction,b.pwm,e,Phase::Pulse,lock);
  }

  Snapshot snapshot() const { Lock lock(*this); return read(); }
  Phase phase() const { return fault_ == Fault::None ? phase_ : Phase::Fault; }
  Fault fault() const { return fault_; }
  uint32_t cellQ() const { return cellQ_; }
  Window outer() const { Lock lock(*this); return window(); }
  bool inner(Window& out) const {
    Lock lock(*this);
    return hasActive_ && innerOf(active_, out);
  }
  bool target(Point zero, int32_t a, int32_t b, uint32_t scale) const {
    Lock lock(*this);
    Window limits, envelope;
    return hasActive_ && zero.a == active_.zA && zero.b == active_.zB &&
           innerOf(active_, limits) && targetEnvelope(zero, a, b, scale, envelope, keats_) &&
           limits.contains(envelope);
  }

  // An omitted I axis uses its fixed interval. PEN requires an explicit A ceiling.
  bool open(Route route, Tool tool, Point witness, Window uncertainty, Window local,
            Window assembly, uint32_t now) {
    Lock lock(*this);
    const Snapshot s = read();
    Window ceiling = intersect(fixedWindow(), assembly);
    if (phase_ != Phase::Locked || !quiet(s.e, now) ||
        witness.a < -190 || witness.a > 121 ||
        (tool == Tool::Pen && (ceiling.a.lo <= -186 || ceiling.a.hi >= 117)) ||
        !local.contains(Point{0, 0}) || !small(local, {0, 0}) ||
        !sumFits(uncertainty.a, local.a, ceiling.a) ||
        !sumFits(uncertainty.b, local.b, ceiling.b) ||
        !reachable(uncertainty.a, local.a, witness.a) ||
        !reachable(uncertainty.b, local.b, witness.b)) return false;
    route_ = route;
    tool_ = tool;
    witness_ = witness;
    uncertainty_ = uncertainty;
    ceiling_ = ceiling;
    localA_ = rawA_;
    localB_ = rawB_;
    aligned_ = false;
    window() = local;
    watch_ = true;
    phase_ = Phase::Local;
    cellQ_ = 0;
    needsCell_ = false;
    hasStage_ = hasActive_ = armValid_ = sampleValid_ = false;
    reuseEstablished_ = false;
    for (auto& point : marks_) point.present = false;
    return true;
  }

  bool align(uint32_t e, uint32_t now) {
    Lock lock(*this);
    const Snapshot s = read();
    if (phase_ != Phase::Local || !quiet(e, now) || !s.valid ||
        !uncertainty_.a.contains(int64_t(witness_.a) - s.position.a) ||
        !uncertainty_.b.contains(int64_t(witness_.b) - s.position.b)) return false;
    // Translate the existing local window without enlarging it.
    const Point origin{witness_.a - s.position.a, witness_.b - s.position.b};
    window() = {{origin.a + window().a.lo, origin.a + window().a.hi},
               {origin.b + window().b.lo, origin.b + window().b.hi}};
    anchorA_ = s.rawA;
    anchorB_ = s.rawB;
    alignE_ = s.e;
    aligned_ = true;
    armValid_ = sampleValid_ = false;
    phase_ = Phase::Aligned;
    return true;
  }

  bool cell(uint32_t q, uint32_t e, Window next, uint32_t now) {
    Lock lock(*this);
    const Snapshot s = read();
    if (phase_ != Phase::Aligned || q <= cellQ_ || !quiet(e, now, false) || !s.valid ||
        !window().contains(s.position) || !next.contains(s.position) || !small(next, s.position) ||
        !ceiling_.contains(next) || (route_ == Route::Reuse &&
        (!reuseEstablished_ || !reuseWindow_.contains(next)))) return false;
    if (!switchWindow(next, e, lock)) return false;
    cellQ_ = q;
    needsCell_ = false;
    armValid_ = sampleValid_ = false;
    return true;
  }

  bool budgetFits(const Budget& b, Point position, uint8_t siteMaxPwm, int32_t proof=0, uint32_t q=0) const {
    Lock lock(*this);
    return watch_ && fault_ == Fault::None && fits(b, position, siteMaxPwm,proof,q);
  }

  bool arm(uint32_t q, uint32_t cell, uint32_t e, Budget b, uint8_t siteMaxPwm, uint32_t now) {
    Lock lock(*this);
    armValid_ = false;
    const Snapshot s = read();
    if (!q || needsCell_ || !jogPhase() || cell != cellQ_ || !quiet(e, now) ||
        !s.valid || !fits(b, s.position, siteMaxPwm)) return false;
    budget_ = b;
    armE_ = e;
    armQ_ = q;
    armedMs_ = now;
    armValid_ = true;
    return true;
  }

  // Main loop owns protocol/lease/ARMED TX completion; only call after those checks.
  bool guardedStart(uint32_t armQ, uint32_t goQ, uint32_t now) {
    Lock lock(*this);
    const bool permitted = armValid_ && armQ == armQ_ && goQ > armQ && now - armedMs_ < 2000;
    armValid_ = false;
    if (!permitted || !jogPhase()) return false;
    const Snapshot s = read();
    if (fault_ != Fault::None || s.e != armE_ || io_.pending(io_.context)) {
      abortLocked(budget_.axis, lock);
      return false;
    }
    if (!quiet(armE_, now) || !s.valid || !fits(budget_, s.position, budget_.pwm)) return false;
    resume_ = phase_;
    sampleValid_ = false;
    evidence_ = {goQ, armQ, cellQ_, s.e, budget_, s.position, s.position,
                 value(s.position, budget_.axis), 0, value(s.position, budget_.axis), 0,
                 0, 0, false, false, false};
    stepHit_ = pulseFeedback_ = false;
    pulseDurationUs_ = budget_.ms * 1000u;
    return startLocked(budget_.axis, budget_.direction, budget_.pwm, s.e, Phase::Pulse, lock);
  }

  // Service every main-loop turn, before protocol and before PID writes.
  void service(uint32_t now) {
    Lock lock(*this);
    if (phase_ == Phase::Running && fault_ == Fault::None) clampOutward();
    const uint32_t us = io_.micros(io_.context);
    if (keats_ && phase_ == Phase::Running) {
      for (unsigned i = 0; i < 2; ++i) {
        if ((runTail_[i] & RestEdge) && us-runLastEdgeUs_[i] >= RunRestartUs)
          runTail_[i] &= ~RestEdge;
        if (!coast_[i]) continue;
        const uint32_t age = us-runOffUs_[i];
        // A must finish its entire coast window and be quiet for 50 ms.
        // A late edge postpones energizing; it never extends the edge allowance.
        if (age >= RunTailUs) {
          if (i || us-runLastEdgeUs_[i] >= RunRestartUs) coast_[i] = 0;
        } else if (i && age >= RunRestartUs) runTail_[i] |= CanRestart;
      }
    }
    if (phase_ == Phase::Pulse && (fault_ != Fault::None || stepHit_ ||
                                   pulseExpired(us))) {
      stopPulse(now,read().position);
    }
    if (fault_ != Fault::None) {
      if (phase_ != Phase::Fault) revokeLocked(budget_.axis, lock);
      return;
    }
    if (phase_ != Phase::Settling) return;
    if (now - offMs_ >= 2000) {
      latch(Fault::Unstable);
      revokeLocked(budget_.axis, lock);
      return;
    }
    if (now - offMs_ < 300 || now - changed_ < 300 || !quiet(epoch_, now)) return;
    const Snapshot s = read();
    const int32_t end = value(s.position, budget_.axis);
    if (budget_.direction * (end - value(evidence_.start, budget_.axis)) <= 0) {
      latch(Fault::Reverse);
      observeFault_ = keats_;
      revokeLocked(budget_.axis, lock);
      return;
    }
    evidence_.end = s.position;
    evidence_.e = s.e;
    evidence_.stable = sampleValid_ = true;
    if (keats_ && stepHit_) {
      if (end < pathLo_) pathLo_ = end;
      if (end > pathHi_) pathHi_ = end;
      pathEpoch_ = s.e;
      pathValid_ = true;
    } else pathValid_ = false;
    if (keats_) {
      const unsigned i = unsigned(budget_.axis)*2 + (budget_.direction > 0);
      // An installed guard meets every retained minimum, so its value
      // is also the retained site reserve for the corresponding side.
      const bool stable = stepHit_ && reserve(budget_.axis,budget_.direction) == budget_.reserve;
      if (!stable) {
        longPass_[i] = 0;
        segmentQ_ = 0;
      } else if (longJog(budget_)) {
        uint8_t& passes = longPass_[i];
        if (passes < 2) ++passes;
      }
      if (resume_ == Phase::Ready && reserve(budget_.axis,budget_.direction) > siteReserve_[i]) {
        hasActive_ = false;
        resume_ = Phase::Local;
      }
    }
    phase_ = resume_;
  }

  bool sample(Evidence& out) const {
    Lock lock(*this);
    if (!sampleValid_) return false;
    out = evidence_;
    return true;
  }
  bool mark(Mark kind, uint32_t goQ, uint32_t e, uint32_t now, Capture& out) {
    Lock lock(*this);
    const unsigned index = static_cast<unsigned>(kind);
    if (index >= 5 || phase_ != Phase::Aligned || !quiet(e, now) ||
        (route_ == Route::Reuse && (kind != Mark::Zero || !reuseEstablished_))) return false;
    if (!goQ) {
      if (kind != Mark::Zero || e != alignE_) return false;
    } else {
      if (!sampleValid_ || evidence_.goQ != goQ || evidence_.e != e ||
          evidence_.cellQ != cellQ_) return false;
      if (kind != Mark::Zero &&
          (static_cast<unsigned>(evidence_.budget.axis) != index / 2 ||
           evidence_.budget.direction != (index % 2 ? 1 : -1))) return false;
    }
    out = {read().position, e, goQ, cellQ_, true};
    marks_[index] = out;
    hasStage_ = false;
    return true;
  }

  bool stage(const P& p) {
    Lock lock(*this);
    Window work;
    if (phase_ != Phase::Aligned || fault_ != Fault::None || p.tool != tool_ ||
        p.wa != witness_.a || p.wb != witness_.b || !innerOf(p, work) ||
        !ceiling_.contains(outerOf(p)) || !work.contains(Point{p.zA, p.zB}) ||
        (hasActive_ && active_.id == p.id)) return false;
    if (route_ == Route::Teach) {
      for (const auto& point : marks_) if (!point.present) return false;
      if (p.aLo != marks_[0].position.a || p.aHi != marks_[1].position.a ||
          p.bLo != marks_[2].position.b || p.bHi != marks_[3].position.b) return false;
    } else if (reuseEstablished_) {
      if (!reuseWindow_.contains(outerOf(p)) || !outerOf(p).contains(reuseWindow_) ||
          p.gAneg != reuse_.gAneg || p.gApos != reuse_.gApos ||
          p.gBneg != reuse_.gBneg || p.gBpos != reuse_.gBpos ||
          p.id == reuse_.id || !marks_[4].present) return false;
    }
    if (marks_[4].present && (p.zA != marks_[4].position.a || p.zB != marks_[4].position.b)) return false;
    if (route_ == Route::Reuse && !reuseEstablished_) {
      reuse_ = p;
      reuseWindow_ = outerOf(p);
      reuseEstablished_ = true;
    }
    staged_ = p;
    stagedRead_ = false;
    hasStage_ = true;
    return true;
  }

  bool readCfg(bool active, P& out) {
    Lock lock(*this);
    if (active ? !hasActive_ : !hasStage_) return false;
    out = active ? active_ : staged_;
    if (active) activeRead_ = true;
    else stagedRead_ = true;
    return true;
  }
  bool apply(uint64_t id, uint32_t e, uint32_t now) {
    Lock lock(*this);
    Window work;
    if (phase_ != Phase::Aligned || !hasStage_ || !stagedRead_ || staged_.id != id ||
        !quiet(e, now, false) || !innerOf(staged_, work) || !work.contains(read().position)) return false;
    if (!switchWindow(outerOf(staged_), e, lock)) return false;
    active_ = staged_;
    hasStage_ = armValid_ = sampleValid_ = activeRead_ = false;
    hasActive_ = true;
    phase_ = Phase::Configured;
    return true;
  }
  // Disable plotting for explicit paper re-zero, retaining anchors and outer watch.
  bool editZero(uint32_t e, uint32_t now) {
    Lock lock(*this);
    if ((phase_ != Phase::Configured && phase_ != Phase::Ready) || !quiet(e, now)) return false;
    if (route_ == Route::Reuse) reuse_.id = active_.id;
    needsCell_ = true;
    marks_[4].present = false;
    sampleValid_ = false;
    phase_ = Phase::Aligned;
    return true;
  }
  bool enable(uint64_t id, uint32_t e, uint32_t now) {
    Lock lock(*this);
    Window work;
    if (phase_ != Phase::Configured || !hasActive_ || !activeRead_ || active_.id != id ||
        !quiet(e, now) || !innerOf(active_, work) || !work.contains(read().position)) return false;
    phase_ = Phase::Ready;
    return true;
  }

  bool beginRun(uint32_t e, Point expected, uint32_t now, const Window* drawing = nullptr) {
    pathValid_ = false;
    Lock lock(*this);
    const Snapshot s = read();
    if (phase_ != Phase::Ready || !quiet(e, now) || !s.valid ||
        s.position.a != expected.a || s.position.b != expected.b ||
        !window().contains(s.position) || !innerOf(active_, runWork_) ||
        (keats_ && !runWork_.contains(s.position))) return false;
    coast_[0] = coast_[1] = 0;
    if (drawing) {
      if (!runWork_.contains(*drawing) || !drawing->contains(s.position)) return false;
      runWork_ = *drawing;
    }
    if (keats_) {
      runLevels_ = io_.levels(io_.context);
      for (unsigned i = 0; i < 2; ++i) {
        runOffDelta_[i] = runRestDelta_[i] = 0;
        runTail_[i] = 0;
      }
    }
    runE_ = e;
    firstRunWrite_ = true;
    phase_ = Phase::Running;
    return true;
  }

  // Signed machine-direction PWM pair for one PID cycle. A blocked outward
  // request is clamped to zero. The controller retains tracking/timeout checks.
  bool runDrive(int32_t a, int32_t b) { return runDrive(a, b, epoch_); }
  bool runDrive(int32_t a, int32_t b, uint32_t controlEpoch) {
    Lock lock(*this);
    if (phase_ != Phase::Running || fault_ != Fault::None) {
      if (fault_ != Fault::None && phase_ != Phase::Fault) revokeLocked(Axis::A, lock);
      return false;
    }
    if (a < -80 || a > 80 || b < -50 || b > 50) {
      latch(Fault::Encoder);
      revokeLocked(Axis::A, lock);
      return false;
    }
    if (io_.pending(io_.context)) {
      lock.drain();
      if (fault_ != Fault::None) {
        revokeLocked(Axis::A, lock);
        return false;
      }
    }
    static Snapshot s;
    for (unsigned i = 0; i < 2; ++i) {
      const Axis axis = static_cast<Axis>(i);
      s = read();
      const int32_t pwm = i ? b : a;
      const int32_t direction = (pwm > 0) - (pwm < 0);
      const Range r = limits(runWork_, axis);
      const int32_t pos = value(s.position, axis);
      if (!s.valid || !window().contains(s.position)) {
        latch(s.valid ? Fault::Window : Fault::Encoder);
        revokeLocked(axis, lock);
        return false;
      }
      if (!direction || (direction > 0 ? pos >= r.hi : pos <= r.lo)) {
        if (directions_[i]) {
          stopAxis(axis);
          checkCoast();
          if (fault_ != Fault::None) {
            revokeLocked(axis, lock);
            return false;
          }
        }
        continue;
      }
      if (!keats_ && firstRunWrite_ && runE_ != s.e) {
        abortLocked(axis, lock);
        return false;
      }
      const uint8_t magnitude = uint8_t(direction * pwm);
      if (directions_[i] != direction) {
        if (directions_[i]) { stopAxis(axis); checkCoast(); }
        // Never reverse against residual motion or start from a stale PID sample.
        if (keats_ && ((runTail_[i] & RestEdge) || (coast_[i] && !(runTail_[i] & CanRestart)) ||
                       controlEpoch != s.e)) continue;
        if (!startLocked(axis, direction, magnitude, s.e, Phase::Running, lock)) return false;
        if (directions_[i]) firstRunWrite_ = false;
      } else {
        setEnable(axis, direction * magnitude);
      }
    }
    if (io_.pending(io_.context)) {
      // Let the ISR classify already-powered feedback before leaving the cycle.
      lock.drain();
      if (fault_ != Fault::None) {
        revokeLocked(Axis::A, lock);
        return false;
      }
    }
    lock.release();
    return fault_ == Fault::None;
  }
  bool finishRun(Snapshot* final = nullptr, uint32_t e = 0) {
    Lock lock(*this);
    if (phase_ != Phase::Running || fault_ != Fault::None) return false;
    if (final && (!quiet(e,0) || (keats_ && (coast_[0] || coast_[1] ||
        ((runTail_[0] | runTail_[1]) & RestEdge))))) return false;
    offLocked(Axis::A);
    if (final && !quiet(e,0)) return false;
    if (final) *final = read();
    phase_ = Phase::Ready;
    lock.release();
    return fault_ == Fault::None;
  }

  // STOP can retain the diagnostic coordinate anchors and never clears fault.
  void revoke(Fault reason = Fault::None, Axis first = Axis::A) {
    Lock lock(*this);
    pathValid_ = false;
    resetTrials();
    latch(reason);
    revokeLocked(first, lock);
  }

 private:
  class Lock {
   public:
    explicit Lock(const Guard& guard)
        : guard_(const_cast<Guard&>(guard)), previous_(guard_.maskCoast()) {}
    ~Lock() { release(); }
    bool nested() const { return previous_ != 0; }
    void release() {
      if (!held_) return;
      held_ = false;
      if (!nested()) guard_.checkCoast();
      guard_.io_.restore(guard_.io_.context, previous_);
      if (!nested()) guard_.completeCoast();
    }
    void unmask() {
      if (nested()) return;
      guard_.checkCoast();
      guard_.io_.drain(guard_.io_.context);
      guard_.completeCoast();
    }
    void remask() {
      if (nested()) return;
      guard_.maskCoast();
    }
    void drain() { unmask(); remask(); }
   private:
    Guard& guard_;
    uint32_t previous_;
    bool held_ = true;
  };

  static int32_t value(Point p, Axis axis) { return axis == Axis::A ? p.a : p.b; }
  static Range limits(Window w, Axis axis) { return axis == Axis::A ? w.a : w.b; }
  static Window outerOf(const P& p) { return {{p.aLo, p.aHi}, {p.bLo, p.bHi}}; }
  static bool innerOf(const P& p, Window& out) {
    if (p.gAneg <= 0 || p.gApos <= 0 || p.gBneg <= 0 || p.gBpos <= 0) return false;
    const int64_t alo = int64_t(p.aLo) + p.gAneg, ahi = int64_t(p.aHi) - p.gApos;
    const int64_t blo = int64_t(p.bLo) + p.gBneg, bhi = int64_t(p.bHi) - p.gBpos;
    if (alo > ahi || blo > bhi) return false;
    out = {{int32_t(alo), int32_t(ahi)}, {int32_t(blo), int32_t(bhi)}};
    return true;
  }
  static Range intersect(Range a, Range b) {
    return {a.lo > b.lo ? a.lo : b.lo, a.hi < b.hi ? a.hi : b.hi};
  }
  static Window intersect(Window a, Window b) { return {intersect(a.a, b.a), intersect(a.b, b.b)}; }
  static bool sumFits(Range u, Range l, Range i) {
    return u.lo <= u.hi && i.contains(int64_t(u.lo) + l.lo) && i.contains(int64_t(u.hi) + l.hi);
  }
  static bool reachable(Range u, Range l, int32_t w) {
    return l.contains(int64_t(w) - u.lo) && l.contains(int64_t(w) - u.hi);
  }
  static bool small(Window w, Point p) {
    return int64_t(p.a) - w.a.lo <= 8 && int64_t(w.a.hi) - p.a <= 8 &&
           int64_t(p.b) - w.b.lo <= 18 && int64_t(w.b.hi) - p.b <= 18;
  }

  Snapshot read() const {
    const Fault fault = fault_;
    Snapshot s{rawA_, rawB_, epoch_, edgeA_, edgeB_, changed_, {}, false, aligned_,
               int16_t(keats_ ? pwm_[0] : -pwm_[0]), pwm_[1], fault == Fault::None ? phase_ : Phase::Fault, fault};
    if (keats_) s.valid = bootPosition(s.rawA-localA_,s.rawB-localB_,s.position);
    else if (aligned_) s.valid = toMachine(witness_, s.rawA, s.rawB, anchorA_, anchorB_, s.position);
    else if (watch_) s.valid = toMachine({0, 0}, s.rawA, s.rawB, localA_, localB_, s.position);
    return s;
  }
  Window& window() { return windows_[windowSelect_ & 1u]; }
  const Window& window() const { return windows_[windowSelect_ & 1u]; }

  bool switchWindow(const Window& next, uint32_t e, Lock& lock) {
    if (lock.nested()) return false;
    const uint32_t slot = windowSelect_ & 1u;
    const uint8_t levels = io_.levels(io_.context);
    windows_[slot ^ 1u] = next;
    windowSelect_ = slot | 2u;
    const bool pending = io_.pending(io_.context);
    lock.drain();
    const bool still = !pending && epoch_ == e && io_.levels(io_.context) == levels &&
                       !io_.pending(io_.context);
    // Keep the old slot selected while delivering IRQs missed by the scan.
    // An ISR cancels the reservation, even when a pair restores the pin levels.
    lock.unmask();
    uint32_t expected = slot | 2u;
    const bool committed = still && fault_ == Fault::None &&
        __atomic_compare_exchange_n(&windowSelect_, &expected, slot ^ 1u, false,
                                    __ATOMIC_SEQ_CST, __ATOMIC_SEQ_CST);
    lock.remask();
    if (!committed) {
      windowSelect_ = slot;
      // One IRQ can represent multiple masked transitions, even with unchanged levels.
      if (!keats_) latch(Fault::Window);
    }
    if (fault_ != Fault::None) {
      revokeLocked(Axis::A, lock);
      return false;
    }
    return committed;
  }

  bool quiet(uint32_t e, uint32_t now, bool checkPending = true) const {
    return fault_ == Fault::None && e == epoch_ && (keats_ || now - changed_ >= 300) &&
           !directions_[0] && !directions_[1] && (!checkPending || !io_.pending(io_.context));
  }
  bool jogPhase() const { return phase_ == Phase::Local || phase_ == Phase::Aligned; }
  bool fits(const Budget& b, Point p, uint8_t site, int32_t proof=0, uint32_t q=0) const {
    const bool a = b.axis == Axis::A;
    if ((!a && b.axis != Axis::B) || (b.direction != -1 && b.direction != 1) ||
        !b.pwm || b.pwm > site || b.pwm > (a ? 80 : 50) ||
        !b.ms || b.step <= 0 || (keats_ ? !jogPreset(b) : (b.ms > (a ? 35u : 45u) || b.step > (a ? 2 : 6))) ||
        b.reserve < (a ? 3 : 4) || !window().contains(p)) return false;
    const Range r = limits(window(), b.axis);
    const int32_t x = value(p, b.axis);
    const int64_t clearance = b.direction > 0 ? int64_t(r.hi) - x : int64_t(x) - r.lo;
    int32_t required = b.step + b.reserve;
    if (keats_) {
      const unsigned side = unsigned(b.axis)*2 + (b.direction > 0);
      const bool near = protectedPosition(p);
      if (!retreatFits(b,p) || (!a && b.step == 1 && !near)) return false;
      const bool trial = longJog(b) && longPass_[side] < 2;
      int32_t floor = a ? ACoastLimit + CoastMargin : 12;
      if (!a && longJog(b)) floor = BLongCoastLimit + CoastMargin;
      required = b.step + (b.reserve > floor ? b.reserve : floor) + (trial ? (a ? ALongTrialExtra : 12) : 0);
      if (proof == -2) {
        if (near || trial || !segmentQ_ || q != segmentQ_+1 || pathEpoch_ != epoch_ ||
            budget_.axis != b.axis || budget_.direction != b.direction || budget_.step != b.step ||
            b.direction*(segmentEnd_-x) < required) return false;
      } else if (proof == -1) {
        if (!pathValid_ || pathEpoch_ != epoch_ || budget_.axis != b.axis ||
            (b.direction > 0 ? pathHi_-x : x-pathLo_) < required) return false;
      } else if (proof > 0) {
        if (proof < required || proof > (a ? KeatsASpan : KeatsBSpan) || proof > clearance) return false;
      } else if (proof) return false;
      const unsigned axis = unsigned(b.axis);
      const int32_t span = axis ? KeatsBSpan : KeatsASpan;
      const int32_t remaining = b.direction > 0 ? low_[axis]+span-x : x-(high_[axis]-span);
      if (remaining < required) return false;
    }
    return clearance >= required;
  }

  bool protectedPosition(Point p) const {
    for (unsigned side=0;side<4;++side) {
      if (!known(side)) continue;
      Axis axis = Axis(side/2);
      const Range r = limits(window(),axis);
      const int direction = side%2 ? 1 : -1;
      const int32_t x = value(p,axis);
      if ((direction > 0 ? r.hi-x : x-r.lo) < reserve(axis,direction)) return true;
    }
    return false;
  }
  bool retreatFits(const Budget& b, Point p) const {
    bool near = false, inward = false;
    for (unsigned i=0; i<4; ++i) {
      if (!(known_ & (1u << i))) continue;
      const Axis axis = Axis(i/2);
      const int toward = (i & 1) ? 1 : -1;
      const Range r = limits(window(),axis);
      if (toward < 0 && (known_ & (1u << (i+1))) &&
          int64_t(r.hi)-r.lo <= int64_t(reserve(axis,-1))+reserve(axis,1)) return false;
      const int32_t x = value(p,axis);
      const int32_t clearance = toward > 0 ? r.hi-x : x-r.lo;
      if (clearance >= reserve(axis,toward)) continue;
      near = true;
      if (b.axis == axis && b.direction == -toward) inward = true;
    }
    return !near || (inward && inwardPulse(b));
  }

  void clampOutward() {
    const Point position = read().position;
    for (unsigned i = 0; i < 2; ++i) {
      const Axis axis = static_cast<Axis>(i);
      const Range r = limits(runWork_, axis);
      const int32_t pos = value(position, axis);
      if ((directions_[i] > 0 && pos >= r.hi) || (directions_[i] < 0 && pos <= r.lo)) stopAxis(axis);
    }
  }
  uint8_t runCoastBudget(unsigned i, bool positive) const {
    const int32_t guard = i ? (positive ? active_.gBpos : active_.gBneg)
                            : (positive ? active_.gApos : active_.gAneg);
    const int32_t cap = i ? BLongCoastLimit : ACoastLimit;
    return uint8_t(guard-CoastMargin < cap ? guard-CoastMargin : cap);
  }
  [[gnu::always_inline]] inline void stoppedEdge(unsigned index, int32_t step) {
    const int32_t coast = coast_[index];
    if (keats_) {
      const uint32_t nowUs = io_.micros(io_.context);
      // A single uninterrupted EN-low interval has one displacement budget,
      // including the early tail. Time and motion of the peer cannot renew it.
      const int delta = runOffDelta_[index] + step;
      if ((delta < 0 ? -delta : delta) > runCoastBudget(index, delta > 0)) {
        latch(Fault::Coast);
        return;
      }
      runOffDelta_[index] = int8_t(delta);
      runLastEdgeUs_[index] = nowUs;
      if (!coast || nowUs-runOffUs_[index] >= RunTailUs) {
        const int drift = runRestDelta_[index] + step;
        if (drift < -RestCounts || drift > RestCounts) latch(Fault::Coast);
        else {
          runRestDelta_[index] = int8_t(drift);
          runTail_[index] |= RestEdge;
        }
        return;
      }
      // Early inertial travel still consumes a gross forward allowance and
      // permits one springback while the bridge is off.
      if (coast == step) {
        if (!runForwardLeft_[index]) latch(Fault::Coast);
        else --runForwardLeft_[index];
      } else if (runTail_[index] & ReboundTail) latch(Fault::Coast);
      else runTail_[index] |= ReboundTail;
      return;
    }
    if (!coast) latch(Fault::PrestartMotion);
    else if ((coast > 0) != (step > 0)) latch(Fault::Reverse);
    else if (coast != step) latch(Fault::Coast);
    else coast_[index] = 2 * step;
  }
  // Only an unused allowance needs a handoff. A consumed allowance still
  // rejects every subsequent A edge through stoppedEdge.
  uint8_t availableCoast() const {
    if (keats_) return 0;  // RUN uses decoded counts, not frozen quadrature levels.
    uint8_t axes = 0;
    if (!directions_[0] && (coast_[0] == 1 || coast_[0] == -1)) axes |= 1;
    if (!directions_[1] && (coast_[1] == 1 || coast_[1] == -1)) axes |= 2;
    return axes;
  }
  [[gnu::noinline]] uint32_t maskCoast() {
    const uint8_t axes = availableCoast() & ~coastProtected_;
    // Sample before masking to cover changes from the start of the window.
    // Any ISR delivered before the mask may have used up its allowance.
    const uint8_t levels = axes ? io_.levels(io_.context) : 0;
    const uint32_t old = io_.mask(io_.context);
    if (axes) protectCoastAxes(axes & availableCoast(), levels);
    return old;
  }
  void protectCoastAxes(uint8_t axes, uint8_t levels) {
    axes &= ~coastProtected_;
    if (!axes) return;
    const uint8_t pins = ((axes & 1) ? 3 : 0) | ((axes & 2) ? 12 : 0);
    coastLevels_ = (coastLevels_ & ~pins) | (levels & pins);
    coastProtected_ |= axes;
  }
  [[gnu::noinline]] void checkCoast() {
    const uint8_t axes = coastProtected_;
    if (!axes || fault_ != Fault::None) return;
    const uint8_t pins = ((axes & 1) ? 3 : 0) | ((axes & 2) ? 12 : 0);
    const uint8_t changed = (io_.levels(io_.context) ^ coastLevels_) & pins;
    if ((io_.pending(io_.context) & axes) || changed) latch(Fault::PrestartMotion);
  }
  [[gnu::noinline]] void completeCoast() {
    if (!coastProtected_) return;
    // IRQs are enabled, with protection still in force. A request present
    // before restoration either runs the protected ISR or remains pending.
    // The post-restore scan catches the latter, even with restored GPIO.
    checkCoast();
    if (fault_ != Fault::None) {
      const uint32_t old = io_.mask(io_.context);
      offLocked(Axis::A);
      io_.restore(io_.context, old);
      coastProtected_ = 0;
      return;
    }
    // Open the allowance only after both the masked and unmasked checks.
    // Ordinary priority-related delivery latency remains a hardware limit.
    coastProtected_ = 0;
  }
  void stopAxis(Axis a) {
    const unsigned index = unsigned(a);
    if (keats_) {
      runForwardLeft_[index] = runCoastBudget(index, directions_[index] > 0);
      runOffDelta_[index] = runRestDelta_[index] = 0;
      runOffUs_[index] = io_.micros(io_.context);
      runLastEdgeUs_[index] = runOffUs_[index];
    } else protectCoastAxes(1u << index, io_.levels(io_.context));
    coast_[index] = directions_[index];
    disableAxis(a);
    io_.direction(io_.context, a, 0);
    directions_[index] = 0;
  }
  void setEnable(Axis axis, int32_t pwm) {
    io_.enable(io_.context, axis, uint8_t(pwm < 0 ? -pwm : pwm));
    pwm_[unsigned(axis)] = int16_t(pwm);
  }
  void disableAxis(Axis axis) {
    if (io_.disable) io_.disable(io_.context,axis);
    else io_.enable(io_.context,axis,0);
    pwm_[unsigned(axis)] = 0;
  }
  [[gnu::noinline]] void offLocked(Axis first) {
    disableAxis(first);
    disableAxis(first == Axis::A ? Axis::B : Axis::A);
    io_.direction(io_.context, Axis::A, 0);
    io_.direction(io_.context, Axis::B, 0);
    directions_[0] = directions_[1] = 0;
    coast_[0] = coast_[1] = 0;
  }
  void latch(Fault reason) {
    if (reason == Fault::None) return;
    Fault expected = Fault::None;
    if (!__atomic_compare_exchange_n(&fault_, &expected, reason, false,
                                     __ATOMIC_RELAXED, __ATOMIC_RELAXED) &&
        keats_ && expected == Fault::NoFeedback && reason != Fault::NoFeedback) {
      // A subsequent hard fault must survive software recovery.
      __atomic_compare_exchange_n(&fault_, &expected, reason, false,
                                  __ATOMIC_RELAXED, __ATOMIC_RELAXED);
    }
  }
  void resetTrials() {
    segmentQ_ = 0;
    for (unsigned i=0;i<4;++i) longPass_[i] = 0;
  }
  void revokeLocked(Axis first, Lock& lock) {
    resetTrials();
    offLocked(first);
    armValid_ = hasStage_ = hasActive_ = false;
    if (phase_ == Phase::Pulse || phase_ == Phase::Settling ||
        (phase_ == Phase::Starting && resume_ != Phase::Running)) {
      evidence_.stable = false;
      sampleValid_ = evidence_.goQ != 0;
    }
    // Retain the last outer watch through coast; a new OPEN replaces it.
    phase_ = fault_ == Fault::None ? (keats_ ? Phase::Local : Phase::Locked) : Phase::Fault;
    lock.release();
    if (io_.revoked) io_.revoked(io_.context, fault_);
  }
  void abortLocked(Axis first, Lock& lock) {
    latch(Fault::PrestartMotion);
    revokeLocked(first, lock);
  }
  bool startLocked(Axis axis, int32_t dir, uint8_t pwm, uint32_t e, Phase next, Lock& lock) {
    if (lock.nested() || fault_ != Fault::None) {
      abortLocked(axis, lock);
      return false;
    }
    const bool run = next == Phase::Running;
    if (keats_ && run) {
      // A RUN grant is feedback control. Drain pending feedback with EN low
      // and let the next PID tick re-evaluate if the sample changed.
      io_.direction(io_.context, axis, dir);
      constexpr uint8_t countedPins = 1u | 4u;  // D2 and D3
      if (io_.pending(io_.context) || ((io_.levels(io_.context) ^ runLevels_) & countedPins) ||
          epoch_ != e) {
        io_.direction(io_.context, axis, 0);
        lock.drain();
        return fault_ == Fault::None;
      }
      const unsigned i = unsigned(axis);
      coast_[i] = 0;
      runTail_[i] = 0;
      directions_[i] = dir;
      setEnable(axis, dir * pwm);
      io_.barrier(io_.context);
      lock.drain();
      return fault_ == Fault::None;
    }
    if (run) resume_ = Phase::Running;
    const uint8_t guarded = run ? uint8_t((1u << unsigned(axis)) |
        ((!directions_[0] && !coast_[0]) ? 1 : 0) |
        ((!directions_[1] && !coast_[1]) ? 2 : 0)) : 3;
    const uint8_t levelMask = ((guarded & 1) ? 3 : 0) | ((guarded & 2) ? 12 : 0);
    const uint8_t levels = io_.levels(io_.context) & levelMask;
    startAxis_ = axis;
    phase_ = Phase::Starting;
    io_.direction(io_.context, axis, dir);
    pulseUs_ = io_.micros(io_.context);
    const uint8_t timestampPending = io_.pending(io_.context);
    const uint8_t beforeLevels = io_.levels(io_.context) & levelMask;
    const uint8_t beforePending = io_.pending(io_.context);
    if (((timestampPending | beforePending) & guarded) || beforeLevels != levels || e != epoch_) {
      lock.drain();
      abortLocked(axis, lock);
      return false;
    }
    if (timestampPending || beforePending) {
      // Authorized feedback is allowed, but classify queued edges before
      // energizing the new axis so a reverse or window fault prevents the write.
      lock.drain();
      if (fault_ != Fault::None) {
        abortLocked(axis, lock);
        return false;
      }
    }
    setEnable(axis, dir * pwm);
    io_.barrier(io_.context);
    const uint8_t afterLevels = io_.levels(io_.context) & levelMask;
    const uint8_t afterPending = io_.pending(io_.context);
    if (afterLevels != levels || (afterPending & guarded)) {
      lock.drain();
      abortLocked(axis, lock);
      return false;
    }
    lock.drain();
    if (fault_ != Fault::None || (io_.pending(io_.context) & guarded) ||
        (io_.levels(io_.context) & levelMask) != levels) {
      lock.drain();
      abortLocked(axis, lock);
      return false;
    }
    // A scan can miss an IRQ latched in a slot it already read. Deliver
    // it while Starting and leave IRQs enabled through the phase commit.
    lock.unmask();
    if (fault_ == Fault::None) {
      directions_[static_cast<unsigned>(axis)] = dir;
      phase_ = next;
    }
    lock.remask();
    if (fault_ != Fault::None || phase_ == Phase::Starting) {
      abortLocked(axis, lock);
      return false;
    }
    return true;
  }

  IO io_;
  bool keats_ = false;
  uint8_t known_ = 0;
  volatile int32_t low_[2]{}, high_[2]{};
  volatile int32_t overshoot_[4]{};
  int32_t siteReserve_[4]{};
  volatile int16_t pwm_[2]{};
  volatile uint32_t rawA_ = 0, rawB_ = 0, epoch_ = 0, edgeA_ = 0, edgeB_ = 0, changed_;
  volatile Phase phase_ = Phase::Locked;
  volatile Fault fault_ = Fault::None;
  bool aligned_ = false, watch_ = false;
  uint32_t localA_ = 0, localB_ = 0, anchorA_ = 0, anchorB_ = 0, alignE_ = 0, cellQ_ = 0;
  Point witness_{};
  Window uncertainty_{}, ceiling_{}, reuseWindow_{}, windows_[2]{};
  alignas(4) volatile uint32_t windowSelect_ = 0;
  Route route_ = Route::Teach;
  Tool tool_ = Tool::Bare;
  Phase resume_ = Phase::Local;
  Axis startAxis_ = Axis::A;
  Capture marks_[5]{};
  Budget budget_{};
  Evidence evidence_{};
  volatile bool stepHit_ = false, pulseFeedback_ = false, observeFault_ = false;
  uint32_t cutUs_ = 0;
  int32_t windowEnd_ = 0, windowPeak_ = 0;
  const char* diagnosticCut_ = "FAULT";
  bool pathValid_ = false;
  int32_t pathLo_ = 0, pathHi_ = 0;
  uint32_t pathEpoch_ = 0, segmentQ_ = 0;
  int32_t segmentEnd_ = 0;
  uint8_t longPass_[4]{};
  volatile uint32_t progressUs_ = 0;
  uint32_t pulseDurationUs_ = 0;
  bool armValid_ = false, sampleValid_ = false;
  uint32_t armE_ = 0, armQ_ = 0, armedMs_ = 0, pulseUs_ = 0, offMs_ = 0, runE_ = 0;
  int32_t directions_[2]{};
  static constexpr int RestCounts = 3;
  volatile int8_t runOffDelta_[2]{}, runRestDelta_[2]{};
  volatile uint32_t runLastEdgeUs_[2]{};
  static constexpr uint32_t RunRestartUs = 50000u, RunTailUs = 150000u;
  enum : uint8_t { ReboundTail = 1, CanRestart = 2, RestEdge = 4 };
  volatile uint32_t runOffUs_[2]{};
  Window runWork_{};
  volatile uint8_t runTail_[2]{}, runLevels_{}, runForwardLeft_[2]{};
  volatile int8_t coast_[2]{};
  volatile uint8_t coastProtected_ = 0;
  uint8_t coastLevels_ = 0;
  bool firstRunWrite_ = false, reuseEstablished_ = false, needsCell_ = false;
  P staged_{}, active_{}, reuse_{};
  bool hasStage_ = false, hasActive_ = false, stagedRead_ = false, activeRead_ = false;
};
} // namespace s2travel
