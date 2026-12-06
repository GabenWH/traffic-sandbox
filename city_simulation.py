"""Gameplay for authored cities, using the existing service/fleet/native engine.

Decisions live on a simulated-time event queue. update() never polls buildings,
residents or housing at the movement frequency. Geometry edits notify sync.
"""
from collections import Counter, deque, OrderedDict
from dataclasses import asdict
from types import MappingProxyType
from math import exp, isfinite, dist,ceil
from time import perf_counter

from building_operations import operation_for
from cim_decisions import CimDecisions, arrive_at_relaxation, finish_relaxation, schedule_off_time
from cim_policy import DecisionWeights
from cim_itinerary import CimItineraries
from cim_planning import CimAction, PlannerMode
from construction import building_access_points
from households import DAY, MONTH, Household, HousingMemory
from mobility import nearest_lane_position
from models import BuildablePhase
from persistent_fleet import FleetVehicle
from parking_layout import ensure_parking, parking_access
from town_services import Business, ServiceTown
from town_simulation import Resident
from transit import Bus, BusLine, BusStop
from vehicle import VehicleAppearance
from commute_schedule import CommutePolicy,DepartureLimits
from parking_trips import ParkingTrips
from gameplay_store import GameplayStore
from household_store import HouseholdStore
from driver_store import detach_vehicle_drivers
from resident_arrays import ResidentTable
from schedule_store import SQLiteEventQueue, CityScheduleValue, CityCommutePolicy
from freight_store import FreightJobs
from supply_store import (bind_building_inventories, check_building_inventories,
                          detach_inventories, detach_vehicle_cargo, sync_road_inventories)


_CURRENT_WORKPLACE = object()
_DEFAULT_DECISION_WEIGHTS = DecisionWeights()
_WEIGHTED_CIM_PLANNER = CimDecisions(None, mode=PlannerMode.WEIGHTED)


class CitySimulation(ServiceTown):
    work_start = CityScheduleValue('work_start')
    work_end = CityScheduleValue('work_end')
    _sequence = CityScheduleValue('sequence')
    commute_policy = CityCommutePolicy()

    @property
    def decision_weights(self):
        return self.cim_decisions.weights if self.cim_decisions is not None else _DEFAULT_DECISION_WEIGHTS

    def __init__(self, city, traffic=None, construction=None, *, commute_policy=None, cim_decisions=None):
        self.cim_decisions = cim_decisions if cim_decisions is not None else CimDecisions.from_environment()
        self._cim_pending = {}
        self._cim_executor = None
        self._cim_recovering = False
        self.cim_itineraries = CimItineraries(self)
        self.relationship_store = GameplayStore()
        self._closed = False
        try:
            self._initialize(city, traffic, construction, commute_policy)
        except BaseException:
            self.close()
            if hasattr(self, 'transit'):
                self.transit.traffic._before_native_discard = None
                self.transit.traffic._discard_native()
            raise

    def _initialize(self, city, traffic, construction, commute_policy):
        super().__init__(city, {}, [], traffic=traffic)
        self.household_store = HouseholdStore(self.relationship_store.connection)
        self.residents = ResidentTable(relationships=self.household_store, assign_workplace=self.assign_workplace)
        self.transit.bind_riding_store(self.relationship_store)
        self.fleet.relationship_store = self.relationship_store
        self.fleet.drivers = self.household_store.drivers
        self.configure_services([])
        self.jobs = FreightJobs(self.relationship_store, self.fleet, self.resource_specs)
        self.time = self.transit.time
        self.commute_policy=commute_policy or CommutePolicy()
        self._pending_departures=OrderedDict()
        self._inside_update=self._admitting_departure=False
        self._commute_departures=0
        self._departure_budget_epoch=None;self._departure_checks_left=0
        self.construction = construction
        self._resident_construction_started = bool(construction and construction.resident_workforce)
        self._workplaces = {}
        self._attendance = {}
        self._construction_sites = {}
        self._available_builders = set()
        self._construction_commitments = Counter()
        self._household_views = {}
        self.households = MappingProxyType(self._household_views)
        self._suspended_walkers = {}
        self._resuming_vehicles = {}
        self._resuming_buses = {}
        self._next_person = self._next_household = 0
        self._events = SQLiteEventQueue.for_city(self, self.relationship_store.connection)
        self._scheduled = self._events.scheduled
        self.scene_revision = 0
        self._building_signature = None
        self._access_times = {}
        self._homes = []
        self._occupancy = Counter()
        self._demand_counts = Counter()
        self._reservations = Counter()
        self._vacancy_candidates = {}
        self._candidate_cursor = 0
        self.counters = Counter(economy=0, housing=0, jobs=0, construction=0)
        self.imported_resources = 0.0
        self.resource_journal = Counter()
        self._last_economy = self._last_construction = self._last_construction_work = self.time
        self._last_household_economy = self.time
        self._construction_arrivals = []
        self.parking_trips = ParkingTrips(self)
        self._bind_arrivals()
        sync_road_inventories(self.relationship_store, self.city.roads)
        self.sync_buildings()
        self.configure_commutes(self.commute_policy)
        self.initial_resources = sum(amount for b in city.buildings for r,amount in b.inventory.amounts.items() if r in self._resource_types())
        state = city.gameplay_state
        if state:
            self._restore(state)
            if self.cim_decisions is not None:
                schedule_off_time(self)
        self.household_store.drivers.bind_city(self)
        city.gameplay = self
        self.transit.traffic._before_native_discard = self.capture_transport

    def configure_commutes(self,policy,learning=None):
        from commute_routing import BackgroundRoutes
        if self.fleet.routing is not None:self.fleet.routing.close()
        self.commute_policy=policy
        self.fleet.admission=DepartureLimits(policy)
        self.fleet.routing=BackgroundRoutes(self.city,speed_mph=self.transit.traffic.speed_mph,
            max_pending=policy.route_pending,submissions_per_update=policy.route_submissions,learning=learning)
        if hasattr(self,'parking_trips'):
            self.parking_trips._options.clear()
            self.parking_trips.wake_network()

    def _shift_end(self,p):
        return self.work_end+self.commute_policy.offset(p.id,p.workplace)

    def capture_transport(self):
        if not self.transit.engine._ptr:
            return
        from gameplay_persistence import dump_transport
        self._transport_backup = dump_transport(self.transit, set(self.fleet.vehicles)|set(self.transit.buses))

    def _bind_arrivals(self):
        self.transit.arrivals_listener = self._transport_arrived
        if self.construction is not None:
            if self.construction.road_vehicles is not self.transit.traffic:
                raise ValueError('Construction and town require the same road vehicle engine')
            self.transit.arrival_observer = self._construction_arrivals.extend

    def _transport_arrived(self,time):
        self.time=time
        self._arrivals()

    def _once(self, key, when, kind, value=None):
        return self._events.enqueue(when, kind, [key, value], once=True)

    def schedule(self,when,kind,value):
        # The base constructor creates a temporary queue before city setup.
        if isinstance(self._events, SQLiteEventQueue):
            return self._events.enqueue(when, kind, value)
        return super().schedule(when, kind, value)

    def cancel_event(self,key):
        return self._events.cancel_scheduled(key)

    def _wake_economy(self):
        if self.residents or self.businesses or self.jobs:
            self._once('economy', self.time+60, 'economy')

    def sync_buildings(self):
        signature = tuple((id(b), b.id, b.phase, b.residents, b.jobs, b.parking_lot_id, repr(b.operation)) for b in self.city.buildings)
        if signature == self._building_signature:
            return
        check_building_inventories(self.relationship_store, self.city.buildings)
        self._settle_households(self.time)
        self._settle_economy(self.time)
        ensure_parking(self.city)
        with self.relationship_store.transaction():
            self.household_store.register_sites(b.id for b in self.city.buildings)
            bind_building_inventories(self.relationship_store, self.city.buildings)
        self._building_signature = tuple((id(b), b.id, b.phase, b.residents, b.jobs, b.parking_lot_id,
                                          repr(b.operation)) for b in self.city.buildings)
        self.scene_revision += 1
        previous = set(self.businesses)
        lanes = [l for road in self.city.roads for l in road.lanes]
        self._homes = []
        self._workplaces = {}
        self._construction_sites = {}
        self._sync_workforce_mode()
        lots = {lot.id:lot for lot in self.city.parking_lots}
        roads_by_id={road.id:road for road in self.city.roads}
        access = {lot.id:parking_access(self.city, lot, roads_by_id) for lot in self.city.parking_lots}
        for b in self.city.buildings:
            role = operation_for(b)
            center = b.parcel.representative_point()
            lot = lots[b.parking_lot_id]
            position = access[lot.id]
            # Bus stops dock on the road at their own authored stop position.
            if role['role'] == 'bus_stop':
                position = min(building_access_points(self.city,b),key=lambda p:dist(p.point,center),default=None)
            site = dict(building=b,road_position=position,walk_point=center,
                        parking_lot=lot,parking_capacity=lot.capacity)
            self.sites[b.id] = site
            self.handling.setdefault(b.id,deque())
            if b.phase == BuildablePhase.UNDER_CONSTRUCTION and self.construction:
                self._construction_sites[b.id]=b.construction_workers
                if self.construction.resident_workforce:b.assigned_workers=self.staff[b.id]
            if b.phase != BuildablePhase.OPERATIONAL:
                continue
            if b.jobs:self._workplaces[b.id]=b.jobs
            if role['role'] == 'home' and b.residents:
                self._homes.append(b.id)
            elif role['role'] != 'bus_stop':
                self.businesses[b.id] = Business(b.id,role['role'],role['inputs'],role['output'],role['rate'],role['targets'])
                if role['role']=='cafe':self.meal_queues.setdefault(b.id,deque())
            if role['role']=='bus_stop' and position is not None and b.id not in self.transit.stops:
                self.transit.add_stop(BusStop(b.id,position,center))
        active = {b.id for b in self.city.buildings if b.phase == BuildablePhase.OPERATIONAL}
        for sid in list(self.businesses):
            if sid not in active:
                del self.businesses[sid]
        # Retain removed addresses while people/cargo still refer to them.
        self._active_sites = active
        closed=previous-set(self.businesses)
        for pid,visit in list(self.visits.items()):
            if visit['previous'] == 'cim_itinerary' and not self._service_open(visit['site'], visit['purpose']):
                self.cancel_itinerary_service(pid)
                continue
            if visit['site'] not in closed:continue
            visit['cancelled']=True
            p=self.residents[pid]
            if p.state == 'relaxing' and visit['purpose'] == 'relaxation':
                self.cancel_event(f'cim_relaxation_end:{pid}')
                self._note('leisure_interrupted', person=pid, reason='venue_closed', site=visit['site'])
                self._leave_service(pid)
                continue
            if p.state in ('waiting_meal','waiting_care','service_return_pending'):
                for queue in self.meal_queues.values():
                    if pid in queue:queue.remove(pid)
                if pid in self.care_queue:self.care_queue.remove(pid)
                self.care_tasks[:]=[t for t in self.care_tasks if t['person']!=pid]
                self._leave_service(pid)
        self._access_times.clear()
        self.parking_trips.sync_access()
        self.assign_jobs()
        for p in self.residents.values():
            if p.worksite and p.state=='work' and (p.worksite not in self._construction_sites or p.workplace not in self._workplaces):
                self._safe_depart(p,True)
        if self._available_builders:self._once('builders',self.time,'builders')
        for hid in self.households:
            self._once('changed:'+hid, self.time+60+(int(hid.split('-')[-1])%60), 'assess_changed', hid)
        self._refresh_occupancy()
        self._wake_economy()
        if self.construction and (any(b.phase == BuildablePhase.UNDER_CONSTRUCTION for b in self.city.buildings)
                                  or self.construction.road_deconstruction_jobs):
            self._once('construction',self.time+1,'construction')

    def _sync_workforce_mode(self):
        if self.construction is None:return
        self._resident_construction_started = self._resident_construction_started or (bool(self.residents) and any(b.phase==BuildablePhase.OPERATIONAL and operation_for(b)['role']=='construction_company' for b in self.city.buildings))
        enabled=self._resident_construction_started
        if enabled and not self.construction.resident_workforce:
            for building in self.city.buildings:
                if building.phase==BuildablePhase.UNDER_CONSTRUCTION:
                    building.assigned_workers=self.staff[building.id]
        self.construction.resident_workforce=enabled

    def _resident_count(self, site):
        return self._demand_counts[site]

    def _refresh_occupancy(self):
        self._occupancy=Counter();self._demand_counts=Counter();self._reservations=Counter()
        for home, destination, count in self.household_store.occupancy():
            self._occupancy[home] += count
            if destination:
                self._reservations[destination] += count
            else:
                self._demand_counts[home] += count
        for b in self.city.buildings:b.occupants=self._occupancy[b.id]
        self._vacancy_candidates = {
            size: [sid for sid in self._homes
                   if self.sites[sid]['building'].residents - self._occupancy[sid] - self._reservations[sid] >= size]
            for size in range(1, 5)
        }

    def vacancy(self, home):
        if home not in self._homes:
            return 0
        capacity=self.sites[home]['building'].residents
        return max(0, capacity - self.household_store.committed(home))

    def _install_household(self, household, people, vehicle=None):
        """Register a complete household before publishing live Python handles."""
        people = list(people)
        for person in people:
            if person._table is not None or person.id in self.residents:
                raise ValueError('Resident already belongs to a household')
            # Validate detached fields before switching them to query-backed views.
            for field in self.residents.columns:
                self.residents._encode(field, getattr(person, field))
        with self.relationship_store.transaction():
            for site in (household.home, household.moving_to):
                if site is None:
                    continue
                if site not in self.sites:
                    raise ValueError('Household refers to an unknown site')
                capacity = self.sites[site]['building'].residents
                if self.household_store.committed(site) + len(people) > capacity:
                    raise ValueError('Housing capacity exceeded')
            self.household_store.add(household, people)
            if vehicle is not None:
                try:
                    self.fleet.add(vehicle)
                except BaseException:
                    if self.fleet.vehicles.get(vehicle.id) is vehicle:
                        del self.fleet.vehicles[vehicle.id]
                        self.fleet.rebuild_indexes()
                    raise
        for person in people:
            self.residents._insert(person.id, person)
        household.bind(self.household_store)
        self._household_views[household.id] = household

    def invite_household(self, home, size=4, *, car=False):
        self._settle_households(self.time)
        self._settle_economy(self.time)
        if isinstance(size,bool) or not isinstance(size,int) or size<1 or size>4 or self.vacancy(home)<size:
            raise ValueError('Household needs 1..4 people and a suitable housing vacancy')
        hid = f'household-{self._next_household}'
        members = list(range(self._next_person, self._next_person + size))
        people = [Resident(pid, home, i < max(1, int(size*.6)), mode='bus', workplace=None)
                  for i, pid in enumerate(members)]
        h = Household(hid, home, members, memory=HousingMemory(updated_at=self.time))
        vehicle = None
        if car and self.sites[home]['road_position'] is not None:
            vehicle = FleetVehicle('car-'+hid, 'car', home, driver=members[0])
            people[0].mode = 'car'
        self._install_household(h, people, vehicle)
        self._next_person += size
        self._next_household += 1
        if vehicle is not None:
            self.initial_fuel += vehicle.fuel_liters
        self._sync_workforce_mode()
        self._refresh_occupancy();self.assign_jobs();self._wake_economy()
        h.last_score=self.desirability(h,home)
        self._once('care:'+hid,self.time+MONTH+(len(self.households)%3600),'choose_care',h.members[0])
        self._once('assess:'+hid,self.time+MONTH+(len(self.households)%3600),'assess',hid)
        self._note('household_invited',household=hid,home=home,size=size)
        return h

    def assign_jobs(self):
        self.counters['jobs']+=1
        inputs = self.household_store.assignment_inputs()
        assigned = Counter(site for _, site in inputs.values() if site in self._workplaces)
        workday = (self.commute_policy, self.work_start, self.work_end)
        for p in self.residents.values():
            if not p.worker:
                continue
            home, previous = inputs[p.id]
            workplace = previous
            if workplace not in self._workplaces:
                if p.state == 'work' and workplace in self.sites:
                    p.return_due = True
                    self._safe_depart(p, True)
                    continue
                if p.state not in ('home', 'relocating_pending', 'relocating_arrived'):
                    p.return_due = True
                    continue
                workplace = None
            if workplace is None:
                if self._choose_workplace(p, home, assigned, workday):
                    continue
            if workplace != previous:
                self.household_store.set_assignment(p.id, 'workplace', workplace)
                self._schedule_shift(p, previous_workplace=previous, workplace=workplace, workday=workday)
            elif workplace is not None:
                self._schedule_shift(p, workplace=workplace, workday=workday)
        for p in self.residents.values():
            day=int(self.time//DAY);lunch=day*DAY+12*3600+(p.id%4)*900
            if lunch<=self.time:lunch+=DAY;day+=1
            self._once(f'meal:{p.id}:{day}',lunch,'choose_meal',p.id)
        if self.cim_decisions is not None:
            schedule_off_time(self)
        if self.residents:self._once('jobs',self.time+DAY,'jobs')

    @property
    def _cim_policy(self):
        return self.cim_decisions or _WEIGHTED_CIM_PLANNER

    def _choose_site(self, decision, person, origin, ranked, apply, *, recovery, facts=None,
                     retries=False, special=False):
        """Give both planners the same ranked, engine-authored destinations."""
        ranked = tuple(ranked)
        if not ranked:
            return False
        actions = tuple(CimAction(str(i), decision if site is not None else 'stay',
                                  self.sites[site]['building'].name[:60] if site is not None else 'Keep current home',
                                  travel_minutes=round(
                                      self.travel_seconds(self.sites[origin]['walk_point'],
                                                          self.sites[site]['walk_point']) / 60, 2)
                                  if site is not None and isfinite(cost) else 0, target=site)
                        for i, (site, cost) in enumerate(ranked))
        weighted = actions[0].id

        def execute(plan):
            return apply(plan[0].target)

        self._cim_policy.decide(self, decision, (person.id,), dict(origin=origin, **(facts or {})),
                                actions, (weighted,), execute, recovery=recovery, special=special,
                                weighted_alternates=tuple((option.id,) for option in actions[1:]) if retries else (),
                                scores=[score if isfinite(score) else None for _, score in ranked],
                                trace=self.cim_decisions is not None and not self.cim_decisions.replay_leisure)
        return True

    def _choose_workplace(self, person, home, assigned=None, workday=None):
        if not person.worker or person.state not in ('home', 'relocating_pending', 'relocating_arrived'):
            return False
        previous = person.workplace
        if previous in self._workplaces:
            return False
        if assigned is None:
            assigned = Counter(site for _, site in self.household_store.assignment_inputs().values())
        origin = self.sites[home]['walk_point']
        weights = self.decision_weights
        ranked = sorted(((sid, self._site_cost(origin, sid, weights.job_travel,
                            weights.job_quality_bonus * operation_for(self.sites[sid]['building'])['quality']
                            if weights.job_quality_bonus else 0))
                         for sid in self._workplaces if assigned[sid] < self._workplaces[sid]),
                        key=lambda item: item[1])

        def apply(site):
            if (not person.worker or person.state not in ('home', 'relocating_pending', 'relocating_arrived')
                    or person.home != home or person.workplace != previous or site not in self._workplaces):
                return False
            if self.household_store.assigned_count(site, person.id) >= self._workplaces[site]:
                return False
            self.household_store.set_assignment(person.id, 'workplace', site)
            assigned[site] += 1
            self._schedule_shift(person, previous_workplace=previous, workplace=site, workday=workday)
            return True

        return self._choose_site('job', person, home, ((sid, cost) for sid, cost in ranked if isfinite(cost)),
                                 apply, recovery=['cim_job_retry', person.id], retries=True,
                                 special=previous is not None,
                                 facts=dict(goal='Find paid work', previous_workplace=previous))

    def _schedule_shift(self, p, *, previous_workplace=None, workplace=_CURRENT_WORKPLACE, workday=None):
        if workplace is _CURRENT_WORKPLACE:
            workplace = p.workplace
        today = int(self.time // DAY)
        leave_key = f'leave:{p.id}:{today}'
        return_key = f'return:{p.id}:{today}'
        changed = previous_workplace is not None and previous_workplace != workplace
        if not changed and (self._events.has_shift_pair(leave_key, return_key)
                            or self._awaiting_commute_admission(p.id)):
            return
        policy, start_hour, end_hour = workday or (self.commute_policy, self.work_start, self.work_end)
        if changed:
            for day in range(max(0, today-1), today+2):
                self.cancel_event(f'leave:{p.id}:{day}')
                self.cancel_event(f'return:{p.id}:{day}')
            # A home-bound planner can still be waiting for the previous employer.
            # An admitted journey keeps its employer until the resident returns home.
            self._pending_departures.pop(p.id, None)
            self.cancel_event('retry_leave:' + str(p.id))
            plan = self.parking_trips.plans.get(p.id)
            if plan and plan.get('purpose') == 'commute' and plan['destination'] == previous_workplace:
                self.parking_trips.plans.pop(p.id)
            wait = self.parking_trips.waits.get(p.id)
            if wait and wait['kind'] == 'commute' and not wait['returning']:
                self.parking_trips.resolved(p.id)
        if workplace is None:
            return
        offset = policy.offset(p.id, workplace)
        day = today
        if self.time >= today*DAY + end_hour + offset or self._events.last_shift_day(p.id) >= today:
            day += 1
        start = day*DAY + start_hour + offset
        end = day*DAY + end_hour + offset
        self._once(f'leave:{p.id}:{day}', max(self.time, start), 'leave', p.id)
        self._once(f'return:{p.id}:{day}', end, 'return_person', p.id)

    def travel_seconds(self, origin, destination):
        key=(tuple(origin),tuple(destination))
        if key not in self._access_times:
            try:self._access_times[key]=self.transit.journey_path(origin,destination).cost
            except ValueError:self._access_times[key]=float('inf')
        return self._access_times[key]

    def _site_cost(self, origin, site, travel_weight, bonus=0):
        seconds = self.travel_seconds(origin, self.sites[site]['walk_point'])
        return seconds / 60 * travel_weight - bonus if isfinite(seconds) else float('inf')

    def desirability(self, household, home):
        site=self.sites[home];point=site['walk_point'];b=site['building']
        def access(targets):
            seconds=min((self.travel_seconds(point,self.sites[t]['walk_point']) for t in targets),default=float('inf'))
            return 100*exp(-seconds/1800)
        food=[sid for sid,biz in self.businesses.items() if biz.kind in ('market','cafe')
              and self.sites[sid]['building'].inventory.amounts.get('food',0)>0]
        clinics=[sid for sid,biz in self.businesses.items() if biz.kind=='clinic'
                 and self.staff[sid]>0 and self.sites[sid]['building'].inventory.amounts.get('medicine',0)>0]
        workplaces=[self.residents[pid].workplace for pid in household.members if self.residents[pid].workplace in self.businesses]
        commute=sum(access([sid]) for sid in workplaces)/len(workplaces) if workplaces else 40
        return self.decision_weights.housing_score(operation_for(b)['quality'], access(food), commute, access(clinics))

    def assess_household(self,hid):
        h=self.households[hid];self.counters['housing']+=1
        if h.moving_to:return
        score=self.desirability(h,h.home);h.last_score=score
        threshold=h.memory.value_at(self.time)
        h.memory.observe(score,self.time)
        candidates=self._vacancy_candidates.get(len(h.members),[])
        # Rotate a bounded batch, so large cities do not perform all pairs searches.
        if candidates:
            start=self._candidate_cursor%len(candidates);self._candidate_cursor+=32
            candidates=[candidates[(start+i)%len(candidates)] for i in range(min(32,len(candidates)))]
            candidates=[sid for sid in candidates if sid!=h.home]
            if not candidates:return
            ranked = sorted(((sid, self.desirability(h, sid)) for sid in candidates),
                            key=lambda option: option[1], reverse=True)
            origin = h.home
            point = self.sites[origin]['walk_point']
            eligible = [(sid, value) for sid, value in ranked if value > score + threshold
                        and isfinite(self.travel_seconds(point, self.sites[sid]['walk_point']))]
            if not eligible:
                return

            def apply(site):
                if h.home != origin or h.moving_to or any(self.residents[pid].state != 'home' for pid in h.members):
                    return False
                if site is not None:
                    try:
                        self.relocate(hid, site)
                    except ValueError:
                        return False
                return True

            self._choose_site('housing', self.residents[h.members[0]], origin, [*eligible, (None, score)], apply,
                              recovery=['assess_changed', hid], facts=dict(household_size=len(h.members),
                                                                           goal='Find a better home'))

    def relocate(self,hid,target):
        self._settle_households(self.time)
        self._settle_economy(self.time)
        h=self.households[hid]
        if h.moving_to or target==h.home or self.vacancy(target)<len(h.members):
            raise ValueError('Relocation needs an unreserved housing vacancy')
        if any(self.residents[pid].state!='home' for pid in h.members):
            raise ValueError('Household must be together at home to begin moving')
        source=self.sites[h.home];destination=self.sites[target]
        if not isfinite(self.travel_seconds(source['walk_point'],destination['walk_point'])):
            raise ValueError('No route to relocation home')
        home = h.home
        members = h.members
        stock = source['building'].inventory.amounts
        initial_food = stock.get('food', 0)
        fraction = len(members) / max(1, self._occupancy[home])
        food = initial_food * fraction
        credit = self.meal_credit[home] * len(members) / max(1, self._resident_count(home))
        with self.relationship_store.transaction():
            self.household_store.begin_move(hid, target)
            stock['food'] = initial_food - food
            for pid in members:
                self._once('move:'+str(pid), self.time, 'move_person', pid)
        h.cargo['food'] = food
        h.meal_credit = credit
        self.meal_credit[home] -= credit
        for pid in members:
            self.residents[pid].state = 'relocating_pending'
        self._refresh_occupancy()
        self._note('relocation_started',household=hid,source=h.home,destination=target)

    def _move_person(self,pid):
        p=self.residents[pid];h=self.households[self.household_store.resident_value(pid, 'household')]
        if not h.moving_to:return
        try:
            if p.car_id:
                admitted=self.fleet.dispatch(p.car_id,h.moving_to)
            else:
                self.transit.request_trip(pid,self.sites[h.home]['walk_point'],self.sites[h.moving_to]['walk_point'])
                admitted=True
        except (ValueError,RuntimeError):admitted=False
        if admitted:p.state='relocating'
        else:
            delay=.25 if self.fleet.last_dispatch_status=='planning' else 60
            self._once('move:'+str(pid),self.time+delay,'move_person',pid)

    def _arrive_person(self,p):
        if p.state == 'cim_itinerary':
            return
        if self.parking_trips.person_arrived(p):
            return
        self._settle_economy(self.time)
        if p.state=='relocating' or (p.state=='visiting_return' and self.visits.get(p.id,{}).get('purpose')=='shopping'):
            self._settle_households(self.time)
        if p.state=='relocating':
            h=self.households[self.household_store.resident_value(p.id, 'household')]
            with self.relationship_store.transaction():
                complete = self.household_store.record_arrival(h.id, p.id)
                if complete:
                    home = h.moving_to
                    self.household_store.finish_move(h.id)
                    for resource, amount in h.cargo.items():
                        if amount > 0:
                            self.sites[home]['building'].inventory.add(resource, amount)
            if complete:
                self.meal_credit[home] += h.meal_credit
                h.meal_credit = 0
                h.cargo.clear()
                h.memory.moved(self.time)
                for pid in h.members:
                    self.residents[pid].state = 'home'
                self._refresh_occupancy()
                self._note('relocation_completed', household=h.id, home=home)
            else:
                p.state = 'relocating_arrived'
            return
        if p.state=='returning_company':
            p.worksite=None;p.state='work'
            if p.return_due or p.workplace not in self._workplaces:
                self._safe_depart(p,True)
            else:self._set_attendance(p,True)
            return
        if p.state=='commuting_site':
            p.state='work'
            if p.return_due or p.worksite not in self._construction_sites or p.workplace not in self._workplaces:
                self._safe_depart(p,True)
            else:self._set_attendance(p,True)
            return
        if p.state=='commuting':
            p.state='work';self._set_attendance(p,not p.return_due);self.workers_arrived+=1;self._note('worker_arrived',person=p.id,site=p.workplace)
            if p.return_due:self._safe_depart(p,True)
            return
        if p.state=='returning':
            p.state='home';p.return_due=False
            if p.workplace not in self._workplaces:
                self.household_store.set_assignment(p.id, 'workplace', None)
            return
        if p.state=='visiting' and self.visits.get(p.id,{}).get('cancelled') and self.visits[p.id]['purpose']!='shopping':
            self._leave_service(p.id)
            return
        if p.state == 'visiting' and self.visits.get(p.id, {}).get('purpose') == 'relaxation':
            arrive_at_relaxation(self, p, self.visits[p.id])
            return
        super()._arrive_person(p)
        if p.state=='home' and p.worker and p.workplace in self._workplaces:
            self._schedule_shift(p)
        elif p.state=='work' and p.worksite and (p.worksite not in self._construction_sites or p.workplace not in self._workplaces):
            self._safe_depart(p,True)

    def _depart(self,p,returning=False):
        if returning and p.worksite and p.id not in self.visits:
            self.transit.request_trip(p.id,self.sites[p.worksite]['walk_point'],self.sites[p.workplace]['walk_point'])
            self._construction_commitments[p.worksite]=max(0,self._construction_commitments[p.worksite]-1)
            p.state='returning_company'
            if self._available_builders:self._once('builders',self.time,'builders')
            return True
        if p.mode=='car' and p.id not in self.visits:
            source,target=(p.workplace,p.home) if returning else (p.home,p.workplace)
            if self.parking_trips.start(p,source,target,purpose='commute',returning=returning):
                p.state='returning' if returning else 'commuting'
                return True
            return False
        if self.cim_decisions is not None and not returning and p.mode == 'bus' and p.id not in self.visits:
            source = self.sites[p.home]['walk_point']
            target = self.sites[p.workplace]['walk_point']
            try:
                self.transit.request_trip(p.id, source, target, require_bus=True)
            except ValueError:
                # A departure may be admitted after service changes. Replan with walking available.
                pass
            else:
                p.state = 'commuting'
                return True
        return super()._depart(p,returning)

    def _travel_person(self,person,source,destination):
        if self.visits.get(person.id, {}).get('purpose') == 'relaxation':
            self.transit.request_trip(person.id, self.sites[source]['walk_point'],
                                      self.sites[destination]['walk_point'], allow_bus=False)
            return True
        if person.mode=='car' and person.car_id in self.fleet.vehicles:
            self.fleet.last_dispatch_status=None
            return self.parking_trips.start(person,source,destination)
        return super()._travel_person(person,source,destination)

    def _car_arrived(self,vehicle):
        driver = self.residents.get(vehicle.driver)
        if driver is not None and driver.state == 'cim_itinerary':
            return
        if not self.parking_trips.car_arrived(vehicle):
            super()._car_arrived(vehicle)

    def _dispatch_builders(self):
        if not self._available_builders or not self.construction:return
        committed=self._construction_commitments
        retry_needed=False
        for pid in tuple(self._available_builders):
            p=self.residents[pid]
            if p.state!='work' or p.return_due or p.worksite:
                self._available_builders.discard(pid);continue
            company = p.workplace
            origin = self.sites[company]['walk_point']
            ranked = sorted(((sid, self.travel_seconds(origin, self.sites[sid]['walk_point']))
                             for sid, slots in self._construction_sites.items() if committed[sid] < slots),
                            key=lambda item: item[1])
            if ranked and not self._choose_builder_site(p, company, ranked):
                retry_needed = True
        if retry_needed:self._once('builders',self.time+60,'builders')

    def _choose_builder_site(self, person, company, ranked):
        dispatched = False

        def apply(site):
            nonlocal dispatched
            pid = person.id
            if (person.state != 'work' or person.return_due or person.worksite
                    or person.workplace != company or self._construction_commitments[site] >=
                    self._construction_sites.get(site, 0)):
                return False
            try:
                self.transit.request_trip(pid, self.sites[company]['walk_point'], self.sites[site]['walk_point'])
            except (ValueError, RuntimeError):
                return False
            self._set_attendance(person, False)
            person.worksite = site
            person.state = 'commuting_site'
            self._construction_commitments[site] += 1
            self._note('builder_dispatched', person=pid, company=company, site=site)
            dispatched = True
            return True

        self._choose_site('construction_site', person, company, ranked, apply, recovery=['builders', None],
                          retries=True)
        return dispatched or f'cim_choice:construction_site:{person.id}' in self._cim_pending

    def _safe_depart(self,p,returning=False):
        return self._departure_attempt(p,returning)[0]

    def _awaiting_commute_admission(self, person_id):
        pending = self._pending_departures.get(person_id)
        if pending is not None and not pending[0]:
            return True
        wait = self.parking_trips.waits.get(person_id)
        return wait is not None and wait['kind'] == 'commute' and not wait['returning']

    def _departure_service_day(self, person):
        day = int(self.time // DAY)
        # A shift that started yesterday can admit a commuter after midnight.
        if day and self.time < (day-1)*DAY + self._shift_end(person):
            return day-1
        return day

    def _departure_attempt(self,p,returning=False):
        """Return this attempt's result; another vehicle's status is irrelevant."""
        self._settle_economy(self.time)
        if p.workplace is None:return False,'unavailable'
        if not returning and p.state!='home':return False,'unavailable'
        if self._inside_update and not self._admitting_departure:
            self.parking_trips.resolved(p.id)
            self._pending_departures[p.id]=(returning,self.time)
            return False,'planning'
        was_work=p.state=='work'
        parking_attempt=p.mode=='car' and not (returning and p.worksite and p.id not in self.visits)
        if parking_attempt:self.fleet.last_dispatch_status=None
        try:success=self._depart(p,returning)
        except (ValueError,RuntimeError,KeyError):
            success=False
            status='inaccessible' if parking_attempt else 'route_failed'
        else:
            status=(self.fleet.last_dispatch_status or 'inaccessible') if parking_attempt else ('walked' if success else 'route_failed')
        if success and not returning:
            # Admission includes the first walk to a parked car. A planner waiting
            # for capacity or a route has not left home and can still be reassigned.
            self._events.mark_shift(p.id, self._departure_service_day(p))
        if (success and was_work) or returning:self._set_attendance(p,False)
        if not success and not self._admitting_departure:
            if parking_attempt and status in ('full','inaccessible','no_fuel'):
                self.parking_trips.defer(p.id,'commute',returning,reason=status)
                return False,status
            retry='retry_site_return' if returning and p.worksite and not p.return_due else ('retry_return' if returning else 'retry_leave')
            self._once(retry+':'+str(p.id),self.time+60,retry,p.id)
        return success,status

    def _service_departures(self,epoch):
        self.parking_trips.wake_capacity()
        if epoch!=self._departure_budget_epoch:
            self._departure_budget_epoch=epoch;self._departure_checks_left=self.commute_policy.checks_per_update
        limits=self.fleet.admission
        for _ in range(min(len(self._pending_departures),self._departure_checks_left)):
            if not limits.available(self.time):break
            self._departure_checks_left-=1
            pid,(returning,ready)=self._pending_departures.popitem(last=False)
            p=self.residents.get(pid)
            if p is None or p.workplace is None:
                self.parking_trips.resolved(pid)
                continue
            if returning and p.state!='work':
                if p.state=='home':p.return_due=False
                continue
            if not returning and (p.state!='home' or p.workplace not in self._workplaces or self.time%DAY>=self._shift_end(p)):
                if p.state=='home' and p.workplace in self._workplaces and self.time%DAY>=self._shift_end(p):
                    self.parking_trips.unmet(pid,p.workplace,'shift_ended',since=ready)
                else:self.parking_trips.resolved(pid)
                continue
            if ready>self.time+1e-8:
                self._pending_departures[pid]=(returning,ready);continue
            self._admitting_departure=True
            try:success,status=self._departure_attempt(p,returning)
            finally:self._admitting_departure=False
            if success:
                self.parking_trips.resolved(pid)
                if p.mode!='car' or status!='departed':limits.consume(self.time)
                self._commute_departures+=1
            else:
                if status in ('full','inaccessible','no_fuel'):
                    self.parking_trips.defer(pid,'commute',returning,reason=status)
                else:self._pending_departures[pid]=(returning,self.time+.25)

    def _worker_resumed(self,person):
        self._set_attendance(person,not person.return_due)

    def _return_after_visit(self,person):
        self._safe_depart(person,True)

    def _defer_service_return(self,pid):
        person=self.residents[pid]
        if (person.mode=='car' and person.car_id in self.fleet.vehicles
                and self.fleet.last_dispatch_status in ('full','inaccessible','no_fuel')):
            self.parking_trips.defer(pid,'service_return')
            return
        self._once('service_return:'+str(pid),self.time+60,'service_return',pid)

    def _settle_construction(self,time):
        elapsed=time-self._last_construction_work
        if self.construction and elapsed>1e-8:
            self.construction._advance_work(self.city,elapsed)
            self._last_construction_work=time

    def _set_attendance(self,person,present):
        self._settle_construction(self.time)
        self._available_builders.discard(person.id)
        old=self._attendance.pop(person.id,None)
        if old is not None:
            self.staff[old]=max(0,self.staff[old]-1)
            if old in self.sites:self.sites[old]['building'].assigned_workers=self.staff[old]
        location=person.worksite or person.workplace
        if present and location in (self._construction_sites if person.worksite else self._workplaces):
            self._attendance[person.id]=location
            self.staff[location]+=1
            self.sites[location]['building'].assigned_workers=self.staff[location]
            if not person.worksite and location in self.businesses and self.businesses[location].kind=='construction_company':
                self._available_builders.add(person.id)
                self._once('builders',self.time,'builders')

    def _settle_economy(self,time):
        self._settle_construction(time)
        elapsed=time-self._last_economy
        if elapsed>1e-8:
            self._last_economy=time
            self._economy(elapsed)

    def _begin_visit(self,person_id,site,purpose):
        self._settle_economy(self.time)
        p=self.residents[person_id];work=p.workplace if p.state=='work' else None
        result=super()._begin_visit(person_id,site,purpose)
        if result and work is not None:self._set_attendance(p,False)
        return result

    def _refresh_staff(self):
        # Updated only on resident arrivals/departures and restored from residents.
        pass

    def _choose_shoppers(self):
        markets = [sid for sid, business in self.businesses.items() if business.kind == 'market'
                   and self.sites[sid]['building'].inventory.amounts.get('food', 0) > 0]
        if not markets:
            return
        weights = self.decision_weights
        market_stock = {sid: self.sites[sid]['building'].inventory.amounts['food'] for sid in markets}
        supplied_homes = set()
        for _, home, members in self.household_store.households_at_home():
            if home in supplied_homes:
                continue
            target = self._resident_count(home) * 3
            stock = self.sites[home]['building'].inventory
            if stock.amounts.get('food', 0) + self.incoming(home, 'food') >= target * weights.shopping_fill_fraction:
                supplied_homes.add(home)
                continue
            shopper = next((pid for pid in members if self.residents[pid].state == 'home'), None)
            if shopper is None:
                continue
            self._choose_market(self.residents[shopper], home, target, market_stock)

    def _choose_market(self, person, home, target, market_stock):
        weights = self.decision_weights
        origin = self.sites[home]['walk_point']
        ranked = sorted(((sid, self._site_cost(origin, sid, weights.market_travel,
                                             weights.market_stock_bonus * amount))
                         for sid, amount in market_stock.items()), key=lambda item: item[1])

        def apply(site):
            if (person.state != 'home' or person.home != home or site not in self.businesses
                    or self.businesses[site].kind != 'market'):
                return False
            stock = self.sites[home]['building'].inventory
            if stock.amounts.get('food', 0) + self.incoming(home, 'food') >= target * weights.shopping_fill_fraction:
                return False
            try:
                return self.request_shopping(person.id, site, 'food', target)
            except (ValueError, RuntimeError):
                return False

        self._choose_site('shopping', person, home, ranked, apply, recovery=['cim_shopping_retry', person.id],
                          retries=True, facts=dict(resource='food', household_target=target))

    def _economy(self,dt):
        super()._economy(dt,households=False)
        self.counters['economy']+=1

    def _before_meal_served(self):
        self._settle_households(self.time)

    def _settle_households(self,time):
        dt=time-self._last_household_economy
        if dt<=1e-8:return
        self._last_household_economy=time
        self._consume_households(dt)
        for hid, member_count in self.household_store.moving_families():
            h = self.households[hid]
            need = member_count * 3 * dt / DAY
            credit = min(need, h.meal_credit)
            h.meal_credit -= credit
            need -= credit
            used = min(need, h.cargo.get('food', 0))
            h.cargo['food'] = h.cargo.get('food', 0) - used
            self.consumed += used
            self.unmet += need - used

    def _run_event(self,kind,value):
        key,value=value;self.cancel_event(key)
        if kind=='economy':
            self._settle_households(self.time)
            self._settle_economy(self.time)
            self._logistics();self._wake_economy()
        elif kind=='construction':
            self.counters['construction']+=1
            self.construction.observe_arrivals(self._construction_arrivals)
            self._construction_arrivals.clear()
            self._settle_construction(self.time)
            self.construction.update_external(self.city,self.time-self._last_construction,advance_work=False)
            self.sync_network()
            self._last_construction=self.time
            self.sync_buildings()
            if (self.construction.trips or self.construction.pending_trips or self.construction.road_deconstruction_jobs
                    or any(b.phase==BuildablePhase.UNDER_CONSTRUCTION for b in self.city.buildings)):
                self._once('construction',self.time+1,'construction')
        elif kind=='builders':self._dispatch_builders()
        elif kind=='jobs':self.assign_jobs()
        elif kind in ('assess','assess_changed'):
            self.assess_household(value)
            if kind=='assess':self._once('assess:'+value,self.time+MONTH,'assess',value)
        elif kind in ('leave','retry_leave'):
            p=self.residents[value]
            if (p.state == 'home' and self.time % DAY < self._shift_end(p)
                    and self._events.last_shift_day(p.id) < self._departure_service_day(p)):
                p.return_due = False
                if kind == 'leave' and self.cim_decisions is not None:
                    handled = self._cim_policy.choose_commute(self, p, depart=self._safe_depart)
                    if handled is not None:
                        return
                self._safe_depart(p)
        elif kind=='retry_site_return':
            p=self.residents[value]
            if p.state=='work' and p.worksite:self._safe_depart(p,True)
        elif kind in ('return_person','retry_return'):
            p=self.residents[value];p.return_due=True
            if p.state=='work':self._safe_depart(p,True)
        elif kind=='move_person':self._move_person(value)
        elif kind == 'cim_itinerary':
            self.cim_itineraries.advance(value)
        elif kind == 'cim_itinerary_retry':
            self.cim_itineraries.retry(value)
        elif kind == 'cim_off_time' and (self.cim_decisions is not None or self._cim_recovering):
            pid, day = value
            self._cim_policy.off_time(self, self.residents[pid], day)
        elif kind == 'cim_choice_expired':
            pending = self._cim_pending.pop(key, None)
            if pending is not None:
                pending.future.cancel()
                pending.finish(None, round((perf_counter() - pending.started) * 1000, 2), 'expired')
            else:
                self._recover_cim_choice(key, value)
        elif kind == 'cim_service_retry':
            self._choose_service(*value)
        elif kind == 'cim_job_retry':
            person = self.residents.get(value)
            if person is not None:
                self._choose_workplace(person, person.home)
        elif kind == 'cim_shopping_retry':
            self._choose_shoppers()
        elif kind == 'cim_relaxation_end':
            finish_relaxation(self, *value)
        elif kind=='resume':self._resume_transport()
        elif kind=='service_return':self._leave_service(value)
        elif kind=='parking_resume':self.parking_trips.resume(value)
        elif kind=='parking_finish':self.parking_trips.finish_walk(value)
        elif kind=='trip_deadline':self.parking_trips.expire(*value)
        elif kind in ('choose_meal','choose_care'):
            self._choose_service(value,'meal' if kind=='choose_meal' else 'care')
            if kind=='choose_care':self._once(key,self.time+MONTH,'choose_care',value)
        elif kind=='service_visit':
            pid,site,purpose=value
            try:self.request_visit(pid,site,purpose)
            except (ValueError,RuntimeError):pass

    def update(self,seconds):
        if not isfinite(seconds) or seconds<0:raise ValueError('Time must be finite and nonnegative')
        previous=self._inside_update;self._inside_update=True;self.fleet.background=True
        try:self._update_background(seconds)
        finally:self._inside_update=previous;self.fleet.background=previous

    def _recover_cim_choice(self, key, recovery):
        if self._cim_recovering:
            return
        self._cim_recovering = True
        try:
            kind, value = recovery
            self._run_event(kind, [key, value])
        finally:
            self._cim_recovering = False

    def _collect_cim_choices(self):
        if not self._cim_pending:
            return
        for key, pending in tuple(self._cim_pending.items()):
            if pending.future.done():
                del self._cim_pending[key]
                self.cancel_event(key)
                pending.finish(*pending.future.result())

    def _update_background(self,seconds):
        self.sync_network()
        self.parking_trips.wake_capacity()
        end=self.time+seconds
        if self.transit.person_arrivals or self.transit.vehicle_arrivals:
            self._transport_arrived(self.transit.time)
        self._collect_cim_choices()
        if self.construction:self.construction.completed_road_vehicles=[]
        while self.time<end-1e-8 or self._events.next_time()<=self.time+1e-8:
            while self._events.next_time()<=self.time+1e-8:
                self._collect_cim_choices()
                if self._events.next_time() > self.time + 1e-8:
                    break
                _,_,kind,value=self._events.pop_next();self._run_event(kind,value)
                if self.transit.person_arrivals or self.transit.vehicle_arrivals:
                    self._transport_arrived(self.transit.time)
            if self.time>=end-1e-8:break
            until=min(end,self._events.next_time())
            if self._pending_departures or self.fleet._travel or self.fleet.routing.report()['routing_pending']:
                until=min(until,self.time+.05)
            self.transit.update(until-self.time)
            self.time=self.transit.time
            self._arrivals()
            # All event fragments within a 50-ms movement quantum share budgets.
            # At an exact boundary, this services the quantum just completed.
            epoch=max(0,ceil(self.time/.05-1e-6)-1)
            for vehicle_id in self.fleet.routing.begin_update(int(self.time//DAY),epoch=epoch):
                vehicle=self.fleet.vehicles.get(vehicle_id)
                pid=vehicle.driver if vehicle is not None else None
                if pid in self._pending_departures:
                    returning,_=self._pending_departures[pid]
                    self._pending_departures[pid]=(returning,self.time)
                    self._pending_departures.move_to_end(pid,last=False)
            self._service_departures(epoch)
        self.time=end

    def sync_network(self):
        if self.transit.revision!=self.city.mobility_revision or self.transit.traffic._native_controller is None:
            from gameplay_persistence import rebind_transport
            sync_road_inventories(self.relationship_store, self.city.roads)
            rebind_transport(self)

    def _service_open(self, site, purpose):
        business = self.businesses.get(site)
        role = {'meal': 'cafe', 'care': 'clinic'}.get(purpose)
        return site in self._active_sites and business is not None and business.kind == role

    def _service_available(self, person, site, purpose):
        if not self._service_open(site, purpose):
            return False
        resource = 'food' if purpose == 'meal' else 'medicine'
        leaving_work = person.state == 'work' and site == person.workplace
        return (self.staff[site] > int(leaving_work)
                and self.sites[site]['building'].inventory.amounts.get(resource, 0) >= 1)

    def itinerary_service_seconds(self, person, site, purpose):
        if not self._service_available(person, site, purpose):
            return None
        if purpose == 'meal':
            return 60 * (1 + len(self.meal_queues[site]) // self.staff[site])
        queued = sum(self.visits[pid]['site'] == site for pid in self.care_queue)
        queued += sum(task.get('site') == site for task in self.care_tasks)
        return 60 + 120 * (1 + queued // min(4, self.staff[site]))

    def begin_itinerary_service(self, person, site, purpose):
        pid = person.id
        passenger = self.transit.people.get(pid)
        arrived = (passenger.phase == 'arrived' and passenger.destination == tuple(self.sites[site]['walk_point'])
                   if passenger is not None else site == person.home)
        if person.state != 'cim_itinerary' or pid in self.visits or not arrived:
            return False
        self._settle_economy(self.time)
        if not self._service_available(person, site, purpose):
            return False
        visit = dict(site=site, purpose=purpose, origin=site, previous='cim_itinerary')
        self.visits[pid] = visit
        self._queue_service_arrival(person, visit)
        self._wake_economy()
        return True

    def cancel_itinerary_service(self, pid):
        visit = self.visits.get(pid)
        if visit is None or visit['previous'] != 'cim_itinerary':
            return
        if visit['purpose'] == 'meal':
            queue = self.meal_queues[visit['site']]
            if pid in queue:
                queue.remove(pid)
        else:
            if pid in self.care_queue:
                self.care_queue.remove(pid)
            self.care_tasks[:] = [task for task in self.care_tasks if task['person'] != pid]
        del self.visits[pid]
        self.residents[pid].state = 'cim_service_failed'

    def _complete_service(self, pid):
        if self.visits[pid]['previous'] == 'cim_itinerary':
            del self.visits[pid]
            self.residents[pid].state = 'cim_service_completed'
        else:
            super()._complete_service(pid)

    def _choose_service(self,pid,purpose):
        p=self.residents[pid]
        if p.state not in ('home','work'):return
        origin=p.home if p.state=='home' else (p.worksite or p.workplace)
        options=[sid for sid in self.businesses if self._service_available(p, sid, purpose)]
        if not options:return
        weights = self.decision_weights
        point = self.sites[origin]['walk_point']
        ranked = sorted(((sid, self._site_cost(point, sid, weights.service_travel,
                                               weights.service_staff_bonus * self.staff[sid])) for sid in options),
                        key=lambda item: item[1])

        def apply(site):
            if (p.state not in ('home', 'work')
                    or (p.home if p.state == 'home' else (p.worksite or p.workplace)) != origin
                    or not self._service_available(p, site, purpose)):
                return False
            try:
                return self.request_visit(pid, site, purpose)
            except (ValueError, RuntimeError):
                return False

        self._choose_site(purpose, p, origin, ranked, apply, recovery=['cim_service_retry', [pid, purpose]],
                          facts=dict(goal='Get lunch' if purpose == 'meal' else 'Get medical care'))

    def _resource_types(self):
        types={'food','grain','seed','medicine'}
        for b in self.businesses.values():
            types.update(b.inputs);types.update(b.targets)
            if b.output:types.add(b.output)
        return types

    def _record_production(self,business,amount):
        self.resource_journal[business.output]+=amount
        for resource,quantity in business.inputs.items():self.resource_journal[resource]-=quantity*amount

    def assign_workplace(self,person_id,site):
        p=self.residents[person_id]
        if p.state!='home' or site not in self._workplaces:raise ValueError('Assign a resident who is at home to an available workplace')
        assigned = self.household_store.assigned_count(site, p.id)
        if site != p.workplace and assigned>=self._workplaces[site]:raise ValueError('Workplace has no vacant jobs')
        previous = p.workplace
        with self.relationship_store.transaction():
            self.household_store.set_assignment(p.id, 'workplace', site)
            self._schedule_shift(p, previous_workplace=previous, workplace=site)
        p.worker = True

    def report(self):
        result=super().report()
        types=self._resource_types()
        stock=sum(amount for s in self.sites.values() for r,amount in s['building'].inventory.amounts.items() if r in types)
        cargo=sum(sum(v.cargo.values()) for v in self.fleet.vehicles.values())+sum(sum(h.cargo.values()) for h in self.households.values())
        reserved=sum(j.get('reserved',0) for j in self.jobs.values())+sum(v['amount'] for v in self.visits.values() if v['purpose']=='shopping')
        result['resource_balance_error']=stock+cargo+reserved+self.consumed+self.medical_sinks-self.initial_resources-self.imported_resources-sum(self.resource_journal.values())
        result['households']=len(self.households)
        result['relocating_households'] = sum(1 for _ in self.household_store.moving_families())
        result.update(commute_waiting=len(self._pending_departures)+len(self.parking_trips.waits),commute_departures=self._commute_departures,
                      **self.fleet.routing.report())
        result.update(self.parking_trips.report())
        return result

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self._cim_executor is not None:
            self._cim_executor.shutdown(wait=False, cancel_futures=True)
        self._cim_pending.clear()
        try:
            traffic = getattr(getattr(self, 'transit', None), 'traffic', None)
            if traffic is not None and getattr(traffic, '_before_native_discard', None) == self.capture_transport:
                traffic._before_native_discard = None
            routing = getattr(getattr(self, 'fleet', None), 'routing', None)
            if routing is not None:
                routing.close()
            if hasattr(self, 'fleet'):
                if hasattr(self, 'household_store'):
                    detach_vehicle_drivers(self.household_store.drivers, self.fleet.vehicles.values())
                detach_vehicle_cargo(self.relationship_store, self.fleet.vehicles.values())
            if hasattr(self, 'city'):
                detach_inventories(self.relationship_store, [*self.city.buildings, *self.city.roads])
        finally:
            self.relationship_store.close()

    def _resume_transport(self):
        for pid,(origin,destination) in list(self._suspended_walkers.items()):
            try:self.transit.request_trip(pid,origin,destination)
            except (ValueError,RuntimeError):continue
            del self._suspended_walkers[pid]
        for vid,(point,destination) in list(self._resuming_vehicles.items()):
            if self.fleet.dispatch(vid,destination,origin_point=point):del self._resuming_vehicles[vid]
        for bid,(point,stop) in list(self._resuming_buses.items()):
            bus=self.transit.buses[bid]
            if bus.line_id not in self.transit.lines or stop not in self.transit.stops:continue
            lanes=[l for r in self.city.roads for l in r.lanes]
            if not lanes:continue
            target_index=self.transit.lines[bus.line_id].stop_ids.index(stop)
            if dist(point,self.transit.stops[stop].road_position.point)<1e-6:
                try:
                    self.transit.traffic.set_lane_obstacle(bid,self.transit.stops[stop].road_position,
                                                          length=bus.length,width=bus.width)
                except ValueError:continue
                bus.stop_index=target_index;self.transit._dock(bus)
                del self._resuming_buses[bid];continue
            origin=min((nearest_lane_position(l,point) for l in lanes),key=lambda x:x[1])[0]
            route=self.city.find_vehicle_route_between(origin,self.transit.stops[stop].road_position)
            if route is None:continue
            actor=self.transit.traffic.admit_route(route,vehicle_id=bid,source_id='resume',destination_id=stop,
                source_type='bus',length=bus.length,width=bus.width,color='#e3a82f',
                appearance=VehicleAppearance(kind='bus'))
            if actor is not None:
                self.transit.traffic.stop_vehicle_at_route_end(bid)
                bus.berthed=False
                bus.stop_index=(target_index-1)%len(self.transit.lines[bus.line_id].stop_ids)
                bus._car=actor;bus._last_distance=0;bus.phase='driving'
                del self._resuming_buses[bid]
        if self._suspended_walkers or self._resuming_vehicles or self._resuming_buses:
            self._once('resume',self.time+60,'resume')

    def commission_truck(self,site):
        if site not in self.sites or self.sites[site]['road_position'] is None:
            raise ValueError('Truck requires a building with road access')
        vid='town-truck-'+str(len(self.fleet.vehicles))
        v=FleetVehicle(vid,'truck',site,capacity=120,fuel_liters=100,length=28,width=8)
        self.fleet.add(v);self.initial_fuel+=v.fuel_liters;return v

    def create_line(self,stop_ids):
        if len(set(stop_ids))<2:raise ValueError('Select at least two different completed bus stops')
        lid='city-line-'+str(len(self.transit.line_plans))
        self.transit.add_line(BusLine(lid,tuple(stop_ids),headway_seconds=600))
        for i in range(2):
            bus=Bus(lid+'-bus-'+str(i),lid,capacity=60)
            self.transit.add_bus(bus);self.initial_fuel+=bus.fuel_liters
        self._access_times.clear()
        return lid

    def import_resources(self,site,resource,amount):
        if site not in self.sites or not isfinite(amount) or amount<=0:raise ValueError('Delivery requires a site and positive finite amount')
        if resource=='food':self._settle_households(self.time)
        self._settle_economy(self.time)
        self.sites[site]['building'].inventory.add(resource,amount);self.imported_resources+=amount
        self._wake_economy()

    def refuel_at(self,site,amount):
        if site not in self.sites or not isfinite(amount) or amount<=0:raise ValueError('Refuel requires a site and positive finite litres')
        total=0
        for vehicle in self.fleet.vehicles.values():
            if vehicle.site==site and vehicle.phase=='parked':vehicle.fuel_liters+=amount;total+=amount
        for bus in self.transit.buses.values():
            line=self.transit.lines.get(bus.line_id)
            if line and line.stop_ids[bus.stop_index]==site and bus.phase in ('docked','out_of_fuel'):
                bus.fuel_liters+=amount;bus.phase='docked';total+=amount
        self.initial_fuel+=total
        self.parking_trips.wake_network()
        return total

    def snapshot(self):
        from gameplay_persistence import dump_city
        return dump_city(self)

    def _restore(self,state):
        from gameplay_persistence import restore_city
        restore_city(self,state)
