'use strict'
const {Graph,at,length,offset,motor,dist}=require('./src/graph_model'),fs=require('fs'),z=require('zlib'),assert=require('node:assert/strict')
function resolve(base,overlay,contract=null){
 if(overlay)assert.deepEqual(overlay.projection,base.projection,'projection mismatch')
 if(overlay)assert(overlay.schema==='county-road-graph-overlay/v10'&&!overlay.legacy_overlay,'V10 required, migrate legacy first')
 const G=new Graph(base,overlay),D=G.draft.graph,lanes=[],ports=new Map(),pairs=new Map(),issues=[],stop=new Set(),blocked=new Set(),over=new Map(),splits=new Map(),claims=new Set()
 const ranks=new Map()
 for(let m of base.movements)for(let [road,rank,row] of [[m.from,m.from_lane,m.source_row],[m.to,m.to_lane,m.receiver_row]]){
  let k=JSON.stringify([road,rank]);assert(!ranks.has(k)||ranks.get(k)===row,'ambiguous source lane '+k);ranks.set(k,row)
 }
 const key=(p,incoming)=>JSON.stringify([p.road,p.lane,p.station,p.side,incoming])
 const point=p=>assert(Array.isArray(p)&&p.length===2&&p.every(Number.isFinite),'invalid point')
 const grade=g=>assert(g==null||typeof g==='string'&&/^layer:-?\d+$/.test(g),'unsupported grade '+g)
 const add=(r,s)=>{assert(Number.isFinite(s)&&s>=0&&s<=1);if(!splits.has(r))splits.set(r,new Set([0,1]));splits.get(r).add(s)}
 const match=(id,x)=>{let r=G.B.get(id);if(r)assert(r.hash===x.base_hash&&(r.source_key??null)===(x.source_key??null),'stale '+id);else assert(!x.base_hash)}
 for(let [id,v] of Object.entries(D.removed_roads)){assert(!D.roads[id]);match(id,v)}
 for(let [id,v] of Object.entries(D.roads))match(id,v)
 for(let [n,v] of Object.entries(D.nodes)){
  point(v.point);grade(v.grade_key)
  for(let m of v.members){assert(G.road(m.road));match(m.road,m);add(m.road,m.station);let id=JSON.stringify([m.road,m.station]);assert(!claims.has(id),'double claim');claims.add(id)}
 }
 for(let v of Object.values(D.node_mouths)){point(v.point);match(v.road,v);assert(G.nodeAt(v.road,v.station)===v.node);assert(dist(v.point,at(G.road(v.road).points,v.station))<.001,'mouth drift '+v.road)}
 const sorted=x=>Object.keys(x).sort()
 for(let road of [...G.R.keys()].sort()){
  let r=G.road(road),end=0,L=length(r.points);grade(r.grade_key);r.points.forEach(point)
  for(let iv of r.intervals){assert(iv.start===end&&iv.end>iv.start);end=iv.end;add(road,end)}
  assert(end===1)
  let cuts=[...splits.get(road)].sort((a,b)=>a-b)
  for(let i=1;i<cuts.length;i++){
   let lo=cuts[i-1],hi=cuts[i],iv=r.intervals.find(q=>q.start<=lo&&q.end>=hi)
   let pos=r.pair?0:-iv.lanes.reduce((v,t)=>v+t.width,0)/2
   for(let l of iv.lanes){
    let dx=pos+l.width/2;pos+=l.width;if(!motor(l))continue
    assert(Number.isFinite(l.width)&&l.width>0&&l.id&&['forward','reverse','both'].includes(l.direction))
    for(let d of l.direction==='both'?['forward','reverse']:[l.direction]){
     let rev=d==='reverse',a=rev?hi:lo,b=rev?lo:hi,idx=lanes.length
     let raw=offset(r.points,dx),s=length(raw),t=new Set([lo,hi]),u=0
     for(let j=1;j<raw.length;j++){u+=dist(raw[j-1],raw[j]);if(u/s>lo+1e-8&&u/s<hi-1e-8)t.add(u/s)}
     let ends=[a,b].map((station,k)=>{
      let node=G.nodeAt(road,station)??JSON.stringify([road,station]),side=station===lo?'after':'before'
      let p={road,lane:l.id,station,side,offset:dx,incoming:!!k},pk=key(p,!!k)
      assert(!ports.has(pk));ports.set(pk,idx)
      let anchor=G.anchorFor(node,p)
      if(anchor&&hi-lo>80/L)t.add(station+(station===lo?80:-80)/L)
      return {node,p,anchor}
     })
     let path=[...t].sort((x,y)=>rev?y-x:x-y).map(v=>{
      let p=at(raw,v)
      for(let e of ends)if(e.anchor){
       let f=Math.abs(v-e.p.station)*L
       if(f<80){let A=G.laneAnchor(e.node,e.p),B=G.defaultLaneAnchor(e.node,e.p)
        p=p.map((q,i)=>q+(A[i]-B[i])*(1-f/80))}
      }
      return p
     })
     for(let [k,e]of ends.entries())if(e.anchor)assert(dist(path[k?-1+path.length:0],G.laneAnchor(e.node,e.p))<1e-5,'overlapping anchors')
     let rank=l.source_rank,row=(r.original?.packed_lanes||[]).find(q=>q.rank===rank)?.row
     if(rank!=null&&l.id==='src:'+road+':'+rank)row??=ranks.get(JSON.stringify([road,rank]))
     if(row==null&&rank===0&&/^\d+$/.test(road))row=Number(road)
     lanes.push({road,id:l.id,a,b,path,width:l.width,speed:r.speed_mph,access:r.access,grade:r.grade_key,source:r.source_key,sourceOnly:r.source_only,edited:!!D.roads[road],nodes:ends.map(e=>e.node),row:row??null,rank})
    }
   }
  }
 }
 function port(n,p,k){let h=ports.get(key(p,k));assert(h!=null&&lanes[h].nodes[+k]===n,'unbound port '+JSON.stringify([n,p,k]));return h}
 for(let q of Object.values(D.lane_anchors)){point(q.point);assert([true,false].some(k=>lanes[ports.get(key(q.port,k))]?.nodes[+k]===q.node),'orphan anchor')}
 for(let q of Object.values(D.lane_overrides)){
  let u=port(q.node,q.from,true);assert(!over.has(u));over.set(u,new Set(q.destinations.map(t=>port(q.node,t,false))))
  for(let v of q.source_disabled){assert(G.M.has(v.id)&&G.M.get(v.id).hash===v.hash);stop.add(v.id)}
 }
 const seen=new Set(),pair=(u,v)=>u+'>'+v
 for(let turn of sorted(D.turns)){
  let q=D.turns[turn],u=port(q.node,q.from,true),v=port(q.node,q.to,false),k=pair(u,v),id=q.source_movement_id
  assert(!pairs.has(k)&&!blocked.has(k),'duplicate turn')
  if(id){assert(G.M.has(id)&&G.M.get(id).hash===q.source_hash,'source movement hash')}
  else if(contract&&q.node===contract.node&&G.samePort(q.from,contract.start)&&G.samePort(q.to,contract.end)){
   assert.deepEqual(D.nodes[q.node],contract.members);id=contract.movement.id;assert(G.M.get(id)?.hash===contract.movement.hash)
  }
  if(id){assert(!seen.has(id));seen.add(id)}
  assert(typeof q.allowed==='boolean'&&['none','stop','unknown','yield','signal','roundabout'].includes(q.control),'invalid control')
  if(!q.allowed){blocked.add(k);continue}
  assert(!stop.has(id)&&(!over.has(u)||over.get(u).has(v)),'override mismatch')
  pairs.set(k,{u,v,node:q.node,control:q.control,turn,source:id||null})
 }
 function auto(u,v,id,control){
  if(u==null||v==null||lanes[u].nodes[1]!==lanes[v].nodes[0]){if(id)issues.push([id,'missing_or_detached_port']);return}
  let k=pair(u,v)
  if(blocked.has(k)||over.has(u)&&!over.get(u).has(v))return
  if(!pairs.has(k))pairs.set(k,{u,v,node:lanes[u].nodes[1],source:id,control})
  else if(id)issues.push([id,'shadowed'])
 }
 for(let [pk,u]of ports){let [road,lane,station,side,k]=JSON.parse(pk);if(k&&station>0&&station<1)auto(u,ports.get(key({road,lane,station,side:side==='before'?'after':'before'},false)),null,'none')}
 for(let m of base.movements){
  if(!m.allowed||stop.has(m.id)||seen.has(m.id)||D.removed_roads[m.from]||D.removed_roads[m.to])continue
  let ref=(road,i,k)=>ports.get(key({road,lane:'src:'+road+':'+i,station:+k,side:k?'before':'after'},k))
  auto(ref(m.from,m.from_lane,true),ref(m.to,m.to_lane,false),m.id,m.control)
 }
 for(let [u,d] of over)for(let v of d)assert(pairs.has(pair(u,v)),'missing explicit override turn')
 return {lanes,edges:[...pairs.values()].sort((x,y)=>x.u-y.u||x.v-y.v),issues,overrides:[...over].map(([u,d])=>[u,[...d]]),blocked:[...blocked]}
}
module.exports={resolve}
if(require.main===module){
 let [base,overlay,out,contract]=process.argv.slice(2)
 let result=resolve(JSON.parse(z.gunzipSync(fs.readFileSync(base))),overlay==='-'?null:JSON.parse(fs.readFileSync(overlay)),JSON.parse(fs.readFileSync(contract)))
 fs.writeFileSync(out,z.gzipSync(JSON.stringify(result)))
}
