"""Staffed food businesses, finite farm harvests, clinic visits and requesters.

Recipe/care rates are fictional scenario units. No diagnostic or medical model
is implied by a completed care visit. Road movement is owned by shared C++.
"""
from collections import Counter,deque
from contextlib import nullcontext
from dataclasses import dataclass,asdict
from town_simulation import TownSimulation
from models import ResourceInventory
from resources import load_construction_catalog, material_load


@dataclass
class Business:
    site: str
    kind: str
    inputs: dict
    output: str | None
    rate_per_worker_hour: float
    targets: dict


class ServiceTown(TownSimulation):
    def configure_services(self,businesses):
        self.businesses={b.site:b for b in businesses}
        self.care_queue=deque();self.care_tasks=[];self.visits={}
        self.meal_queues={b.site:deque() for b in businesses if b.kind=='cafe'}
        self.meal_credit=Counter()
        self.meal_capacity=Counter()
        self.harvested=self.medical_sinks=0.0
        self.treated=self.meals_served=0
        self.requests=[]
        self.staff=Counter()
        self.resource_specs,self.truck_specs=load_construction_catalog()

    def _record_production(self, business, amount):
        pass

    def _resident_count(self, site):
        return self.sites[site]["building"].residents

    def request_visit(self,person_id,site,purpose):
        if purpose=='shopping':
            raise ValueError('Use request_shopping to reserve collection stock')
        return self._begin_visit(person_id,site,purpose)

    def _begin_visit(self,person_id,site,purpose):
        p=self.residents[person_id]
        if p.state not in ('home','work') or person_id in self.visits:
            return False
        if purpose not in ('care','meal','shopping') or site not in self.businesses:
            raise ValueError('Unknown service visit')
        if (purpose=='care' and self.businesses[site].kind!='clinic') or (purpose=='meal' and site not in self.meal_queues):
            raise ValueError('Site does not offer requested service')
        if purpose=='shopping' and self.businesses[site].kind!='market':
            raise ValueError('Shopping requires a market')
        origin=p.home if p.state=='home' else (p.worksite or p.workplace)
        if not self._travel_person(p,origin,site):
            return False
        self.visits[p.id]=dict(site=site,purpose=purpose,origin=origin,previous=p.state)
        p.state='visiting'
        return True

    def _travel_person(self, person, source, destination):
        self.transit.request_trip(person.id,self.sites[source]['walk_point'],self.sites[destination]['walk_point'])
        return True

    def incoming(self, site, resource):
        """Both collection and delivery satisfy the same outstanding demand."""
        freight = (self.jobs.incoming(site, resource) if hasattr(self.jobs, 'incoming') else
                   sum(j['amount'] for j in self.jobs.values() if j['destination']==site
                       and j['resource']==resource and j['stage']!='return'))
        return freight + sum(
            v['amount'] for v in self.visits.values() if v['purpose']=='shopping'
            and v['origin']==site and v['resource']==resource)

    def request_shopping(self, person_id, site, resource='food', target=3.0):
        p=self.residents[person_id]
        if p.state!='home' or person_id in self.visits:
            return False
        inventory=self.sites[p.home]['building'].inventory
        needed=inventory.shortage(resource,target,self.incoming(p.home,resource))
        source=self.sites[site]['building'].inventory
        amount=min(needed,3.0,source.amounts.get(resource,0))
        if amount<=0:return False
        # Routing must succeed before any stock is reserved.
        if not self._begin_visit(person_id,site,'shopping'):return False
        _,amount=source.consume(resource,amount)
        self.visits[person_id].update(resource=resource,amount=amount,picked_up=False)
        return True

    def _choose_shoppers(self):
        """Scenario adapter leaves collection decisions to its caller."""
        pass

    def _process_events(self):
        # Dispatch service events separately, preserving the existing commute
        # schedule and its retry semantics.
        import heapq
        service=[];regular=[]
        while self._events and self._events[0][0]<=self.time+1e-7:
            event=heapq.heappop(self._events)
            (service if event[2] in ('service_visit','service_return') else regular).append(event)
        for event in regular:heapq.heappush(self._events,event)
        super()._process_events()
        for _,_,kind,value in service:
            if kind=='service_return':self._leave_service(value);continue
            pid,site,purpose=value
            if not self.request_visit(pid,site,purpose) and self.time<self.work_end:
                self.schedule(self.time+60,'service_visit',(pid,site,purpose))

    def _depart(self,person,returning=False):
        if person.id in self.visits:
            person.return_due=returning
            return False
        from math import dist
        source,target=(person.workplace,person.home) if returning else (person.home,person.workplace)
        if dist(self.sites[source]['walk_point'],self.sites[target]['walk_point'])<1e-7:
            person.state='returning' if returning else 'commuting'
            self._arrive_person(person)
            return True
        return super()._depart(person,returning)

    def _arrive_person(self,p):
        if p.state=='visiting':
            visit=self.visits[p.id]
            if visit['purpose']=='shopping':
                if visit.get('cancelled'):
                    if visit['amount']:
                        self.sites[visit['site']]['building'].add_resource(visit['resource'],visit['amount'])
                    visit['amount']=0
                else:
                    visit['picked_up']=True
                self._leave_service(p.id)
            else:
                self._queue_service_arrival(p, visit)
            return
        if p.state=='visiting_return':
            visit=self.visits.pop(p.id)
            if visit['purpose']=='shopping' and visit['amount']:
                self.sites[visit['origin']]['building'].add_resource(visit['resource'],visit['amount'])
                self._note('shopping_delivered',person=p.id,site=visit['origin'],amount=visit['amount'])
            p.state=visit['previous']
            if p.state=='work':self._worker_resumed(p)
            if p.return_due and p.state=='work':
                self._return_after_visit(p)
            return
        super()._arrive_person(p)

    def _queue_service_arrival(self, person, visit):
        if visit['purpose'] == 'care':
            person.state = 'waiting_care'
            self.care_queue.append(person.id)
        else:
            person.state = 'waiting_meal'
            self.meal_queues[visit['site']].append(person.id)

    def _complete_service(self, pid):
        self._leave_service(pid)

    def _leave_service(self,pid):
        if pid not in self.visits:
            return
        p=self.residents[pid];visit=self.visits[pid]
        p.state='service_return_pending'
        try:
            if not self._travel_person(p,visit['site'],visit['origin']):
                self._defer_service_return(pid)
                return
        except (ValueError,RuntimeError):
            self._defer_service_return(pid)
            return
        p.state='visiting_return'

    def _worker_resumed(self,person):
        pass

    def _defer_service_return(self,pid):
        self.schedule(self.time+60,'service_return',pid)

    def _return_after_visit(self,person):
        if not self._depart(person,True):self.schedule(self.time+5,'retry_return',person.id)

    def _refresh_staff(self):
        # Legacy scenario adapter. Authored cities maintain attendance on events.
        self.staff=Counter(p.workplace for p in self.residents.values() if p.state=='work')

    def _economy(self,dt,*,households=True):
        self._refresh_staff()
        for b in self.businesses.values():
            inv=self.sites[b.site]['building'].inventory.amounts
            if b.output:
                amount=self.sites[b.site]['building'].inventory.produce(
                    b.inputs, {b.output: 1}, self.staff[b.site]*b.rate_per_worker_hour*dt/3600)
                self._record_production(b,amount)
                if b.output=='food':self.produced+=amount
                elif b.output=='grain':self.harvested+=amount
        if households:self._consume_households(dt)
        for site,queue in self.meal_queues.items():
            inv=self.sites[site]['building'].inventory.amounts
            self.meal_capacity[site]=min(self.staff[site],self.meal_capacity[site]+self.staff[site]*dt/60)
            for _ in range(min(len(queue),int(self.meal_capacity[site]+1e-9))):
                if inv.get('food',0)<1:break
                self._before_meal_served()
                pid=queue.popleft();self.sites[site]['building'].consume_resource('food',1)
                self.meal_capacity[site]=max(0,self.meal_capacity[site]-1)
                self.meals_served+=1;self.consumed+=1
                self.meal_credit[self.residents[pid].home]+=1
                self._note('meal_served',person=pid,site=site)
                self._complete_service(pid)
        for clinic in (b.site for b in self.businesses.values() if b.kind=='clinic'):
            inv=self.sites[clinic]['building'].inventory.amounts
            slots=min(4,self.staff[clinic])
            active=[t for t in self.care_tasks if t.get('site',clinic)==clinic]
            for pid in list(self.care_queue):
                if len(active)>=slots or inv.get('medicine',0)<1:break
                if self.visits.get(pid,{}).get('site',clinic)!=clinic:continue
                self.care_queue.remove(pid);self.sites[clinic]['building'].consume_resource('medicine',1);self.medical_sinks+=1
                task=dict(person=pid,site=clinic,remaining=120.0)
                self.care_tasks.append(task);active.append(task)
            for task in active[:slots]:
                task['remaining']-=dt
                if task['remaining']<=0:
                    self.care_tasks.remove(task);self.treated+=1
                    self._note('care_completed',person=task['person'],site=clinic)
                    self._complete_service(task['person'])

    def _before_meal_served(self):
        pass

    def _consume_households(self,dt):
        for sid,site in self.sites.items():
            n=self._resident_count(sid)
            if not n:continue
            inv=site['building'].inventory.amounts
            wanted=n*3*dt/86400
            credit=min(wanted,self.meal_credit[sid]);self.meal_credit[sid]-=credit
            wanted-=credit
            used=site['building'].inventory.consume('food',wanted)[1] if wanted>0 else 0
            self.consumed+=used;self.unmet+=wanted-used

    def _freight_transaction(self):
        store = getattr(self, 'relationship_store', None)
        return store.transaction() if store is not None else nullcontext()

    def _logistics(self):
        for site,(vid,finish,operation) in list(self.bay_active.items()):
            if finish>self.time+1e-8:continue
            v = self.fleet.vehicles[vid]
            job = self.jobs[vid]
            resource = job['resource']
            with self._freight_transaction():
                if operation == 'load':
                    if v.cargo.get(resource, 0):
                        raise ValueError('Loading would overwrite existing freight cargo')
                    v.cargo[resource] = job['amount']
                    self.jobs[vid] = dict(job, reserved=0, stage='outbound')
                else:
                    amount = v.cargo.get(resource, 0)
                    if amount != job['amount']:
                        raise ValueError('Freight delivery and cargo disagree')
                    ResourceInventory(v.cargo).transfer_to(self.sites[site]['building'].inventory, resource, amount)
                    self.jobs[vid] = dict(job, stage='return')
            v.phase = 'parked'
            if operation == 'unload':
                self.deliveries += 1
                self._note('unload', site=site, resource=resource, vehicle=vid)
            del self.bay_active[site]
        for site,queue in self.handling.items():
            if queue and site not in self.bay_active:
                vid,operation=queue.popleft();v=self.fleet.vehicles[vid];v.phase='handling'
                job=self.jobs[vid]
                # Rates are specific to the material handled, not the depot.
                rate={'food':10,'grain':15,'medicine':1}.get(job['resource'],5)
                self.bay_active[site]=(vid,self.time+5+job['amount']/rate,operation)
        for vid,job in list(self.jobs.items()):
            v=self.fleet.vehicles[vid]
            if v.phase!='parked':continue
            if job['stage']=='to_source':
                if v.site==job['source']:
                    self.jobs[vid]=dict(job,stage='loading');v.phase='queued_handling'
                    self.handling[v.site].append((vid,'load'))
                else:self.fleet.dispatch(vid,job['source'])
            elif job['stage']=='outbound':self.fleet.dispatch(vid,job['destination'])
            elif job['stage']=='return':
                if v.site==job['source']:del self.jobs[vid]
                else:self.fleet.dispatch(vid,job['source'])
        requests=[]
        self._choose_shoppers()
        outstanding=set()
        for sid,site in self.sites.items():
            targets=({'food':self._resident_count(sid)*3} if self._resident_count(sid) else {})
            if sid in self.businesses:targets.update(self.businesses[sid].targets)
            for resource,target in targets.items():
                available=site['building'].inventory.amounts.get(resource,0)
                incoming=self.incoming(sid,resource)
                needed=site['building'].inventory.shortage(resource,target,incoming)
                if available+incoming<target*.5 and needed>0:
                    requests.append(dict(site=sid,resource=resource,amount=needed))
        self.requests=requests
        for v in self.fleet.vehicles.values():
            if v.kind!='truck' or v.phase!='parked' or v.id in self.jobs or any(v.cargo.values()):continue
            for req in requests:
                key=(req['site'],req['resource'])
                if key in outstanding:continue
                suppliers=[b.site for b in self.businesses.values() if b.site!=req['site'] and (
                    b.output==req['resource'] or (req['resource']=='food' and b.kind=='market'))
                    and self.sites[b.site]['building'].inventory.amounts.get(req['resource'],0)>0]
                if self._resident_count(req['site']):
                    suppliers=[s for s in suppliers if self.businesses[s].kind=='market']
                if not suppliers:continue
                source=max(suppliers,key=lambda s:self.sites[s]['building'].inventory.amounts.get(req['resource'],0))
                inv=self.sites[source]['building'].inventory.amounts
                resource=self.resource_specs.get(req['resource'])
                truck=self.truck_specs.get(v.truck_spec_id)
                if resource is None or truck is None:continue
                amount=material_load(resource,truck,requested=min(v.capacity,req['amount']),available=inv[req['resource']])
                if amount<=0:continue
                with self._freight_transaction():
                    self.sites[source]['building'].consume_resource(req['resource'],amount)
                    self.jobs[v.id]=dict(source=source,destination=req['site'],resource=req['resource'],amount=amount,
                                          reserved=amount,stage='to_source')
                outstanding.add(key);break

    def _arrivals(self):
        self.fleet.observe()
        for vid in self.fleet.arrivals:
            v=self.fleet.vehicles[vid]
            if v.kind=='car':
                self._car_arrived(v)
            elif vid in self.jobs:
                job=self.jobs[vid]
                if job['stage']=='to_source':
                    self.jobs[vid]=dict(job,stage='loading');v.phase='queued_handling'
                    self.handling[v.site].append((vid,'load'))
                elif job['stage']=='outbound':
                    self.jobs[vid]=dict(job,stage='unloading');v.phase='queued_handling'
                    self.handling[v.site].append((vid,'unload'))
                elif job['stage']=='return':del self.jobs[vid]
        self.fleet.arrivals.clear()
        while self.transit.person_arrivals:
            self._arrive_person(self.residents[self.transit.person_arrivals.popleft()])

    def report(self):
        result=super().report()
        states=self.resident_state_counts()
        result['commuting']=sum(states[k] for k in ('commuting','returning','commuting_site','returning_company','visiting','visiting_return'))
        result['at_services']=states['waiting_care']+states['waiting_meal']
        result.update(treated=self.treated,clinic_waiting=len(self.care_queue),meals_served=self.meals_served,
                      harvested=self.harvested,outstanding_requests=len(self.requests))
        result['resource_balance_error']+=self.medical_sinks+sum(j.get('reserved',0) for j in self.jobs.values())+sum(v['amount'] for v in self.visits.values() if v['purpose']=='shopping')
        return result

    def checkpoint(self):
        if self.visits or self.care_queue or self.care_tasks or any(self.meal_queues.values()):
            raise ValueError('Service checkpoint requires completed visits')
        result=super().checkpoint()
        result['service_model']=dict(businesses=[asdict(b) for b in self.businesses.values()],
                                    meal_credit=dict(self.meal_credit),meal_capacity=dict(self.meal_capacity),requests=self.requests,medical_sinks=self.medical_sinks,
                                    harvested=self.harvested,treated=self.treated,meals_served=self.meals_served)
        return result

    @classmethod
    def from_checkpoint(cls,data):
        town=TownSimulation.from_checkpoint(data);town.__class__=cls
        model=data['service_model'];town.configure_services([Business(**b) for b in model['businesses']])
        town.meal_credit.update(model['meal_credit'])
        town.meal_capacity.update(model.get('meal_capacity',{}))
        town.requests=model.get('requests',[])
        for k in ('medical_sinks','harvested','treated','meals_served'):setattr(town,k,model[k])
        return town
