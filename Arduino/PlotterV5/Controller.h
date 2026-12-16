// UNO R3. Keep the entire queue in 720 bytes, constants in flash.
#include <Arduino.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>

const byte enc[] = {2,3}, phaseB[] = {10,11}, in1[] = {4,7}, en[] = {6,9};
volatile uint32_t raw[2], epoch;
uint32_t pos[2], anchor[2], e, gen, seq, lastQ, job, op, sampleAt, startAt, pingAt;
char boot[33] = "00000000000000000000000000000001", id[17], line[256];
int16_t lo[2], hi[2], pwm[2];
struct Point { int16_t target[2]; uint16_t duration; }; // 0.05 deg, high bit = checkpoint
Point plan[120];
byte used, expected, indexRun, mask, axis, stepCounts;
bool running, jogging, settling, online;
uint32_t jogStart, offAt, jogMs, marks[4], uploadStart[2];
int signJog, trip;
float fromDeg[2], target[2], integral[2], previous[2];
uint32_t tickAt, quietAt;
uint32_t lastPosA, stuckAtA, kickUntilA;
void resetKickA(uint32_t now) {
  lastPosA=pos[0]; stuckAtA=now; kickUntilA=0;
}

void edge(byte i) {
  raw[i] += digitalRead(enc[i]) != digitalRead(phaseB[i]) ? 1 : -1;
  ++epoch;
}
void edgeA() { edge(0); }
void edgeB() { edge(1); }
void snapshot() {
  noInterrupts();
  pos[0]=raw[0]; pos[1]=raw[1]; e=epoch;
  interrupts();
}
int32_t relative(byte i) { return int32_t(pos[i]-anchor[i]); }
float angleNow(byte i) { return relative(i)*(i ? 360.0f/1494 : 2.0f); }
void drive(byte i, int power) {
  if (power == pwm[i]) return;
  analogWrite(en[i],0);
  digitalWrite(in1[i],power<0);
  digitalWrite(in1[i]+1,power>0);
  analogWrite(en[i],abs(power));
  pwm[i]=power;
}
void halt() {
  drive(0,0); drive(1,0);
  lastPosA=stuckAtA=kickUntilA=0;
  running=jogging=settling=false;
  used=expected=0;
  job=op=0;
}
template<class T> void field(T x) { Serial.write(','); Serial.print(x); }
void context() { field(boot); field(gen); }
void coordinates() { field(e); field(pos[0]); field(pos[1]); }
void state() {
  sampleAt=millis();
  Serial.print(F("STATE")); context(); field(++seq); field(sampleAt);
  field(running ? F("RUN") : jogging ? F("JOG") : id[0] ? F("READY") : F("IDLE"));
  coordinates();
  if (running) { field(lroundf(target[0]*1000)); field(lroundf(target[1]*1000)); }
  else Serial.print(F(",-,-"));
  for(byte i=0;i<2;++i) field(lroundf(angleNow(i)*1000));
  field(pwm[0]); field(pwm[1]); field(running ? job : 0UL); field(op);
  if(running) field(indexRun); else field('-');
  field(id[0] ? id : "-"); field(mask); Serial.println(F(",-"));
}
void ack(const char* cmd, uint32_t q) {
  Serial.print(F("OK")); field(cmd); context(); field(q);
}
void reject(const char* cmd,uint32_t q,const __FlashStringHelper* reason) {
  Serial.print(F("ERR")); context(); field(q); field(cmd); field(reason); Serial.println();
}
void stopSession() {
  halt(); ++gen; lastQ=mask=0; id[0]=0;
  Serial.print(F("OK,STOP")); context(); Serial.println(F(",IDLE")); state();
}
void endRun(bool success) {
  drive(0,0); drive(1,0);
  if(success) {
    state(); Serial.print(F("DONE")); context(); field(op); field(job); field(seq); field(sampleAt);
    Serial.println();
  } else reject("RUN",op,millis()-pingAt>900 ? F("HEARTBEAT") : F("TRACKING"));
  halt(); state();
}
void updateMotion() {
  uint32_t now=millis();
  if(jogging) {
    int32_t delta=int32_t(pos[axis]-jogStart)*signJog;
    if(!settling && (delta>=stepCounts || now-startAt>=jogMs ||
        (id[0] && (signJog>0 ? relative(axis)>=hi[axis] : relative(axis)<=lo[axis])))) {
      drive(axis,0); settling=true; offAt=now; trip=delta;
    }
    if(settling && now-offAt>=35) {
      ack("JOG",op); coordinates(); field(trip); field(trip);
      field(delta>trip ? delta : trip); field(delta); field((offAt-startAt)*1000UL);
      field(trip>=stepCounts ? F("STEP") : F("TIMER")); Serial.println();
      halt(); state();
    }
    return;
  }
  if(!running || now-tickAt<5) return;
  float dt=(now-tickAt)*.001f; tickAt=now;
  Point &p=plan[indexRun];
  uint16_t duration=p.duration & 0x7fff;
  uint32_t elapsed=now-startAt;
  if(now-pingAt>900 || elapsed>duration+4000UL) { endRun(false); return; }
  float fraction=elapsed>=duration ? 1 : float(elapsed)/duration;
  for(byte i=0;i<2;++i) {
    target[i]=fromDeg[i]+fraction*(p.target[i]*.05f-fromDeg[i]);
    float y=angleNow(i), error=target[i]-y;
    float velocity=(y-previous[i])/dt; previous[i]=y;
    int power=0;
    if(fabsf(error)>(i ? .6f : 2.10f)) {
      integral[i]+=dt*error*(i ? .25f : .2f);
      integral[i]=constrain(integral[i],-10,10);
      float u=(i ? 7.f : 6.5f)*error+integral[i]-(i ? .02f : .08f)*velocity;
      int magnitude=int(fabsf(u));
      magnitude=i ? constrain(magnitude,60,85) : constrain(magnitude,78,95);
      if(error*u>0) power=error>0 ? magnitude : -magnitude;
    } else integral[i]=0;
    if((power>0 && relative(i)>=hi[i]) || (power<0 && relative(i)<=lo[i])) power=0;
    if(i==0) {
      if(!power || pos[0]!=lastPosA) resetKickA(now);
      else {
        // Signed differences handle the future cooldown across millis rollover.
        if(int32_t(now-stuckAtA)>=60) {
          kickUntilA=now+25; stuckAtA=now+80;
        }
        if(int32_t(now-stuckAtA)<0 && int32_t(kickUntilA-now)>0)
          power=power>0 ? 135 : -135;
      }
    }
    drive(i,power);
    if(power || fabsf(error)>(i ? .6f : 2.10f)) quietAt=now;
  }
  if(elapsed<duration || ((p.duration&0x8000) && now-quietAt<100)) return;
  if(indexRun+1==used) { endRun(true); return; }
  ++indexRun; startAt=quietAt=now;
  for(byte i=0;i<2;++i) fromDeg[i]=target[i];
}

uint32_t num(const char* s) { return strtoul(s,nullptr,10); }
void command() {
  if(!strcmp(line,"STOP") || !strcmp(line,"!")) { stopSession(); return; }
  if(!strcmp(line,"RELEASE")) {
    if(jogging && !settling) {
      drive(axis,0); settling=true; offAt=millis();
      trip=int32_t(pos[axis]-jogStart)*signJog;
    }
    return;
  }
  if(!strcmp(line,"HELLO")) {
    online=true;
    Serial.print(F("HELLO,5,120,KEATS2V5CENTER,00000000000000000000000000000003,"));
    Serial.println(boot); state(); return;
  }
  char* f[26]; byte n=0;
  for(char* token=strtok(line,",");token;token=strtok(nullptr,",")) {
    if(n==26) return;
    f[n++]=token;
  }
  if(n<4 || !gen || strcmp(f[1],boot) || num(f[2])!=gen) return;
  const char* cmd=f[0]; uint32_t q=num(f[3]);
  if(!strcmp(cmd,"PING")) {
    if(running && n==5 && seq-num(f[4])<8) pingAt=millis();
    return;
  }
  if(q<=lastQ || running || jogging) return;
  lastQ=q;
  if(n<5) return;
  bool atOrigin=id[0] && relative(0)>=-1 && relative(0)<=1 && relative(1)>=-2 && relative(1)<=2;
  if(strcmp(cmd,"ADD") && strcmp(cmd,"RUN") && strcmp(cmd,"CFG") &&
     !(atOrigin && !strcmp(cmd,"CLEAR")) && num(f[4])!=e)
    return reject(cmd,q,F("STALE"));
  if(!strcmp(cmd,"JOG") && n==10) {
    axis=!strcmp(f[5],"B"); signJog=atoi(f[6]);
    jogMs=num(f[8]); stepCounts=atoi(f[9]);
    uint32_t power=num(f[7]);
    if(abs(signJog)!=1 || (power!=(axis?75U:95U) && power!=(axis?85U:105U)) || !jogMs || jogMs>120 ||
       !stepCounts || stepCounts>(axis?20:10)) return reject(cmd,q,F("ARG"));
    int32_t dest=relative(axis)+signJog*stepCounts;
    if(id[0] && ((signJog>0 && dest>hi[axis]) || (signJog<0 && dest<lo[axis])))
      return reject(cmd,q,F("LIMIT"));
    halt(); op=q; jogging=true; jogStart=pos[axis]; startAt=millis();
    drive(axis,signJog*int(power)); return;
  }
  if(!strcmp(cmd,"CALBEGIN") && n==5) {
    halt(); id[0]=mask=0; ack(cmd,q); coordinates(); field(seq);
  } else if(!strcmp(cmd,"MARK") && n==6) {
    const char* names[]={"AMIN","AMAX","BMIN","BMAX"};
    byte k=0; while(k<4 && strcmp(f[5],names[k])) ++k;
    if(k==4) return reject(cmd,q,F("ARG"));
    marks[k]=pos[k/2];
    mask|=1<<k; ack(cmd,q); field(f[5]); coordinates(); field(mask);
  } else if(!strcmp(cmd,"CFG") && n==26) {
    bool taught=!strcmp(f[5],"NEW");
    bool center=!strcmp(f[5],"CENTER");
    if(center && (num(f[4])!=e || id[0] || mask)) return reject(cmd,q,F("STALE"));
    if(strlen(f[6])!=16 || (taught ? mask!=15 : !center && strcmp(f[5],"REUSE")!=0) ||
       atoi(f[20]) || atoi(f[21])) return reject(cmd,q,F("CONFIG"));
    uint32_t origin[2];
    int high[2];
    for(byte i=0;i<2;++i) {
      byte k=2*i;
      origin[i]=num(f[7+i]);
      high[i]=atoi(f[17+k]);
      int32_t here=int32_t(pos[i]-origin[i]);
      int tolerance=i+1;
      if(atoi(f[16+k]) || atoi(f[22+k]) || atoi(f[23+k]) ||
         high[i]<=0 || high[i]>(i ? 700 : 438) ||
         (taught && (origin[i]!=marks[k] || marks[k+1]-origin[i]!=uint32_t(high[i]))))
        return reject(cmd,q,F("CONFIG"));
      if(center) {
        // Same integer convention as the host, including an odd B span.
        if(here!=(i ? high[i]/2 : 0)) return reject(cmd,q,F("STALE"));
      } else if(here < -tolerance || here > (taught ? high[i] : 0)+tolerance)
        return reject(cmd,q,F("STALE"));
    }
    halt(); mask=0; strcpy(id,f[6]);
    for(byte i=0;i<2;++i) { anchor[i]=origin[i]; lo[i]=0; hi[i]=high[i]; }
    ack(cmd,q); for(byte i=6;i<26;++i) field(f[i]);
  } else if(!strcmp(cmd,"CLEAR") && n==7 && id[0] && !strcmp(f[5],id)) {
    if(!num(f[6]) || num(f[6])>120) return reject(cmd,q,F("QUEUE"));
    halt(); uploadStart[0]=pos[0]; uploadStart[1]=pos[1]; job=q; expected=num(f[6]); ack(cmd,q); field(job); field(expected);
  } else if(!strcmp(cmd,"ADD") && n==10 && num(f[4])==job && num(f[5])==used && used<expected) {
    Point &p=plan[used];
    for(byte i=0;i<2;++i) {
      long mdeg=atol(f[6+i]);
      float counts=mdeg*(i ? 1494.f : 180.f)/360000.f;
      if(mdeg<0 || counts>hi[i]+.001f)
        return reject(cmd,q,F("LIMIT"));
      p.target[i]=lroundf(mdeg/50.f);
    }
    if(num(f[8])<5 || num(f[8])>10000 || (used+1==expected && !atoi(f[9]))) return reject(cmd,q,F("ARG"));
    p.duration=num(f[8]) | (atoi(f[9]) ? 0x8000 : 0);
    ack(cmd,q); field(job); field(used++); Serial.println(); return;
  } else if(!strcmp(cmd,"RUN") && n==8 && id[0] && !strcmp(f[7],id) &&
            job==num(f[4]) && used && used==expected && used==num(f[5])) {
    for(byte i=0;i<2;++i) {
      int tolerance=i+1;
      int32_t drift=int32_t(pos[i]-uploadStart[i]);
      if(drift < -tolerance || drift > tolerance || relative(i) < -tolerance || relative(i)>hi[i]+tolerance)
        return reject(cmd,q,F("STALE"));
    }
    running=true; op=q; indexRun=0;
    for(byte i=0;i<2;++i) {
      fromDeg[i]=previous[i]=target[i]=angleNow(i); integral[i]=0;
    }
    startAt=pingAt=tickAt=quietAt=millis(); resetKickA(startAt);
    ack(cmd,q); field(job);
  } else return reject(cmd,q,F("ARG"));
  Serial.println(); state();
}

void setup() {
  for(byte i=0;i<2;++i) {
    pinMode(in1[i],OUTPUT); pinMode(in1[i]+1,OUTPUT); pinMode(en[i],OUTPUT);
    analogWrite(en[i],0); pinMode(enc[i],INPUT_PULLUP); pinMode(phaseB[i],INPUT_PULLUP);
  }
  attachInterrupt(digitalPinToInterrupt(2),edgeA,CHANGE);
  attachInterrupt(digitalPinToInterrupt(3),edgeB,CHANGE);
  Serial.begin(115200);
}
void loop() {
  static uint16_t length=0;
  snapshot(); updateMotion();
  while(Serial.available()) {
    char c=Serial.read();
    if(c=='\n') {
      if(length<sizeof(line)) { line[length]=0; snapshot(); command(); }
      length=0; break;
    }
    if(c!='\r' && length<sizeof(line)) line[length++]=c;
  }
  if(online && !jogging && millis()-sampleAt>=50) state();
}
