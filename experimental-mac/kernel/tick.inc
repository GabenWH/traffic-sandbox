// Metal specialization of the shared road tick. Distances are 1/256 ft; one tick is 50 ms.
#define R(s,k) topo[(s)*16+(k)]
#define C(i,k) cars[(i)*12+(k)]
#define S(s,k) scratch[(s)*10+(k)]
#define W(i,k) work[(i)*8+(k)]
// Work ends with one nonnegative vacancy mask per 31 slots.
#define FREE_WORD(i) work[fleet*8+(i)]
#define COUNTER(i,k) work[fleet*8+(fleet+30)/31+((i)&255)*2+(k)]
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
    if(C(id,6)>=0){
        if(R(canonical,1)==1)return R(C(id,6),2);
        int alt=alternateEdge(ptr,canonical,C(id,6));
        if(alt==-2 && routeAt(ptr+1)<0)return -1;
        return alt;
    }
    return routeAt(ptr+1);
}
void eventRow(int t,int id,int code,int a,int b,int c) {
    int k=atomicAdd(stats[16],1);
    if(k<LIMIT){events[k*6]=t;events[k*6+1]=id;events[k*6+2]=code;
        events[k*6+3]=a;events[k*6+4]=b;events[k*6+5]=c;}
}
int sidePosition(int a,int b,int pos) {
    return int(float(pos)/float(R(a,0))*float(R(b,0))+.5f);
}
int owner(int member){return member>=fleet ? member-fleet : member;}
int nextMember(int member){return member>=fleet ? W(member-fleet,7) : W(member,0);}
int memberPos(int member,int section) {
    int j=owner(member);
    return C(j,8)==section ? sidePosition(physical(j),section,C(j,1)) : C(j,1);
}
// On non-buses the otherwise unused negative dwell word can also hold
// extra half-length (upper bits) for longer freight bodies.
// This sentinel describes a cautious standard-sized vehicle with the road cap.
bool cautiousDriver(int id){return C(id,10)==0 && C(id,11)==-1073741824;}
int extraHalf(int id){
    if(cautiousDriver(id))return 0;
    if(C(id,10)!=0)return 3200;
    return C(id,11)<0 ? ((-C(id,11))>>16) : 0;
}
int frontRoom(int s,int pos,int id) {
    int room=R(s,0)-pos;
    for(int j=S(s,0);j>=0;j=nextMember(j)) {
        int who=owner(j);if(who==id)continue;
        int d=memberPos(j,s)-pos;
        if(d>0 || (d==0 && who<id))room=min(room,max(0,d-GAP-extraHalf(id)-extraHalf(who)));
    }
    return room;
}
// 256 units/foot, 20 steps/s. Native desired speed is sqrt(36 * distance_ft).
int brakingSpeed(int clearance){
    return int(sqrt(23.04f*float(max(clearance,0)))+.5f);
}
int cruiseCap(int s,int id){
    // Negative bus-dwell word on non-buses optionally supplies the trip speed cap.
    int cap=max(1,R(s,15));
    if(C(id,10)==0 && C(id,11)<0 && !cautiousDriver(id))cap=min(cap,(-C(id,11))&65535);
    return cap;
}
// Three-second projected gaps for the rolling merge policy. Account for
// a rear vehicle accelerating into the gap rather than assuming it coasts.
bool safeSide(int s,int pos,int id,int desired){
    int speed=C(id,2);
    for(int j=S(s,0);j>=0;j=nextMember(j)){
        int who=owner(j),other=C(who,2),delta=memberPos(j,s)-pos;
        int body=4608+extraHalf(id)+extraHalf(who);
        if(delta>=0){
            if(delta<body+16*desired+60*max(0,max(speed,desired)-other))return false;
        }else{
            int peak=max(max(speed,desired),max(other,cruiseCap(s,who)));
            float up=min(60.0f,float(peak-other)/6.4f);
            int travel=int(float(peak)*60.0f-up*(float(peak-other)-3.2f*up));
            if(-delta<body+16*peak+travel-60*min(speed,desired))return false;
        }
    }
    return true;
}
// Time in 50 ms ticks to reach a point with bounded acceleration.
// The merge observation uses the same fixed-point distance and speed as motion.
int reachTicks(int gap,int speed,int desired){
    if(gap<=0)return 0;
    float v=float(speed),goal=float(max(desired,1));
    float a=goal>=v ? 6.4f : -15.36f;
    float ramp=(goal-v)/a,travel=(goal+v)*ramp*.5f;
    if(float(gap)<=travel)return int((sqrt(max(0.0f,v*v+2.0f*a*float(gap)))-v)/a+.5f);
    return int(ramp+(float(gap)-travel)/goal+.5f);
}
// Pass 3 writes the latest predicted rear-clear tick at a shared target.
// Negative ticks permit atomicMin with the zero-initialized lane word.
// The same word on connectors is reserved for eligibility in pass 8.
// Recompute each frame from physical state. A timer can only delay entry,
// never authorize travel through a body or a conflicting claim.
void reserveTarget(int id,int movement,int remaining,int cap){
    if(R(movement,12)!=6)return;
    int clear=reachTicks(remaining,C(id,2),max(1,cap));
    atomicMin(S(R(movement,2),4),-max(1,clear));
}
bool reservedAhead(int id,int join,int speed,int goal,int headway){
    int ptr=C(id,0)+2;
    // Own route only. Stop at the sentinel, end of the ring or lookahead.
    for(int hop=0;hop<9 && join<=75094;hop++){
        int lane=routeAt(ptr++);
        if(lane<0)break;
        if(R(lane,1)==0){
            int clear=-S(lane,4);
            if(clear>0 && reachTicks(join-3584,speed,goal)<clear+headway)return true;
        }else if(R(lane,12)!=5)break;
        join+=R(lane,0);
    }
    return false;
}
// Project the nearest arriving leader and gap onto the target arc's ruler.
// A negative result forbids entry. Positive results are entry speed caps.
// Two short, local scans let the gap check use the projected entry speed.
int ringChoice(int id,int edge,int distance,int speed,int cap){
    int target=R(edge,2),goal=min(cap,R(edge,15));
    if(goal<=0)return -1;
    int headway=cautiousDriver(id) ? 40 : 16;
    int join=distance+R(edge,0),arrival=reachTicks(join,speed,goal);
    if(reservedAhead(id,join,speed,goal,headway))return -1;
    for(int phase=cautiousDriver(id) ? 1 : 0;phase<2;phase++){
        int begin=reachTicks(join-3584,speed,goal);
        int finish=reachTicks(join+1792,speed,goal);
        int offset=0,down=target,nearest=INF,leader=INF,position=0,velocity=0;
        for(int leg=-3;leg<R(edge,11);leg++){
            int lane=leg<0 ? down : topo[adjBase+R(edge,10)+leg];
            if(lane<0)continue;
            for(int j=S(lane,0);j>=0;j=nextMember(j)){
                int who=owner(j);
                if(id==who)continue;
                int at=memberPos(j,lane),other=C(who,2);
                if(leg<0)at+=offset;
                else{
                    int ptr=C(who,0),s=lane;
                    for(int hop=0;hop<8 && s>=0 && s!=target;hop++){
                        at-=R(s,0);
                        s=routeAt(++ptr);
                    }
                    if(s!=target)continue;
                }
                if(phase==0){
                    int predicted=at+other*arrival;
                    if(predicted>=0 && (predicted<nearest || (predicted==nearest && who<leader))){
                        nearest=predicted;leader=who;position=at;velocity=other;
                    }
                    continue;
                }
                int body=4608+extraHalf(id)+extraHalf(who);
                if(at+other*begin>=body+headway*goal)continue;
                int peak=max(max(other,cruiseCap(lane,who)),max(speed,goal));
                float up=min(float(finish),float(peak-other)/6.4f);
                int travel=int(float(peak)*float(finish)-up*(float(peak-other)-3.2f*up));
                if(at+travel>-(body+headway*peak))return -1;
            }
            if(leg<0){
                offset+=R(lane,0);
                if(leg< -1)down=routeAt(C(id,0)+leg+6);
            }
        }
        if(phase==0 && leader!=INF){
            float progress=max(0.0f,1.0f-float(join)/32768.0f);
            float strength=progress*progress*(3.0f-2.0f*progress);
            float response=.04f*float(position+join-GAP-16*speed)+1.2f*float(velocity-speed);
            float desired=float(goal)*(1.0f-strength)+max(0.0f,float(speed)+response)*strength;
            int opening=4608+16*speed-position;
            if(velocity>1 && opening>0)desired=min(desired,float(max(0,join-3584))*float(velocity)/float(opening));
            goal=min(goal,max(77,int(desired+.5f)));
        }
    }
    return goal;
}
int aheadCount(int s,int pos,int id){
    int count=0;
    for(int j=S(s,0);j>=0;j=nextMember(j)){
        if(owner(j)!=id && memberPos(j,s)>=pos)count++;
    }
    return count;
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
// Wait for eligible traffic on the right or opposing through traffic.
// The native pairwise relations cover up to 31 conflicting movements here.
// All readers use the frozen pass-8 proposals. A cycle falls back to age
// then stable slot instead of leaving every participant waiting.
int yieldDebt(int edge,int t){
    if(R(edge,12)!=0 || R(edge,10)<=0)return 0;
    int stamp=S(edge,3)/fleet;
    if(t+1-stamp>15)return 0;
    for(int k=0;k<min(31,R(edge,9));k++){
        if((R(edge,10)&(1<<k))==0)continue;
        int other=topo[adjBase+R(edge,8)+k];
        if(S(other,4)==0 || S(other,4)==3)continue;
        int delta=S(other,3)/fleet-stamp;
        if(delta>=-15 && delta<=15)return 1;
    }
    return 0;
}
void invocation(int pass,int id,int t) {
    if(pass==0){
        if(id<256){COUNTER(id,0)=0;COUNTER(id,1)=0;}
        if(id<(fleet+30)/31)FREE_WORD(id)=0;
        if(id>=activeCount)return;
        int s=topo[activeBase+id];
        S(s,0)=-1;S(s,1)=INF;S(s,2)=0;S(s,3)=INF;S(s,4)=0;
        S(s,5)=0;S(s,6)=INF;S(s,7)=INF;S(s,8)=0;S(s,9)=INF;

        return;
    }
    if(pass==1){
        if(id>=fleet || C(id,0)<0)return;
        int s=physical(id);
        W(id,0)=atomicExchange(S(s,0),id);
        int origin=C(id,8);
        if(origin>=0)W(id,7)=atomicExchange(S(origin,0),id+fleet);
        return;
    }
    if(pass==2){
        if(id>=fleet || C(id,0)<0)return;
        W(id,3)=-1;
        int canonical=routeAt(C(id,0)),s=physical(id),pos=C(id,1);
        if(C(id,3)!=0 || C(id,10)!=0 || R(s,1)!=0 || C(id,8)>=0 || C(id,4)>=0 || R(s,13)>=0 || pos<SIDEGAP)return;
        if(R(s,10)<0 && R(s,11)<0)return;
        bool returning=s!=canonical;
        bool terminal=routeAt(C(id,0)+1)<0;
        if(C(id,7)>t || R(s,0)-pos<1792+max(8960,C(id,2)*70))return;
        // NYC outside_rank decreases in row word 10 and increases in 11.
        int lead=frontRoom(s,pos,id);
        bool slower=false,queued=false;
        int look=max(32768,C(id,2)*80),cruise=cruiseCap(s,id);
        if(lead<look && lead<R(s,0)-pos){
            for(int j=S(s,0);j>=0;j=nextMember(j)){
                int who=owner(j),delta=memberPos(j,s)-pos;
                if(who!=id && delta>0 && delta<=lead+GAP+extraHalf(who)+extraHalf(id)){
                    slower=C(who,2)+26<cruise;
                    queued=C(who,2)<64;
                }
            }
        }
        if(returning && !terminal && alternateEdge(C(id,0),canonical,s)>=0)return;
        for(int k=0;k<2;k++){
            int dest=R(s,10+k);
            if(dest<0 || (returning && dest!=canonical) || R(dest,13)>=0)continue;
            int alternative=alternateEdge(C(id,0),canonical,dest);
            if(!returning && alternative<0 && !(terminal && alternative==-2))continue;
            if(k==1 && !slower)continue;
            int at=sidePosition(s,dest,pos);
            if(at<=SIDEGAP || R(dest,0)-at<1792+max(8960,C(id,2)*70))continue;
            int targetRoom=frontRoom(dest,at,id);
            bool clearAhead=targetRoom==R(dest,0)-at;
            bool choose=k==1 && slower && (clearAhead || targetRoom>lead+7680);
            if(queued || (k==0 && (clearAhead || targetRoom>look))){
                int count=aheadCount(s,pos,id),other=aheadCount(dest,at,id);
                if((queued && other<count) || (k==0 && other<=count && (clearAhead || targetRoom>look)))choose=true;
            }
            if(choose && safeSide(dest,at,id,cruise)){
                W(id,3)=dest;W(id,4)=at;W(id,5)=returning ? id : id+fleet;
                atomicMin(S(dest,7),W(id,5));break;
            }
            atomicAdd(COUNTER(id,0),1);
        }
        return;
    }
    if(pass==3){
        if(id>=fleet || C(id,0)<0)return;
        int dest=W(id,3);
        int s=physical(id);
        if(dest>=0){
            if(S(dest,7)!=W(id,5))atomicAdd(stats[24],1);
            else {
                // The old list remains a valid origin chain. Newly blending
                // cars use their spare link to join the destination list.
                bool returning=dest==routeAt(C(id,0));
                eventRow(t,id,returning ? -3 : -4,s,dest,C(id,1));
                C(id,6)=returning ? -1 : dest;C(id,1)=W(id,4);C(id,7)=t+100;C(id,8)=s;C(id,9)=60;
                W(id,7)=atomicExchange(S(dest,0),id+fleet);
                atomicAdd(stats[returning ? 21 : 22],1);
                s=dest;
            }
        }
        atomicMin(S(s,1),C(id,1)-extraHalf(id));
        int origin=C(id,8);
        if(origin>=0)atomicMin(S(origin,1),sidePosition(s,origin,C(id,1)));
        if(R(s,1)==1){
            atomicOr(S(s,2),1);
            reserveTarget(id,s,R(s,0)-C(id,1)+1792+extraHalf(id),C(id,3)>0?C(id,3):R(s,15));
        }
        // Negative arrival stamps reserve the crossing from front entry
        // until the center changes sections. Keep the existing rear lock.
        if(C(id,3)<0){
            int committed=nextSection(id);
            atomicOr(S(committed,2),1);
            reserveTarget(id,committed,R(s,0)-C(id,1)+R(committed,0)+1792+extraHalf(id),-C(id,3));
            if(R(committed,13)>=0)atomicOr(S(R(committed,13),8),1);
        }
        if(C(id,4)>=0){
            int tail=C(id,4);
            atomicOr(S(tail,2),1);
            reserveTarget(id,tail,C(id,5),R(tail,15));
        }
        int zone=R(s,13);
        if(zone>=0)atomicOr(S(zone,8),1);
        if(C(id,4)>=0 && R(C(id,4),13)>=0)atomicOr(S(R(C(id,4),13),8),1);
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
        int distance=R(s,0)-pos;
        int edge=nextSection(id);
        int speed=C(id,2),cap=cruiseCap(s,id);
        if(R(s,1)==1 && R(s,12)==6 && C(id,3)>0)cap=min(cap,C(id,3));
        int freeGap=room<distance ? room : INF;
        int barrier=distance;
        bool approach=R(s,1)==0 && edge>=0 && R(edge,1)==1;
        if(edge>=0 && distance<40960){
            // S(.,1) is the closest rear-adjusted centre in each section.
            int nextPos=S(edge,1);
            if(approach && R(edge,12)==5 && R(edge,11)>=0)
                nextPos=min(nextPos,S(R(edge,11),1));
            if(nextPos!=INF)freeGap=min(freeGap,distance+nextPos-GAP-extraHalf(id));
            if(approach && distance+R(edge,0)<40960){
                int downstream=S(R(edge,2),1);
                if(downstream!=INF)freeGap=min(freeGap,distance+R(edge,0)+downstream-GAP-extraHalf(id));
            }
        }
        if(freeGap<31232){
            cap=min(cap,brakingSpeed(freeGap-(cautiousDriver(id) ? 1536+24*speed : 16*speed)));
            room=min(room,max(0,freeGap));
        }
        W(id,4)=1;
        if(approach && C(id,3)<0 && R(edge,12)==6)cap=min(cap,-C(id,3));
        if(approach && C(id,3)>=0){
            int kind=R(edge,12);
            int stopDist=max(0,distance-1792-extraHalf(id));
            bool red=(kind==2 || kind==4) && !green(edge,t);
            bool stop=kind==1 || kind==3 || (red && kind==4);
            if(stop && stopDist<=13 && speed<=1 && C(id,3)==0)C(id,3)=t+1;
            bool dwell=stop && (C(id,3)==0 || t+1-C(id,3)<10);
            bool blocked=red && (kind!=4 || t%480>=400);
            // A protected stream may follow its own leader through the same
            // connector. Cross traffic still sees it occupied in passes 8-9.
            // Circulating arcs are continuations, not independent junctions.
            // Keep longitudinal following and conflict priority, without
            // requiring a full vehicle of vacant storage on every short arc.
            if(kind!=5 && S(R(edge,2),1)<11008+extraHalf(id))blocked=true;
            if(kind==6 && stopDist<32768){
                int choice=ringChoice(id,edge,distance,speed,cap);
                if(choice<0)blocked=true;
                else{
                    W(id,4)=choice;
                    if(choice<R(edge,15))cap=min(cap,choice);
                }
            }
            if((kind==0 && stopDist<31232) || stopDist<=max(2560,12*speed)){
                if(kind!=2 && kind!=5 && S(edge,2)!=0)blocked=true;
                for(int k=0;k<R(edge,9);k++)
                    if(S(topo[adjBase+R(edge,8)+k],2)!=0)blocked=true;
            }
            if(dwell || blocked){
                cap=min(cap,brakingSpeed(stopDist));
                barrier=stopDist;
                if(distance==0){W(id,1)=0;W(id,2)=0;return;}
            }
            if(R(edge,15)<cap){
                float v=float(max(1,R(edge,15)));
                cap=min(cap,int(sqrt(v*v+30.72f*float(stopDist))+.5f));
            }
        }
        // Native acceleration +10 ft/s² and braking -24 ft/s² at 50 ms.
        // Alternate 6/7 and 15/16 fixed-point units to avoid a systematic bias.
        int accel=bus ? 4 : (6+((t%5)*2+2)/5-((t%5)*2)/5);
        int decel=15+((t%25)*9+9)/25-((t%25)*9)/25;
        int desired=clamp(cap,max(0,speed-decel),speed+accel);
        int step=min(min(room,barrier),desired);
        if(R(s,1)==0 && distance<15360){
            int second=(t/20)%60;
            int heat=C(id,3)<0 ? 0 : (R(s,4+second/15)>>(2*(second%15)))&3;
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
        bool stranded=C(id,6)>=0 && R(s,1)==0 && edge<0 && routeAt(ptr+1)>=0;
        if(stranded)step=min(step,max(0,R(s,0)-SIDEGAP-pos));
        W(id,1)=step;W(id,2)=0;
        if(origin>=0 || stranded)return;
        W(id,6)=desired-step;
        if(!approach || C(id,3)<0){
            if(step==distance)W(id,2)=1;
            return;
        }
        int next=edge;
        // Ordinary conflicting approaches preview priority one 0.75 s
        // window before the braking point. Only the original near gate
        // can commit. At 20 Hz the fixed-point braking term is v²/23.04.
        int line=max(0,distance-1792-extraHalf(id));
        int nearGate=max(2560,12*speed);
        int previewGate=max(nearGate,int(float(speed)*float(speed)/23.04f)+16*speed);
        // A priority-road proposal must be visible for a crossing
        // plus rear clearance when a conflicting leg has a yield sign.
        int crossGate=previewGate+max(0,R(next,0)+3584+2*extraHalf(id)-15*speed);
        bool forecast=false;
        if((line>previewGate || barrier!=distance) && line<=crossGate && R(next,12)==0 && R(next,3)==0){
            for(int k=0;k<R(next,9);k++){
                int peer=topo[adjBase+R(next,8)+k];
                if(R(peer,12)!=0 || R(peer,3)!=1)continue;
                previewGate=crossGate;
                // A departing leader may still be in the receiving buffer.
                // Show a moving priority head to signed rivals only, and
                // only if the buffer is projected free by front arrival.
                int outLane=R(next,2);
                if(barrier!=distance && line>nearGate && speed>0 && S(outLane,1)<11008+extraHalf(id)){
                    for(int j=S(outLane,0);j>=0;j=nextMember(j)){
                        int car=owner(j);
                        if(physical(car)!=outLane || C(car,1)-extraHalf(car)!=S(outLane,1))continue;
                        forecast=S(outLane,1)+min(120,line/speed)*C(car,2)>=11008+extraHalf(id);
                        break;
                    }
                }
                break;
            }
        }
        bool early=R(next,12)==0 && R(next,3)<=1 && line<=previewGate
            && step>0 && room>=line && (barrier==distance || forecast) && R(next,13)<0
            && (R(s,4)|R(s,5)|R(s,6)|R(s,7))==0;
        if(!early && distance>0 && step<=line)return;
        if(early && line>nearGate)W(id,4)=forecast ? -1 : 0;
        // Use the predicted front-arrival tick for right-hand ties.
        if(C(id,3)==0)C(id,3)=t+1+(early && speed>0 ? min(120,line/speed) : 0);
        int control=R(next,12);
        if((control==1 || control==3 || (control==4 && !green(next,t))) && t+1-C(id,3)<10)return;
        // Only the winning car needs to test this movement in passes 8 and 9.
        W(id,2)=-next-1;
        atomicMin(S(next,3),C(id,3)*fleet+id);return;
    }
    if(pass==8){
        if(id>=fleet || C(id,0)<0 || W(id,2)>=0)return;
        int s=-W(id,2)-1,key=C(id,3)*fleet+id;
        if(key!=S(s,3) || (S(s,2)!=0 && R(s,12)!=2 && R(s,12)!=5) ||
            (W(id,4)>=0 && R(s,12)!=5 && S(R(s,2),1)<GAP+REAR_CLEARANCE+extraHalf(id)))return;
        int control=R(s,12);
        if((control==2 || control==4) && !green(s,t)){
            if(control!=4 || t%480>=400)return;
        }
        for(int k=0;k<R(s,9);k++)if(S(topo[adjBase+R(s,8)+k],2)!=0)return;
        int zone=R(s,13);
        if(zone>=0 && zone!=R(R(s,14),13)){
            if(S(zone,8)!=0)return;
            // Publish eligible entries into an empty zone. Pass 3 consumed
            // the lane-change proposal and bid in W(3) and W(5). Both are
            // now free until next tick. Pass 9 sees this complete list.
            W(id,3)=s;
            W(id,5)=atomicExchange(S(zone,9),id);
        }
        S(s,4)=W(id,4)<0 ? 3 : (W(id,4)==0 ? 2 : 1);return;
    }
    if(pass==9){
        if(id>=fleet || C(id,0)<0 || W(id,2)>=0)return;
        int s=-W(id,2)-1;
        if(S(s,4)==0 || S(s,3)!=C(id,3)*fleet+id)return;
        int zone=R(s,13);
        int rank=rankAt(s,t)*2+yieldDebt(s,t);
        // Use the same strict priority order for both resources. An age-only
        // zone winner could lose to the movement it vetoed, every tick.
        if(zone>=0 && zone!=R(R(s,14),13)){
            for(int j=S(zone,9);j!=INF;j=W(j,5)){
                if(j==id)continue;
                int peer=W(j,3);
                int other=rankAt(peer,t)*2+yieldDebt(peer,t);
                if(other<rank || (other==rank && S(peer,3)<S(s,3)))return;
            }
        }
        for(int k=0;k<R(s,9);k++){
            int peer=topo[adjBase+R(s,8)+k];
            if(S(peer,4)==0 || (S(peer,4)==3 && (R(s,12)!=0 || R(s,3)!=1)))continue;
            // A signed approach may clear before a distant priority
            // proposal. Pass 8 already excluded occupied crossings.
            if(S(peer,4)>=2 && R(s,12)==0 && R(s,3)==1 && R(peer,12)==0 && R(peer,3)==0 && C(id,2)>0){
                int tail=R(physical(id),0)-C(id,1)+R(s,0)+1792+extraHalf(id);
                if((tail+C(id,2)-1)/C(id,2)+1<S(peer,3)/fleet-(t+1))continue;
            }
            int other=rankAt(peer,t)*2+yieldDebt(peer,t);
            if(other<rank || (other==rank && S(peer,3)<S(s,3)))return;
        }
        if(W(id,4)<=0){W(id,2)=0;return;}
        W(id,2)=1;S(s,5)=1;if(zone>=0)atomicOr(S(zone,8),1);return;
    }
    if(pass==10){
        if(id>=fleet)return;
        if(C(id,0)<0){atomicOr(FREE_WORD(id/31),1<<(id%31));return;}
        int s=physical(id);
        int step=W(id,1);
        if(W(id,2)<0){
            int line=max(0,R(s,0)-C(id,1)-1792-extraHalf(id));
            if(R(-W(id,2)-1,12)==0){
                int decel=15+((t%25)*9+9)/25-((t%25)*9)/25;
                step=min(step,max(C(id,2)-decel,brakingSpeed(line)));
            }
            step=min(step,line);
        }
        if(W(id,2)==1 && C(id,1)+step<R(s,0)){
            C(id,3)=-W(id,4);W(id,2)=0;
        }
        C(id,1)+=step;C(id,2)=step;
        if(C(id,4)>=0){C(id,5)-=step;if(C(id,5)<=0)C(id,4)=-1;}
        if(W(id,2)==1){
            int next=nextSection(id);
            if(next<0)atomicOr(FREE_WORD(id/31),1<<(id%31));
            if(next<0){C(id,0)=-1;atomicAdd(stats[0],1);atomicAdd(stats[3],1);eventRow(t,id,-2,s,0,0);return;}
            int carry=min(W(id,6),min(R(next,0),R(next,15)));
            // Release when the rear clears, as in native movement. Requiring a full
            // body beyond the exit can form a cyclic wait between short arcs.
            if(R(s,1)==1){C(id,4)=s;C(id,5)=1792+extraHalf(id)-carry;if(C(id,5)<=0)C(id,4)=-1;}
            else if(C(id,4)>=0){C(id,5)-=carry;if(C(id,5)<=0)C(id,4)=-1;}
            C(id,2)=step+carry;
            if(R(next,1)==1){eventRow(t,id,next,s,R(next,2),0);atomicAdd(stats[8+R(next,7)],1);}
            C(id,0)++;C(id,6)=next!=routeAt(C(id,0)) ? next : -1;C(id,1)=carry;
            C(id,3)=R(next,1)==1 && R(next,12)==6 ? (C(id,3)<0 ? -C(id,3) : W(id,4)) : 0;
            s=next;
        }
        atomicMin(S(s,6),C(id,1)-extraHalf(id));
        if(C(id,8)>=0){
            int origin=C(id,8);
            C(id,9)--;
            if(C(id,9)==0){
                eventRow(t,id,-5,origin,s,C(id,1));atomicAdd(stats[25],1);C(id,8)=-1;
            }else atomicMin(S(origin,6),sidePosition(s,origin,C(id,1)));
        }
        if(C(id,2)<=1)atomicAdd(COUNTER(id,1),1);
        return;
    }
    if(id!=0)return;
    stats[26]=0;
    for(int bin=0;bin<256;bin++){
        stats[23]+=COUNTER(bin,0);
        stats[26]+=COUNTER(bin,1);
    }
    int pre=fleet-stats[3],attempts=min(fleet>8000 ? 128 : 32,stats[3]*4),slot=0,admitted=0;
    for(int j=0;j<attempts && stats[3]>0;j++){
        int req=stats[6]++;if(req>=activeBase-offersBase){stats[7]++;break;}
        int ptr=topo[offersBase+req],s=routeAt(ptr);
        bool reserved=S(s,6)<GAP || (R(s,13)>=0 && S(R(s,13),8)!=0);
        for(int k=0;k<R(s,9);k++){
            int peer=topo[adjBase+R(s,8)+k];if(S(peer,2)!=0 || S(peer,5)!=0)reserved=true;
        }
        if(reserved){stats[2]++;continue;}
        // Visit vacant IDs in ascending order, identical to the scalar admission policy.
        while(slot<fleet && FREE_WORD(slot/31)==0)slot=(slot/31+1)*31;
        if(slot<fleet){
            int word=slot/31;
            int mask=FREE_WORD(word);
            slot=word*31+int(ctz(uint(mask)));
            FREE_WORD(word)=mask&(mask-1);
        }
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
