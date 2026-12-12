#include <cstdlib>
#include <algorithm>
#include <cstdint>
using std::min;
using std::max;
static int *topo,*cars,*scratch,*work,*stats,*events;
static int watchSource,watchTarget;
static int sections,fleet,routeBase,adjBase,offersBase,activeBase,activeCount;
static int atomicAdd(int& value,int n){int old=value;value+=n;return old;}
static int atomicExchange(int& value,int n){int old=value;value=n;return old;}
static void atomicOr(int& value,int n){value|=n;}
static void atomicMin(int& value,int n){value=min(value,n);}
#include "tick.inc"
extern "C" void setup(int *h,int *a,int *b,int *c,int *d,int *e,int *f) {
    sections=h[0];fleet=h[1];routeBase=h[2];adjBase=h[3];offersBase=h[4];activeBase=h[5];activeCount=h[6];watchSource=h[7];watchTarget=h[8];
    topo=a;cars=b;scratch=c;work=d;stats=e;events=f;
}
extern "C" void stage(int pass,int count,int tick){
    for(int i=0;i<count;i++)invocation(pass,i,stats[19]);

}
