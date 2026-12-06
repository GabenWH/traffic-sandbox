"""Persisted CIM itineraries. Transport, occupancy and arrivals belong to the city."""
from dataclasses import asdict, dataclass
from functools import lru_cache
from math import isfinite

from cim_planning import CimAction
from households import DAY
from mobility import vehicle_route_points
from models import polyline_length


IDLE = ('home', 'cim_at_site')
TRAVEL_MODES = ('walk', 'bus', 'car')
# The existing personal-car body has one driver and three passenger places.
CAR_SEATS = 4
MAX_STOPS = 8
LEG_CHECK = 15
CHEAP_DELAY = 5 * 60


@dataclass(frozen=True)
class ItineraryStop:
    site: str
    stay_seconds: int = 0
    latest_arrival: float | None = None

    def __post_init__(self):
        if not isinstance(self.site, str) or not self.site:
            raise ValueError('CIM stops need a site')
        if type(self.stay_seconds) is not int or not 0 <= self.stay_seconds <= DAY:
            raise ValueError('CIM stop duration must be in seconds')
        if self.latest_arrival is not None and not isfinite(self.latest_arrival):
            raise ValueError('CIM stop needs a finite arrival deadline')


class CimItineraries:
    def __init__(self, city):
        self.city = city

    def request(self, participants, stops, deadline, *, consent=(), car_consent=(), kind='routine'):
        city = self.city
        participants = tuple(participants)
        if any(type(pid) is not int or pid < 0 for pid in participants):
            raise ValueError('CIM itinerary participants need resident IDs')
        participants = tuple(sorted(participants))
        stops = tuple(stops)
        if (not participants or len(participants) != len(set(participants))
                or not 1 <= len(stops) <= MAX_STOPS or not all(isinstance(s, ItineraryStop) for s in stops)
                or not isfinite(deadline) or not city.time < deadline <= city.time + DAY
                or kind not in ('routine', 'special', 'pickup')):
            raise ValueError('Invalid CIM itinerary request')
        if len(participants) > 1 and not set(participants) <= set(consent):
            city._note('cim_itinerary_declined', participants=list(participants), reason='participant_consent')
            return False
        people = tuple(city.residents.get(pid) for pid in participants)
        if any(person is None for person in people) or any(stop.site not in city._active_sites for stop in stops):
            raise ValueError('CIM itinerary refers to an unavailable resident or site')
        starts = [self._idle_site(person) for person in people]
        if any(site is None for site in starts):
            return False
        if any(not self._fits_work(person, stops[-1].site, deadline) for person in people):
            return False
        state = dict(id=f'{city._sequence}', participants=list(participants), starts=starts,
                     stops=[asdict(stop) for stop in stops], deadline=deadline, kind=kind,
                     car_consent=sorted(set(participants).intersection(car_consent)),
                     next=0, phase='new', completed=[], incidents=[], modes=[])
        return self._offer(state)

    def _fits_work(self, person, finish, deadline):
        city = self.city
        if not person.worker or person.workplace not in city._workplaces:
            return True
        depart = city.work_start + city.commute_policy.offset(person.id, person.workplace)
        today = int(city.time // DAY)
        shift = today * DAY + depart
        end = today * DAY + city._shift_end(person)
        if city.time < end and city._events.last_shift_day(person.id) < today:
            if deadline > max(city.time, shift):
                return False
        elif deadline > shift + DAY:
            return False
        return person.home == finish

    def _idle_site(self, person):
        city = self.city
        if (person.state not in IDLE or person.id in city.visits
                or city._awaiting_commute_admission(person.id)):
            return None
        passenger = city.transit.people.get(person.id)
        if passenger is None:
            return person.home if person.state == 'home' else None
        if passenger.phase != 'arrived':
            return None
        if tuple(city.sites[person.home]['walk_point']) == passenger.destination:
            return person.home
        return self._site_at(passenger.destination)

    def _site_at(self, point):
        city = self.city
        return next((sid for sid in sorted(city._active_sites | city.transit.stops.keys())
                     if tuple(self._point(sid)) == tuple(point)), None)

    def _point(self, site):
        row = self.city.sites.get(site)
        return row['walk_point'] if row is not None else self.city.transit.stops[site].walk_point

    def _vehicle(self, state):
        city = self.city
        for pid in state['participants']:
            person = city.residents[pid]
            vehicle = city.fleet.vehicles.get(person.car_id)
            if vehicle is not None and vehicle.driver == pid and vehicle.phase == 'parked' and vehicle.fuel_liters > 0:
                return vehicle
        return None

    def _travel_times(self, state, starts, target, *, vehicle_site=None, modes=TRAVEL_MODES):
        city = self.city
        if target not in city._active_sites or any(
                site not in city.sites and site not in city.transit.stops for site in starts):
            return {}
        if all(site == target for site in starts):
            return {'wait': 0.0}
        times = {}
        target_point = city.sites[target]['walk_point']
        for mode in modes:
            if mode == 'car':
                vehicle = self._vehicle(state)
                drivers = state['participants']
                if vehicle is None:
                    continue
                source = vehicle.site if vehicle_site is None else vehicle_site
                movers = [pid for pid, site in zip(drivers, starts) if site != target]
                if (vehicle.driver not in movers or len(movers) > CAR_SEATS
                        or any(pid not in state['car_consent'] for pid in movers)
                        or any(site != source and site != target for site in starts)
                        or city.fleet._available_space(vehicle, target) is False):
                    continue
                routing = city.transit.traffic._native_backend(city.city)
                origins = city.fleet.site_lane_positions(source)
                ends = city.fleet.site_lane_positions(target)
                routes = (routing.find_route(start, end) for start in origins for end in ends)
                distance = min((polyline_length(vehicle_route_points(route)) for route in routes if route is not None),
                               default=float('inf'))
                if isfinite(distance) and vehicle.fuel_liters >= distance / 5280 * vehicle.liters_per_mile:
                    times[mode] = distance / (city.transit.traffic.speed_mph * 22 / 15)
                continue
            try:
                times[mode] = max(city.transit.journey_path(self._point(site), target_point,
                                  allow_bus=mode == 'bus', require_bus=mode == 'bus').cost
                                  for site in starts if site != target)
            except ValueError:
                continue
        return times

    def _deadline(self, state, stop):
        cap = stop['latest_arrival']
        return state['deadline'] if cap is None else min(state['deadline'], cap)

    def _evaluate(self, state, modes=None):
        city = self.city
        stops = state['stops'][state['next']:]
        vehicle = self._vehicle(state)
        initial_vehicle_site = vehicle.site if vehicle is not None else None
        feasible = {}

        @lru_cache(maxsize=None)
        def travel(step, vehicle_site):
            starts = state['starts'] if not step else [stops[step - 1]['site']] * len(state['starts'])
            return self._travel_times(state, starts, stops[step]['site'], vehicle_site=vehicle_site)

        def search(step, now, vehicle_site):
            if step == len(stops):
                return ()
            stop = stops[step]
            available = travel(step, vehicle_site)
            candidates = sorted(available, key=lambda mode: (available[mode] +
                                {'bus': 120, 'car': 240}.get(mode, 0), mode)) if modes is None else (modes[step],)
            result = None
            for mode in candidates:
                if mode not in available or (step == 0 and mode == state.get('excluded_mode')):
                    continue
                arrival = now + available[mode]
                departure = arrival + stop['stay_seconds']
                if arrival > self._deadline(state, stop) or departure > state['deadline']:
                    continue
                next_car_site = stop['site'] if mode == 'car' else vehicle_site
                suffix = search(step + 1, departure, next_car_site)
                if suffix is None:
                    continue
                key = f'{step}{mode[0]}'
                result = (key, *suffix) if result is None else result
                feasible[(step, key)] = (mode, available[mode])
            return result

        weighted = search(0, city.time, initial_vehicle_site)
        if not weighted:
            return (), ()
        actions = []
        for (step, key), (mode, cost) in sorted(feasible.items()):
            stop = stops[step]
            site = stop['site']
            name = city.sites[site]['building'].name[:48]
            actions.append(CimAction(key, mode, f'{mode} to {name}, then stay {stop["stay_seconds"]} seconds',
                                     round(cost / 60, 2), target=site, step=step))
        return tuple(actions), weighted

    def _offer(self, state, *, repair=False):
        city = self.city
        actions, weighted = self._evaluate(state)
        if not weighted:
            if repair:
                self._finish(state, 'infeasible')
            else:
                city._note('cim_itinerary_unmet', itinerary=state['id'], reason='infeasible',
                           participants=state['participants'])
            return False
        people = [city.residents[pid] for pid in state['participants']]
        accepted = False

        def apply(plan):
            nonlocal accepted
            if repair:
                if any(person.state != 'cim_itinerary' for person in people):
                    return False
            elif [self._idle_site(p) for p in people] != state['starts']:
                return False
            if any(not self._fits_work(p, state['stops'][-1]['site'], state['deadline'])
                   for p in people):
                return False
            modes = [action.kind for action in plan]
            if not self._evaluate(state, modes)[1]:
                return False
            state['modes'] = modes
            state['phase'] = 'depart'
            for person in people:
                person.state = 'cim_itinerary'
            self._queue(state, city.time)
            accepted = True
            return True

        facts = dict(goal=state['kind'], deadline=state['deadline'], origins=state['starts'],
                     completed=state['completed'][:], commitments=state['stops'][state['next']:],
                     participants=[dict(id=p.id, home=p.home, work=p.workplace, preferred_mode=p.mode,
                                        parking_failures=len(city.parking_trips.preferences.prior_parking(
                                            p.id, home=p.home, workplace=p.workplace, day=int(city.time // DAY))) if p.workplace else 0)
                                   for p in people],
                     car_consent=state['car_consent'])
        def reject():
            if repair:
                self._finish(state, 'stale')
            else:
                city._note('cim_itinerary_unmet', itinerary=state['id'], reason='stale',
                           participants=state['participants'])

        pending = city._cim_policy.decide(city, 'itinerary_replan' if repair else 'itinerary',
                                         state['participants'], facts, actions, weighted, apply,
                                         special=repair or state['kind'] != 'routine' or len(people) > 1,
                                         recovery=['cim_itinerary_retry', state], reject=reject)
        return pending or accepted

    def _queue(self, state, when):
        self.city._once(f'cim_itinerary:{state["id"]}', when, 'cim_itinerary', state)

    def _finish(self, state, reason=None):
        city = self.city
        for pid, site in zip(state['participants'], state['starts']):
            person = city.residents[pid]
            person.state = 'home' if site == person.home else 'cim_at_site'
            if person.state == 'home' and person.worker and person.workplace in city._workplaces:
                city._schedule_shift(person)
        city._note('cim_itinerary_unmet' if reason else 'cim_itinerary_completed',
                   itinerary=state['id'], participants=state['participants'],
                   completed=state['completed'], reason=reason)

    def _repair(self, state, mode, reason):
        city = self.city
        stop = state['stops'][state['next']]
        available = self._travel_times(state, state['starts'], stop['site'])
        available.pop(mode, None)
        limit = min(self._deadline(state, stop), state['deadline'] - stop['stay_seconds'])
        feasible = {name: cost for name, cost in available.items() if city.time + cost <= limit}
        if feasible:
            alternative = min(feasible, key=feasible.__getitem__)
            modes = [alternative, *state['modes'][1:]]
            if feasible[alternative] <= CHEAP_DELAY and self._evaluate(state, modes)[1]:
                state['modes'] = modes
                state['phase'] = 'depart'
                city._note('cim_itinerary_ride_changed', itinerary=state['id'], mode=alternative, reason=reason)
                self._queue(state, city.time)
                return
        incident = state['next']
        if incident in state['incidents']:
            self._finish(state, reason)
            return
        state['incidents'].append(incident)
        state['excluded_mode'] = mode
        city._note('cim_itinerary_interrupted', itinerary=state['id'], step=incident, reason=reason)
        self._offer(state, repair=True)

    def retry(self, state):
        self._offer(state, repair=bool(state['incidents']))

    def advance(self, state):
        city = self.city
        if state['next'] == len(state['stops']):
            self._finish(state, 'deadline' if city.time > state['deadline'] else None)
            return
        stop = state['stops'][state['next']]
        if state['phase'] == 'dwell':
            state['completed'].append(stop['site'])
            state['next'] += 1
            state['modes'].pop(0)
            state.pop('excluded_mode', None)
            state['phase'] = 'depart'
            self._queue(state, city.time)
        elif state['phase'] == 'travel':
            self._observe(state, stop)
        else:
            self._depart(state, stop)

    def _depart(self, state, stop):
        city = self.city
        target, mode = stop['site'], state['modes'][0]
        available = self._travel_times(state, state['starts'], target, modes=(mode,))
        if mode not in available or city.time + available[mode] > self._deadline(state, stop):
            self._repair(state, mode, 'leg_unavailable')
            return
        participants = state['participants']
        movers = [pid for pid, origin in zip(participants, state['starts']) if origin != target]
        if mode == 'car':
            vehicle = self._vehicle(state)
            if not city.fleet.dispatch(vehicle.id, target):
                if (city.fleet.last_dispatch_status in ('planning', 'blocked', 'limited')
                        and city.time + LEG_CHECK + available[mode] <= self._deadline(state, stop)):
                    self._queue(state, city.time + LEG_CHECK)
                    return
                self._repair(state, mode, city.fleet.last_dispatch_status)
                return
            state['vehicle'] = vehicle.id
            for pid in movers:
                city._note('cim_vehicle_boarded', itinerary=state['id'], person=pid, vehicle=vehicle.id,
                           role='driver' if pid == vehicle.driver else 'passenger')
        elif movers:
            target_point = city.sites[target]['walk_point']
            for pid, origin in zip(participants, state['starts']):
                if pid in movers:
                    city.transit.request_trip(pid, self._point(origin), target_point,
                                              allow_bus=mode == 'bus', require_bus=mode == 'bus')
        state.update(phase='travel', movers=movers, leg_started=city.time)
        self._observe(state, stop)

    def _observe(self, state, stop):
        city = self.city
        target, mode = stop['site'], state['modes'][0]
        if mode == 'car':
            vehicle = city.fleet.vehicles[state['vehicle']]
            if vehicle.phase != 'parked' or vehicle.site != target:
                self._queue(state, city.time + LEG_CHECK)
                return
            for pid in state['movers']:
                city.transit.record_idle_location(pid, city.sites[target]['walk_point'])
                city._note('cim_vehicle_exited', itinerary=state['id'], person=pid, vehicle=vehicle.id)
        elif mode in ('walk', 'bus'):
            waiting = []
            moving = False
            for pid in state['movers']:
                passenger = city.transit.people[pid]
                if passenger.phase == 'arrived':
                    continue
                if mode == 'bus' and passenger.phase == 'waiting' and (
                        city.time >= self._deadline(state, stop) or not any(
                            b.line_id == passenger.line_id and b.service_until > city.time and b.fuel_liters > 0
                            for b in city.transit.buses.values())):
                    waiting.append(pid)
                else:
                    moving = True
            if moving:
                self._queue(state, city.time + LEG_CHECK)
                return
            if waiting:
                locations = []
                for pid in state['participants']:
                    site = target
                    if pid in waiting:
                        passenger = city.transit.people[pid]
                        site = self._site_at(city.transit.exit_waiting_bus(pid))
                        if site is None:
                            site = passenger.board_stop
                    locations.append(site)
                state['starts'] = locations
                if city.time >= self._deadline(state, stop):
                    self._finish(state, 'missed_commitment')
                else:
                    self._repair(state, mode, 'last_bus_unavailable')
                return
        state['starts'] = [target] * len(state['participants'])
        if city.time > self._deadline(state, stop) or target not in city._active_sites:
            self._finish(state, 'missed_commitment')
            return
        state['phase'] = 'dwell'
        self._queue(state, city.time + stop['stay_seconds'])
