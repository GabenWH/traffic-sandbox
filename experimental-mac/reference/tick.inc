// Shared C++/GLSL implementation. Distances are 1/256 ft; one tick is 50 ms.
#define R(s,k) topo[(s)*16+(k)]
#define C(i,k) cars[(i)*12+(k)]
#define S(s,k) scratch[(s)*10+(k)]
#define W(i,k) work[(i)*8+(k)]
#define INF 2147483647
#define GAP 5120
#define REAR_CLEARANCE 3584
#define SIDEGAP 7680
#define LIMIT 4194304
int routeAt(int ptr) {return topo[routeBase+ptr];}
int physical(int id) {return C(id,6)>=0 ? C(id,6) : routeAt(C(id,0));}
int alternateEdge(int ptr,int canonical,int lane){
    int side=R(canonical,10)==lane ? 0 : 1;
    return topo[activeBase+activeCount+ptr*2+side];
}
int nextSection(int id) {
    int ptr=C(id,0),canonical=routeAt(ptr);
    if(C(id,6)>=0 && R(canonical,1)==0) return alternateEdge(ptr,canonical,C(id,6));
    return routeAt(ptr+1);
}
void eventRow(int t,int id,int code,int a,int b,int c) {
    int k=atomicAdd(stats[16],1);
    if(k<LIMIT){events[k*6]=t;events[k*6+1]=id;events[k*6+2]=code;
        events[k*6+3]=a;events[k*6+4]=b;events[k*6+5]=c;}
}
int sidePosition(int a,int b,int pos) {
    return int(float(pos)/float(R(a,0))*float(R(b,0))+.5);
}
int owner(int member){return member>=fleet ? member-fleet : member;}
int nextMember(int member){return member>=fleet ? W(member-fleet,7) : W(member,0);}
int memberPos(int member,int section) {
    int j=owner(member);
    return member>=fleet ? sidePosition(physical(j),section,C(j,1)) : C(j,1);
}
int frontRoom(int s,int pos,int id) {
    int room=R(s,0)-pos;
    for(int j=S(s,0);j>=0;j=nextMember(j)) {
        int who=owner(j);if(who==id)continue;
        int d=memberPos(j,s)-pos;
        if(d>0 || (d==0 && who<id))room=min(room,max(0,d-GAP-3200*(C(id,10)+C(who,10))));
    }
    return room;
}
bool safeSide(int s,int pos) {
    for(int j=S(s,0);j>=0;j=nextMember(j))
        if(abs(memberPos(j,s)-pos)<SIDEGAP+3200*C(owner(j),10)+2*C(owner(j),2))return false;
    return true;
}
void observeLane(int s,int offset){
    int observed=sidePosition(physical(0),s,C(0,1));
    int present=0,front=INF,rear=INF;
    for(int j=S(s,0);j>=0;j=nextMember(j)){
        if(owner(j)==0){present++;continue;}
        int delta=memberPos(j,s)-observed;
        if(delta>=0)front=min(front,delta);
        if(delta<=0)rear=min(rear,-delta);
    }
    stats[offset]=present;stats[offset+1]=front;stats[offset+2]=rear;
}
bool green(int s,int t){return R(s,4)>0 && t%R(s,4)>=R(s,5) && t%R(s,4)<R(s,6);}
int rankAt(int s,int t){if(R(s,12)==4 && !green(s,t))return 4;return R(s,3);}
void invocation(int pass,int id,int t) {
    if(pass==0 || pass==5){
        if(id>=activeCount)return;
        int s=topo[activeBase+id];
        S(s,0)=-1;S(s,1)=INF;S(s,2)=0;S(s,3)=INF;S(s,4)=0;
        S(s,5)=0;S(s,6)=INF;S(s,7)=INF;S(s,8)=0;S(s,9)=INF;
        if(id==0)stats[26]=0;
        return;
    }
    if(pass==1 || pass==6){
        if(id>=fleet || C(id,0)<0)return;
        int s=physical(id);
        W(id,0)=atomicExchange(S(s,0),id);atomicMin(S(s,1),C(id,1)-3200*C(id,10));
        int origin=C(id,8);
        if(origin>=0){
            W(id,7)=atomicExchange(S(origin,0),id+fleet);
            atomicMin(S(origin,1),sidePosition(s,origin,C(id,1)));
        }
        if(R(s,1)==1)atomicOr(S(s,2),1);
        if(C(id,4)>=0)atomicOr(S(C(id,4),2),1);
        int zone=R(s,13);
        if(zone>=0)atomicOr(S(zone,8),1);
        if(C(id,4)>=0 && R(C(id,4),13)>=0)atomicOr(S(R(C(id,4),13),8),1);
        return;
    }
    if(pass==2){
        if(id>=fleet || C(id,0)<0)return;
        W(id,3)=-1;
        int canonical=routeAt(C(id,0)),s=physical(id),pos=C(id,1);
        if(C(id,10)!=0 || R(s,1)!=0 || C(id,8)>=0 || C(id,4)>=0 || R(s,13)>=0 || pos<SIDEGAP)return;
        bool returning=s!=canonical;
        if(returning && (alternateEdge(C(id,0),canonical,s)>=0 || R(s,0)-pos>30720))return;
        int lead=frontRoom(s,pos,id);
        if(!returning && (C(id,7)>t || R(s,0)-pos<12288 || lead>15360 || lead>=R(s,0)-pos))return;
        // Restrict excursions to a single adjacent same-direction lane. Come back before crossing.
        for(int k=0;k<2;k++){
            int dest=R(s,10+k);
            if(dest<0 || (returning && dest!=canonical) || R(dest,13)>=0)continue;
            int alternative=alternateEdge(C(id,0),canonical,dest);
            // Do not borrow a lane if reaching our route would require a forced merge.
            if(!returning && alternative<0)continue;
            int at=sidePosition(s,dest,pos);
            if(at>SIDEGAP && at<R(dest,0)-GAP && safeSide(dest,at)
                    && (returning || frontRoom(dest,at,id)>lead+8960)) {
                W(id,3)=dest;W(id,4)=at;W(id,5)=returning ? id : id+fleet;
                atomicMin(S(dest,7),W(id,5));break;
            }
            atomicAdd(stats[23],1);
        }
        return;
    }
    if(pass==3){
        if(id>=fleet || C(id,0)<0)return;
        int dest=W(id,3);W(id,6)=0;
        if(dest<0)return;
        if(S(dest,7)!=W(id,5)){atomicAdd(stats[24],1);return;}
        W(id,6)=1;return;
    }
    if(pass==4){
        if(id>=fleet || C(id,0)<0 || W(id,6)==0)return;
        int s=physical(id),dest=W(id,3);
        bool returning=dest==routeAt(C(id,0));
        eventRow(t,id,returning ? -3 : -4,s,dest,C(id,1));
        C(id,6)=returning ? -1 : dest;C(id,1)=W(id,4);C(id,7)=t+160;C(id,8)=s;C(id,9)=60;
        atomicAdd(stats[returning ? 21 : 22],1);
        return;
    }
    if(pass==7){
        if(id>=fleet || C(id,0)<0)return;
        int ptr=C(id,0),s=physical(id),pos=C(id,1);
        if(id==0 && watchSource>=0){observeLane(watchSource,30);observeLane(watchTarget,33);}
        int room=frontRoom(s,pos,id);
        int origin=C(id,8);
        if(origin>=0){
            int remaining=frontRoom(origin,sidePosition(s,origin,pos),id);
            room=min(room,int(float(remaining)*float(R(s,0))/float(R(origin,0))));
            room=min(room,max(0,R(s,0)-GAP-pos));
        }
        // Buses stay in their routed lane. Their route's two alternative
        // slots store the stopping position and minimum dwell in ticks.
        bool bus=C(id,10)!=0;
        if(bus && C(id,11)>0){
            C(id,11)--; W(id,1)=0;W(id,2)=0;return;
        }
        int desired=min(max(1,R(s,15)),C(id,2)+(bus ? 4 : 8));
        int step=min(room,desired);
        // Only approaching lanes read the two-bit pedestrian field.
        // Occupied connectors always drain, even if a new wave starts.
        int distance=R(s,0)-pos;
        if(R(s,1)==0 && distance<15360){
            // Pace the queue while the preceding vehicle clears the turn.
            // The normal admission test still owns the actual stop line.
            int edge=nextSection(id);
            if(edge>=0 && R(edge,1)==1 && distance<=GAP &&
               (S(edge,2)!=0 || S(R(edge,2),1)<GAP+REAR_CLEARANCE)){
                desired=min(desired,max(8,distance/28));
                step=min(step,desired);
            }
            int second=(t/20)%60;
            int heat=(R(s,4+second/15)>>(2*(second%15)))&3;
            if(heat>0){
                // Light and moderate demand cap speed at 15 and 7.5 mph.
                // High demand closes entry until the crossing clears.
                int cap=heat==1 ? 282 : (heat==2 ? 141 : 0);
                desired=min(desired,cap+distance/32);
                step=min(step,desired);
                if(heat==3 && distance<=32){
                    W(id,1)=0;W(id,2)=0;return;
                }
            }
        }
        if(bus && C(id,7)!=ptr){
            int stopIndex=activeBase+activeCount+ptr*2;
            int at=topo[stopIndex];
            if(at>=0){
                int remain=max(0,at-pos);
                step=min(step,min(remain,32+remain/20));
                if(step==remain){
                    C(id,7)=ptr;
                    C(id,11)=topo[stopIndex+1];
                    eventRow(t,id,-6,s,ptr,at);
                }
            }
        }
        bool stranded=C(id,6)>=0 && R(s,1)==0 && nextSection(id)<0;
        if(stranded)step=min(step,max(0,R(s,0)-SIDEGAP-pos));
        W(id,1)=step;W(id,2)=0;
        if(origin>=0 || stranded || pos+step<R(s,0))return;
        // Keep the unused part of this tick only if admission succeeds.
        W(id,6)=desired-step;
        int next=nextSection(id);
        if(next<0 || R(next,1)==0){W(id,2)=1;return;}
        if(C(id,3)==0)C(id,3)=t+1;
        int control=R(next,12);
        if((control==1 || control==3 || (control==4 && !green(next,t))) && (pos<R(s,0) || C(id,2)>0))return;
        atomicMin(S(next,3),C(id,3)*fleet+id);return;
    }
    if(pass==8){
        if(id>=activeCount)return;
        int s=topo[activeBase+id],key=S(s,3);
        if(key==INF || S(s,2)!=0 || S(R(s,2),1)<GAP+REAR_CLEARANCE+3200*C(key%fleet,10))return;
        int control=R(s,12);
        if((control==2 || control==4) && !green(s,t)){
            if(control!=4 || t%480>=400)return;
        }
        for(int k=0;k<R(s,9);k++)if(S(topo[adjBase+R(s,8)+k],2)!=0)return;
        int zone=R(s,13);
        if(zone>=0 && zone!=R(R(s,14),13)){
            if(S(zone,8)!=0)return;
            // One entering vehicle per empty shared-single resource per tick.
            atomicMin(S(zone,9),key);
        }
        S(s,4)=1;return;
    }
    if(pass==9){
        if(id>=activeCount)return;
        int s=topo[activeBase+id];
        if(S(s,4)==0)return;
        int zone=R(s,13);
        if(zone>=0 && zone!=R(R(s,14),13) && S(zone,9)!=S(s,3))return;
        int rank=rankAt(s,t);
        for(int k=0;k<R(s,9);k++){
            int peer=topo[adjBase+R(s,8)+k];
            if(S(peer,4)!=0 && (rankAt(peer,t)<rank || (rankAt(peer,t)==rank && S(peer,3)<S(s,3))))return;
        }
        S(s,5)=1;if(zone>=0)atomicOr(S(zone,8),1);return;
    }
    if(pass==10){
        if(id>=fleet || C(id,0)<0)return;
        int ptr=C(id,0),s=physical(id),next=nextSection(id);
        int step=W(id,1);C(id,1)+=step;C(id,2)=step;
        if(C(id,4)>=0){C(id,5)-=step;if(C(id,5)<=0)C(id,4)=-1;}
        bool cross=W(id,2)!=0;
        if(next>=0 && R(next,1)==1 && S(next,5)!=0 && S(next,3)%fleet==id)cross=true;
        if(cross){
            if(next<0){C(id,0)=-1;atomicAdd(stats[0],1);atomicAdd(stats[3],1);eventRow(t,id,-2,s,0,0);return;}
            int carry=min(W(id,6),min(R(next,0),R(next,15)));
            if(R(s,1)==1){C(id,4)=s;C(id,5)=REAR_CLEARANCE+3200*C(id,10)-carry;}
            else if(C(id,4)>=0){C(id,5)-=carry;if(C(id,5)<=0)C(id,4)=-1;}
            C(id,2)=step+carry;
            if(R(next,1)==1){eventRow(t,id,next,s,R(next,2),0);atomicAdd(stats[8+R(next,7)],1);}
            C(id,0)++;C(id,6)=next!=routeAt(C(id,0)) ? next : -1;C(id,1)=carry;C(id,3)=0;s=next;
        }
        atomicMin(S(s,6),C(id,1)-3200*C(id,10));
        if(C(id,8)>=0){
            int origin=C(id,8);
            C(id,9)--;
            if(C(id,9)==0){
                eventRow(t,id,-5,origin,s,C(id,1));atomicAdd(stats[25],1);C(id,8)=-1;
            }else atomicMin(S(origin,6),sidePosition(s,origin,C(id,1)));
        }
        if(C(id,2)<=1)atomicAdd(stats[26],1);
        return;
    }
    if(id!=0)return;
    int pre=fleet-stats[3],attempts=min(fleet>8000 ? 128 : 32,stats[3]*4),slot=0,admitted=0;
    for(int j=0;j<attempts && stats[3]>0;j++){
        int req=stats[6]++;if(req>=activeBase-offersBase){stats[7]++;break;}
        int ptr=topo[offersBase+req],s=routeAt(ptr);
        bool reserved=S(s,6)<GAP || (R(s,13)>=0 && S(R(s,13),8)!=0);
        for(int k=0;k<R(s,9);k++){
            int peer=topo[adjBase+R(s,8)+k];if(S(peer,2)!=0 || S(peer,5)!=0)reserved=true;
        }
        if(reserved){stats[2]++;continue;}
        while(slot<fleet && C(slot,0)>=0)slot++;
        if(slot>=fleet){stats[7]++;break;}
        C(slot,0)=ptr;C(slot,1)=0;C(slot,2)=0;C(slot,3)=0;C(slot,4)=-1;C(slot,5)=0;C(slot,6)=-1;C(slot,7)=t;C(slot,8)=-1;C(slot,9)=0;C(slot,10)=0;C(slot,11)=0;
        S(s,6)=0;if(R(s,13)>=0)S(R(s,13),8)=1;
        eventRow(t,slot,-1,s,req,0);stats[1]++;stats[3]--;slot++;admitted++;
    }
    int row=LIMIT*6+t*12;
    events[row]=pre;events[row+1]=fleet-stats[3];events[row+2]=stats[0];events[row+3]=stats[1];
    events[row+4]=stats[26]+admitted;events[row+5]=stats[21]+stats[22];
    if(watchSource>=0)for(int k=0;k<6;k++)events[row+6+k]=stats[30+k];
    stats[19]++;
}

