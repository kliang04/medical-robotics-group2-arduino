#include "Controller.h"
#include <sstream>
int main(){
  setup();
  std::string s;
  while(std::getline(std::cin,s)){
    if(s.rfind("SIM ",0)==0){
      std::istringstream a(s.substr(4));
      int ms,x=0,y=0,follow=0;
      a>>ms>>x>>y>>follow;
      raw[0]+=x;raw[1]+=y;epoch+=abs(x)+abs(y);
      while(ms-->0){
        ++ticks;
        if(follow && ticks%5==0) for(int i=0;i<2;i++) if(pwm[i]){
          raw[i]+=pwm[i]>0?1:-1; ++epoch;
        }
        loop();
      }
    } else {Serial.input=s+"\n"; loop();}
    std::cout<<"END "<<pwm[0]<<" "<<pwm[1]<<std::endl;
  }
}
