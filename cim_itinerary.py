"""Persisted CIM itineraries through native transport and staffed services."""
from dataclasses import asdict, dataclass
from functools import lru_cache
from math import isfinite

from cim_planning import CimAction, ItineraryActivity
from households import DAY
from mobility import vehicle_route_points
from models import polyline_length


IDLE = ('home', 'cim_at_site')
TRAVEL_MODES = ('walk', 'bus', 'car', 'bicycle')
MODE_CODES = {'wait': 't', 'walk': 'w', 'bus': 'b', 'car': 'c', 'bicycle': 'y'}
MODE_COST = {'bus': 120, 'car': 240}
CAR_SEATS = 4
MAX_STOPS = 8
MAX_ALTERNATES = 3
LEG_CHECK = 15
CHEAP_DELAY = 5 * 60


@dataclass(frozen=True)
class ItineraryStop:
    site: str
    stay_seconds: int = 0
    latest_arrival: float | None = None
    activity: ItineraryActivity = ItineraryActivity.STAY
    alternate_sites: tuple[str, ...] = ()

    def __post_init__(self):
        names = (self.site, *self.alternate_sites)
        if (not all(isinstance(site, str) and site for site in names)
                or len(set(names)) != len(names) or len(self.alternate_sites) > MAX_ALTERNATES):
            raise ValueError('CIM stops need distinct site IDs')
        object.__setattr__(self, 'alternate_sites', tuple(self.alternate_sites))
        object.__setattr__(self, 'activity', ItineraryActivity(self.activity))
        if type(self.stay_seconds) is not int or not 0 <= self.stay_seconds <= DAY:
            raise ValueError('CIM stop duration must be in seconds')
        if self.latest_arrival is not None and not isfinite(self.latest_arrival):
            raise ValueError('CIM stop needs a finite arrival deadline')


class CimItineraries:
    def __init__(self, city):
        self.city = city

    def request(self, participants, stops, deadline, *, consent=(), car_consent=(),
                bicycle=None, kind='routine'):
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
        if bicycle is not None:
            vehicle = city.fleet.vehicles.get(bicycle) if isinstance(bicycle, str) else None
            if vehicle is None or vehicle.kind != 'bicycle' or len(participants) != 1:
                raise ValueError('Cycling needs one rider and a registered bicycle')
        if len(participants) > 1 and any(stop.activity != ItineraryActivity.STAY for stop in stops):
            raise ValueError('Itinerary service stops need one resident')
        if len(participants) > 1 and not set(participants) <= set(consent):
            city._note('cim_itinerary_declined', participants=list(participants), reason='participant_consent')
            return False
        people = tuple(city.residents.get(pid) for pid in participants)
        if (any(person is None for person in people) or any(site not in city._active_sites
                for stop in stops for site in (stop.site, *stop.alternate_sites))):
            raise ValueError('CIM itinerary refers to an unavailable resident or site')
        starts = [self._idle_site(person) for person in people]
        if any(site is None for site in starts):
            return False
        if not any(all(self._fits_work(person, site, deadline) for person in people)
                   for site in (stops[-1].site, *stops[-1].alternate_sites)):
            return False
        state = dict(id=f'{city._sequence}', participants=list(participants), starts=starts,
                     stops=[asdict(stop) for stop in stops], deadline=deadline, kind=kind,
                     car_consent=sorted(set(participants).intersection(car_consent)), bicycle=bicycle,
                     next=0, phase='new', completed=[], incidents=[], modes=[], targets=[])
        return self._offer(state)

    @staticmethod
    def _model_required(state):
        return state['kind'] != 'routine' or len(state['participants']) > 1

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

    def _car(self, state):
        city = self.city
        for pid in state['participants']:
            person = city.residents[pid]
            car = city.fleet.vehicles.get(person.car_id)
            if (car is not None and car.kind == 'car' and car.driver == pid and car.phase == 'parked'
                    and car.fuel_liters > 0 and car.id not in city._resuming_vehicles):
                return car
        return None

    def _bicycle(self, state):
        bike = self.city.fleet.vehicles.get(state.get('bicycle'))
        if (bike is not None and bike.kind == 'bicycle' and bike.phase == 'parked'
                and bike.id not in self.city._resuming_vehicles):
            return bike
        return None

    def _car_seconds(self, state, starts, target, parked_at):
        city = self.city
        car = self._car(state)
        if car is None:
            return None
        source = car.site if parked_at is None else parked_at
        movers = [pid for pid, site in zip(state['participants'], starts) if site != target]
        if (car.driver not in movers or len(movers) > CAR_SEATS
                or any(pid not in state['car_consent'] for pid in movers)
                or any(site != source and site != target for site in starts)
                or city.fleet._available_space(car, target) is False):
            return None
        routing = city.transit.traffic._native_backend(city.city)
        origins = city.fleet.site_lane_positions(source)
        ends = city.fleet.site_lane_positions(target)
        routes = (routing.find_route(start, end) for start in origins for end in ends)
        distance = min((polyline_length(vehicle_route_points(route)) for route in routes if route is not None),
                       default=float('inf'))
        if isfinite(distance) and car.fuel_liters >= distance / 5280 * car.liters_per_mile:
            return distance / (city.transit.traffic.speed_mph * 22 / 15)
        return None

    def _travel_times(self, state, starts, target, *, car_site=None, bike_site=None, modes=TRAVEL_MODES):
        city = self.city
        if target not in city._active_sites or any(
                site not in city.sites and site not in city.transit.stops for site in starts):
            return {}
        if all(site == target for site in starts):
            return {'wait': 0.0}
        times = {}
        for mode in modes:
            if mode == 'car':
                seconds = self._car_seconds(state, starts, target, car_site)
            elif mode == 'bicycle':
                bike = self._bicycle(state)
                source = bike_site or (bike.site if bike is not None else None)
                seconds = (city.fleet.bicycle_travel_seconds(bike, source, target)
                           if bike is not None and len(starts) == 1 and starts[0] == source else None)
            else:
                try:
                    seconds = max(city.transit.journey_path(self._point(site), self._point(target),
                                  allow_bus=mode == 'bus', require_bus=mode == 'bus').cost
                                  for site in starts if site != target)
                except ValueError:
                    seconds = None
            if seconds is not None:
                times[mode] = seconds
        return times

    @staticmethod
    def _sites(stop):
        return (stop['site'], *stop.get('alternate_sites', ()))

    @staticmethod
    def _activity(stop):
        return ItineraryActivity(stop.get('activity', 'stay'))

    def _deadline(self, state, stop):
        cap = stop['latest_arrival']
        return state['deadline'] if cap is None else min(state['deadline'], cap)

    def _service_seconds(self, state, stop, site):
        if self._activity(stop) == ItineraryActivity.STAY:
            return 0
        person = self.city.residents[state['participants'][0]]
        return self.city.itinerary_service_seconds(person, site, self._activity(stop))

    def _evaluate(self, state, selected=None):
        city = self.city
        stops = state['stops'][state['next']:]
        car, bike = self._car(state), self._bicycle(state)
        people = [city.residents[pid] for pid in state['participants']]
        initial = (tuple(state['starts']), car.site if car else None, bike.site if bike else None)

        @lru_cache(maxsize=None)
        def service(step, site):
            return self._service_seconds(state, stops[step], site)

        @lru_cache(maxsize=None)
        def choices(step, locations):
            starts, car_site, bike_site = locations
            stop = stops[step]
            options = []
            for site_index, site in enumerate(self._sites(stop)):
                if site not in city._active_sites:
                    continue
                if step == len(stops) - 1 and any(not self._fits_work(p, site, state['deadline']) for p in people):
                    continue
                service_seconds = service(step, site)
                if service_seconds is None:
                    continue
                available = self._travel_times(state, starts, site, car_site=car_site, bike_site=bike_site)
                for mode, seconds in available.items():
                    if selected is not None and (mode, site) != selected[step]:
                        continue
                    if (step == 0 and mode == state.get('excluded_mode')
                            and site == state.get('excluded_site', stop['site'])):
                        continue
                    options.append((seconds + service_seconds + MODE_COST.get(mode, 0),
                                    site_index, mode, site, seconds, seconds + service_seconds + stop['stay_seconds']))
            return tuple(sorted(options))

        def transition(locations, mode, site):
            starts, car_site, bike_site = locations
            return ((site,) * len(starts), site if mode == 'car' else car_site,
                    site if mode == 'bicycle' else bike_site)

        def action_id(step, site_index, mode):
            suffix = str(site_index) if stops[step].get('alternate_sites') else ''
            return f'{step}{MODE_CODES[mode]}{suffix}'

        @lru_cache(maxsize=None)
        def latest_start(step, locations):
            if step == len(stops):
                return state['deadline']
            # This is a snapshot of fixed route and service estimates. Within
            # the same locations, an earlier arrival can meet every deadline a
            # later one can meet. The search keeps one bound per location state.
            return max((min(self._deadline(state, stops[step]) - seconds,
                            latest_start(step + 1, transition(locations, mode, site)) - duration)
                        for _, _, mode, site, seconds, duration in choices(step, locations)),
                       default=float('-inf'))

        def feasible_choices(step, now, locations):
            for _, site_index, mode, site, seconds, duration in choices(step, locations):
                following = transition(locations, mode, site)
                if (now + seconds <= self._deadline(state, stops[step])
                        and now + duration <= latest_start(step + 1, following)):
                    yield action_id(step, site_index, mode), mode, site, seconds, now + duration, following

        if city.time > latest_start(0, initial):
            return (), ()
        weighted, feasible = [], {}
        frontier = {initial: city.time}
        weighted_state, weighted_time = initial, city.time
        for step in range(len(stops)):
            choice = next(feasible_choices(step, weighted_time, weighted_state), None)
            if choice is None:
                return (), ()
            preferred, _, _, _, weighted_time, weighted_state = choice
            weighted.append(preferred)
            next_frontier = {}
            for locations, time in frontier.items():
                for key, mode, site, seconds, arrival, following in feasible_choices(step, time, locations):
                    previous = feasible.get((step, key))
                    if previous is None or seconds < previous[2]:
                        feasible[(step, key)] = (mode, site, seconds)
                    next_frontier[following] = min(arrival, next_frontier.get(following, arrival))
            frontier = next_frontier
        actions = []
        for (step, key), (mode, site, seconds) in sorted(feasible.items()):
            stop = stops[step]
            name = city.sites[site]['building'].name[:48]
            activity = self._activity(stop)
            actions.append(CimAction(key, mode, f'{mode} to {name}, then {activity}', round(seconds / 60, 2),
                                     target=site, step=step, activity=activity,
                                     vehicle=bike.id if mode == 'bicycle' else car.id if mode == 'car' else None))
        return tuple(actions), tuple(weighted)

    def _offer(self, state, *, repair=False):
        city = self.city
        actions, weighted = self._evaluate(state)
        if not weighted:
            self._unmet(state, 'infeasible', active=repair)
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
            if not self._evaluate(state, [(action.kind, action.target) for action in plan])[1]:
                return False
            state['modes'] = [action.kind for action in plan]
            state['targets'] = [action.target for action in plan]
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
                     car_consent=state['car_consent'], bicycle=state.get('bicycle'))

        def reject(reason):
            if self._model_required(state):
                city._note('cim_itinerary_deferred', itinerary=state['id'], reason=reason,
                           participants=state['participants'], completed=state['completed'])
            else:
                self._unmet(state, reason, active=repair)
                return
            if repair:
                self._finish(state, reason)

        pending = city._cim_policy.decide(city, 'itinerary_replan' if repair else 'itinerary',
                                         state['participants'], facts, actions, weighted, apply,
                                         special=repair or self._model_required(state),
                                         model_required=self._model_required(state),
                                         recovery=['cim_itinerary_retry', state], reject=reject)
        return pending or accepted

    def _queue(self, state, when):
        self.city._once(f'cim_itinerary:{state["id"]}', when, 'cim_itinerary', state)

    def _unmet(self, state, reason, *, active):
        if active:
            self._finish(state, reason)
        else:
            self.city._note('cim_itinerary_unmet', itinerary=state['id'], reason=reason,
                            participants=state['participants'])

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

    def _remaining_targets(self, state):
        # Previously saved trips had a single authored address per stop.
        return state.get('targets') or [stop['site'] for stop in state['stops'][state['next']:]]

    def _repair(self, state, reason, *, mode=None):
        city = self.city
        targets = self._remaining_targets(state)
        target = targets[0]
        if mode is not None and not self._model_required(state):
            available = self._travel_times(state, state['starts'], target)
            available.pop(mode, None)
            for alternative in sorted(available, key=available.__getitem__):
                modes = [alternative, *state['modes'][1:]]
                if (available[alternative] <= CHEAP_DELAY
                        and self._evaluate(state, list(zip(modes, targets)))[1]):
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
        state.update(excluded_mode=mode, excluded_site=target)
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
        target = self._remaining_targets(state)[0]
        if state['phase'] == 'dwell':
            state['completed'].append(target)
            state['next'] += 1
            state['modes'].pop(0)
            if state.get('targets'):
                state['targets'].pop(0)
            state.pop('excluded_mode', None)
            state.pop('excluded_site', None)
            state['phase'] = 'depart'
            self._queue(state, city.time)
        elif state['phase'] == 'travel':
            self._observe(state, stop, target)
        elif state['phase'] == 'service':
            self._observe_service(state, stop, target)
        else:
            self._depart(state, stop, target)

    def _depart(self, state, stop, target):
        city = self.city
        mode = state['modes'][0]
        available = self._travel_times(state, state['starts'], target, modes=(mode,))
        if mode not in available or city.time + available[mode] > self._deadline(state, stop):
            self._repair(state, 'leg_unavailable', mode=mode)
            return
        if self._service_seconds(state, stop, target) is None:
            self._repair(state, 'service_unavailable')
            return
        participants = state['participants']
        movers = [pid for pid, origin in zip(participants, state['starts']) if origin != target]
        if mode in ('car', 'bicycle'):
            vehicle = self._car(state) if mode == 'car' else self._bicycle(state)
            if not city.fleet.dispatch(vehicle.id, target):
                if (city.fleet.last_dispatch_status in ('planning', 'blocked', 'limited')
                        and city.time + LEG_CHECK + available[mode] <= self._deadline(state, stop)):
                    self._queue(state, city.time + LEG_CHECK)
                    return
                self._repair(state, city.fleet.last_dispatch_status, mode=mode)
                return
            state['vehicle'] = vehicle.id
            for pid in movers:
                role = 'rider' if mode == 'bicycle' else ('driver' if pid == vehicle.driver else 'passenger')
                city._note('cim_vehicle_boarded', itinerary=state['id'], person=pid, vehicle=vehicle.id, role=role)
        elif movers:
            for pid, origin in zip(participants, state['starts']):
                if pid in movers:
                    city.transit.request_trip(pid, self._point(origin), self._point(target),
                                              allow_bus=mode == 'bus', require_bus=mode == 'bus')
        state.update(phase='travel', movers=movers)
        self._observe(state, stop, target)

    def _observe(self, state, stop, target):
        city = self.city
        mode = state['modes'][0]
        if mode in ('car', 'bicycle'):
            vehicle = city.fleet.vehicles[state['vehicle']]
            waiting_for_parking = vehicle.phase == 'waiting_for_parking' and city.time > self._deadline(state, stop)
            if vehicle.site != target or (vehicle.phase != 'parked' and not waiting_for_parking):
                self._queue(state, city.time + LEG_CHECK)
                return
            for pid in state['movers']:
                city.transit.record_idle_location(pid, self._point(target))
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
                        site = self._site_at(city.transit.exit_waiting_bus(pid)) or passenger.board_stop
                    locations.append(site)
                state['starts'] = locations
                if city.time >= self._deadline(state, stop):
                    self._finish(state, 'missed_commitment')
                else:
                    self._repair(state, 'last_bus_unavailable', mode=mode)
                return
        state['starts'] = [target] * len(state['participants'])
        if city.time > self._deadline(state, stop):
            self._finish(state, 'missed_commitment')
            return
        activity = self._activity(stop)
        if target not in city._active_sites:
            self._repair(state, 'site_closed')
            return
        if activity == ItineraryActivity.STAY:
            self._dwell(state, stop)
        else:
            person = city.residents[state['participants'][0]]
            if not city.begin_itinerary_service(person, target, activity.value):
                self._repair(state, 'service_unavailable')
                return
            state['phase'] = 'service'
            self._queue(state, min(city.time + LEG_CHECK, state['deadline']))

    def _observe_service(self, state, stop, target):
        city = self.city
        person = city.residents[state['participants'][0]]
        if person.state == 'cim_service_completed':
            person.state = 'cim_itinerary'
            self._dwell(state, stop)
        elif city.time >= state['deadline']:
            city.cancel_itinerary_service(person.id)
            self._finish(state, 'service_timeout')
        elif person.state == 'cim_service_failed':
            person.state = 'cim_itinerary'
            self._repair(state, 'service_unavailable')
        else:
            self._queue(state, min(city.time + LEG_CHECK, state['deadline']))

    def _dwell(self, state, stop):
        state['phase'] = 'dwell'
        self._queue(state, self.city.time + stop['stay_seconds'])
