layout(local_size_x=32) in;
layout(std430,binding=0)readonly buffer Cases{int cases[];};
layout(std430,binding=1)writeonly buffer Frames{int frames[];};
uniform int ticks;
uniform int count;
int x[14],y[3];
// ZONE
void main(){
 int j=int(gl_GlobalInvocationID.x);if(j>=count)return;
 int base=j*16;
 x[0]=-1;x[13]=cases[base+14];
 for(int i=0;i<2;++i){
  int b=1+i*6,k=base+7*i;
  x[b]=cases[k];x[b+1]=0;x[b+2]=cases[k+1];x[b+3]=cases[k+2];x[b+5]=0;
 }
 for(int t=0;t<ticks;++t){
  for(int i=0;i<2;++i){
   int b=1+i*6,k=base+7*i;
   x[b+4]=int(t>=cases[k+4]&&t>=cases[k+5]&&(cases[k+6]==0||(x[b]==x[b+2]&&x[b+1]==0)));
  }
  zone();
  int a=(j*ticks+t)*5;frames[a]=y[0];x[0]=y[0];
  for(int i=0;i<2;++i){
   int b=1+i*6,k=base+7*i;
   int v=t<cases[k+4]?0:min(cases[base+15],min(y[i+1],limitAt(cases[k+3]-x[b],x[b+1])));
   x[b+1]=v;x[b]+=v;frames[a+1+2*i]=x[b];frames[a+2+2*i]=v;
  }
 }
}
