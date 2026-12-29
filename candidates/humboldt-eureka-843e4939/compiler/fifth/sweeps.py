"""Continuous straight segment envelopes for 14 by 6 foot simulated vehicles."""
import math
import numpy as np

def boxes(line):
    # Same 14 x 6 ft straight segment sweeps as terminal_screen.py.
    p=np.asarray(line,dtype=float)
    u=np.diff(p,axis=0)
    d=np.linalg.norm(u,axis=1)
    assert np.all(d>1.e-7)
    u=u/d[:,None]
    v=np.column_stack((-u[:,1],u[:,0]))
    return (p[1:]+p[:-1])/2,u,v,d/2+7


def intersects(a,b):
    # Test the four separating axes of each pair of oriented rectangles.
    p,x,y,h=a
    q,u,v,k=b
    dx=q[None,:,0]-p[:,None,0]
    dy=q[None,:,1]-p[:,None,1]
    c=abs(x@u.T);s=abs(x@v.T)
    proj=lambda a,b:abs(dx*a+dy*b)
    return bool(np.any((proj(x[:,0,None],x[:,1,None])<=h[:,None]+k*c+3*s)&
                       (proj(y[:,0,None],y[:,1,None])<=3+k*s+3*c)&
                       (proj(u[:,0],u[:,1])<=k+h[:,None]*c+3*s)&
                       (proj(v[:,0],v[:,1])<=3+h[:,None]*s+3*c)))


def tail(p):
    remaining=20.
    for j in range(len(p)-1,0,-1):
        length=math.dist(p[j],p[j-1])
        if length>=remaining:
            return np.vstack([p[j]+(p[j-1]-p[j])*(remaining/length),p[j:]])
        remaining-=length
    return p


