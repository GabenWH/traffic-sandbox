function renderEvidence(i){
 const host=$('evidence'),opened=host.querySelector('details')?.open
 const x=evidence[r.n],v=x.variants[x.variants.length===1?0:i+1]
 const items=v.ids.map(k=>[k,x.rows[k]]).sort((a,b)=>Number(b[1].new)-Number(a[1].new)||b[1].hits.length-a[1].hits.length)
 const hits=new Set(items.flatMap(([,m])=>m.hits))
 const flagged=items.filter(([,m])=>m.flags.length).length
 const link=(url,label)=>'<a target="_blank" rel="noopener noreferrer" href="'+escape(url).replaceAll('"','&quot;')+'">'+escape(label)+' ↗</a>'
 const rows=items.map(([k,m])=>'<tr><td>'+(m.new?'<b>Added</b> ':'')+escape(k)+'<br>'+escape(m.kind)+'</td><td>'+escape(m.road)+'</td><td>'+
 m.hits.map(h=>'<a class="warn" href="#order'+h+'" onclick="event.preventDefault();document.getElementById(this.hash.slice(1)).scrollIntoView({block:\'center\'})">Possible restriction #'+h+'</a><br>').join('')+
 [...m.flags,...m.info].map(escape).join('<br>')+(!m.flags.length&&!m.hits.length&&!m.info.length?'Unverified':'')+'</td></tr>').join('')
 const signs=x.signs.map((s,j)=>[j+1,s]).sort(([a],[b])=>Number(hits.has(b))-Number(hits.has(a))).map(([h,s])=>
 '<div id="order'+h+'" class="record '+(hits.has(h)?'near':'')+'"><b>#'+h+' · '+escape(s.desc)+'</b> '+escape(s.notes)+
 '<br>'+escape(s.streets.filter(Boolean).join(' / '))+' · '+s.ft+' ft · facing '+escape(s.face||'unknown')+' · '+escape(s.location)+
 '<br>'+link(s.url,'DOT order '+s.order)+' · '+escape(s.code)+' · completed '+escape(s.date||'date unavailable')+'</div>').join('')
 host.innerHTML='<details '+(opened?'open':'')+'><summary>See evidence &nbsp; · &nbsp; <span class="'+(hits.size?'warn':'')+'">'+(hits.size?'Possible posted restriction':'Permission unverified')+'</span> · '+flagged+' lane checks · '+x.signs.length+' nearby signs</summary>'+
 '<div class="sources">'+link(x.map,'Google Maps satellite')+x.approaches.map(([name,url])=>link(url,'Street View · '+name)).join('')+link('https://www.nysenate.gov/legislation/laws/VAT/1160','NY turning rules §1160')+link('https://data.cityofnewyork.us/Transportation/Street-Sign-Work-Orders/qt6m-xctn','NYC DOT sign records')+'</div>'+
 '<p>Option '+(i+1)+' includes the retained movements below. '+(v.timing!=='stock'?'Proposed signal timing is unverified. ':'')+'The simulation score does not establish permission. Check vehicle type, hours, posted arrows and lane markings. Street View may show another roadway or an older image.</p>'+
 '<div class="scroll"><table><tr><th>Lane pair</th><th>Movement</th><th>Evidence to check</th></tr>'+rows+'</table></div>'+
 '<p class="fine">Lane checks use mapped turn type, direction and lane position as estimates. Signs and markings can override default positioning. Imported map links may be incomplete. '+x.closed.length+' closed street movements in the local graph.</p>'+
 '<b>NYC DOT · Manhattan records marked Current within 110 ft</b><p class="fine">Highlighted records match a possible turn ban by street, cross street and approximate facing (within 55°), or explicitly mention tunnel traffic. Other signs are nearby context. Coverage excludes unlocated records and other boroughs. Missing records do not establish permission.</p>'+
 (signs||'<p>No matching records in this search.</p>')+'</details>'
}

function check(x,i){
 const variants=evidence[x.n].variants
 return variants[variants.length===1?0:i+1].review
}
function hasSign(x){
 return x.alternatives.some((_,i)=>check(x,i).issues.some(m=>m.orders.length))
}
function riskLabel(x){
 if(hasSign(x))return '⚠ SIGN · '
 return x.alternatives.some((_,i)=>check(x,i).issues.length)?'⚠ CHECK · ':''
}
function banner(x,i){
 const review=check(x,i)
 if(!review.issues.length)return '<div class="unknown">Permission unverified · No automatic conflict detected</div>'
 const title=review.blocked?'Approval blocked':'Potentially illegal turn · '+review.status
 const lines=review.issues.map(m=>'<div><strong>'+(m.new?'Proposed':'Existing')+' · '+escape(m.movement)+'</strong> ('+escape(m.pair)+') — '+escape(m.reasons.join(' · '))+'</div>')
 return '<div class="risk '+(review.blocked||review.issues.some(m=>m.orders.length)?'high':'')+'"><strong>'+title+'</strong>'+lines.join('')+'</div>'
}
function renderGate(i){
 const review=check(r,i)
 const ack=review.issues.length&&!review.blocked
 $('gate').innerHTML=banner(r,i)+'<div class="flex"><button type="button" id="inspect">See evidence ↗</button>'+
 (ack?'<label><input type="checkbox" id="ack"> I checked these movement warnings and want to approve this option for simulation review.</label>':'')+'</div>'
 $('inspect').onclick=()=>{
   const details=$('evidence').querySelector('details')
   details.open=true
   details.scrollIntoView({block:'start'})
   details.querySelector('summary').focus({preventScroll:true})
 }
 const button=$('approve')
 button.disabled=review.blocked||!!ack
 if(ack)$('ack').onchange=()=>{button.disabled=!$('ack').checked}
}
