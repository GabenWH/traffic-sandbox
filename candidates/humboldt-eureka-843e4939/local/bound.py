# Q8 guaranteed minimum longitudinal deceleration of the unmodified simulation
import numpy as np
def braking(v,b=15):
 k=(v-1)//b if v else 0
 return k*v-b*k*(k+1)//2
def ceiling(gap,v,b=15):
 assert gap>=braking(v,b),(gap,v,b)
 hi=v+7
 if hi+braking(hi,b)<=gap:return hi
 lo=max(0,v-b)
 while lo<hi:
  m=(lo+hi+1)//2
  if m+braking(m,b)<=gap:lo=m
  else:hi=m-1
 return lo
def permits(g,state,plan,active,t):
 # Group all unexpired obligations by approach, one most restrictive safe speed.
 pos=g.offsets[state[:,0]]+state[:,1]
 owners=active[pos[active]<g.ends[active]]
 if not len(owners):return []
 idx=np.concatenate([g.index[i]for i in owners])
 k,b,c=g.entries[idx].T
 relevant=(state[k,0]>=0)&(pos[k]<c)
 k,b=k[relevant],b[relevant]
 if not len(k):return []
 assert (b>=0).all(),(t,k[b<0])
 stop=np.full(len(state),2**31-1,np.int32)
 np.minimum.at(stop,k,b)
 caps=[]
 for j in np.unique(k):
  v=int(state[j,2]);gap=int(stop[j]-pos[j])
  cap=ceiling(gap,v)
  if cap<v+7:
   assert not plan[j].any(),(j,plan[j])
   plan[j,0]=-7;plan[j,1]=cap
   caps.append((int(j),gap,cap,v))
 return caps
