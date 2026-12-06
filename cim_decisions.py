"""Event-driven civilian choices backed by a local llama.cpp server."""
from collections import Counter
from dataclasses import asdict, dataclass
from json import dumps, loads
from math import dist, isfinite
from os import environ
from time import perf_counter
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from building_operations import operation_for
from cim_policy import DecisionWeights
from households import DAY
from models import BuildablePhase


BEDTIME = 22 * 3600
MIN_RELAXATION = 20 * 60
PUBLIC_WALK_LIMIT = 18 * 60
WEEKDAYS = ('Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su')


class LocalOnlyRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise HTTPError(req.full_url, code, 'Local model redirects are disabled', headers, fp)


class LocalModel:
    """Constrain each llama.cpp response to the letter of a feasible option."""
    def __init__(self, url, *, timeout=1.5):
        parts = urlsplit(url)
        if (parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', '::1', 'localhost')
                or parts.username or parts.query or parts.fragment or parts.path not in ('', '/')):
            raise ValueError('CIM_LLM_URL must be a loopback HTTP origin, such as http://127.0.0.1:8090')
        if not isfinite(timeout) or timeout <= 0:
            raise ValueError('Model timeout must be positive and finite')
        self.url = url.rstrip('/') + '/v1/chat/completions'
        self.timeout = timeout
        self.opener = build_opener(ProxyHandler({}), LocalOnlyRedirects())

    def choose(self, context, candidates):
        letters = 'ABC'[:len(candidates)]
        options = [dict(letter=letter, **asdict(option)) for letter, option in zip(letters, candidates)]
        body = dict(
            messages=[dict(role='system', content=(
                'Choose a realistic option for a civilian. Respect their commitments and preference. '
                'Use the given travel times and recent experience. For leisure balance recovery '
                'and a change of scene against travel time. Give just the option letter.')),
                dict(role='user', content=dumps(dict(context=context, options=options), ensure_ascii=True))],
            max_tokens=2, temperature=0, stream=False,
            grammar='root ::= ' + ' | '.join(dumps(letter) for letter in letters),
        )
        request = Request(self.url, data=dumps(body).encode(), headers={'Content-Type': 'application/json'})
        with self.opener.open(request, timeout=self.timeout) as response:
            content = loads(response.read(64 * 1024))['choices'][0]['message']['content']
        if not isinstance(content, str):
            raise ValueError('Expected a model option letter')
        letter = content.strip()
        if len(letter) != 1 or letter not in letters:
            raise ValueError('Model returned an unavailable option')
        return letters.index(letter)


@dataclass(frozen=True)
class Choice:
    kind: str
    details: str
    travel_minutes: int = 0
    relaxation_minutes: int = 0


@dataclass(frozen=True)
class Venue:
    site: str
    hours: str

    def close_at(self, clock):
        midnight = int(clock // DAY) * DAY
        if self.hours == '24/7':
            return midnight + DAY
        weekday = int(clock // DAY) % len(WEEKDAYS)
        for rule in self.hours.split(';'):
            try:
                days, period = rule.strip().split()
                start, end = period.split('-')
                opens, closes = (_clock_seconds(t) for t in (start, end))
                for span in days.split(','):
                    first, _, last = span.partition('-')
                    if (WEEKDAYS.index(first) <= weekday <= WEEKDAYS.index(last or first)
                            and opens <= clock - midnight < closes):
                        return midnight + closes
            except ValueError:
                continue
        return None


def _clock_seconds(value):
    hours, minutes = (int(part) for part in value.split(':'))
    if not (0 <= hours < 24 and 0 <= minutes < 60 or hours == 24 and minutes == 0):
        raise ValueError('Invalid opening hour')
    return hours * 3600 + minutes * 60


def _walking_time(city, source, destination):
    try:
        return city.transit.walking_cost(city.sites[source]['walk_point'], city.sites[destination]['walk_point'])
    except ValueError:
        return float('inf')


class CimDecisions:
    def __init__(self, model, *, daily_calls=24, weights=None):
        if type(daily_calls) is not int or daily_calls < 0:
            raise ValueError('Daily model call limit must be a nonnegative integer')
        self.model = model
        self.daily_calls = daily_calls
        self.weights = weights if weights is not None else DecisionWeights()
        self._venue_revision = None
        self._venues = ()

    @classmethod
    def from_environment(cls):
        url = environ.get('CIM_LLM_URL')
        path = environ.get('CIM_DECISION_WEIGHTS')
        if url or path:
            model = LocalModel(url, timeout=float(environ.get('CIM_LLM_TIMEOUT', '1.5'))) if url else None
            return cls(model, daily_calls=int(environ.get('CIM_LLM_DAILY_CALLS', '24')),
                       weights=DecisionWeights.load(path))
        return None

    def select(self, city, person, decision, context, choices, default, *, scores=None):
        day = int(city.time // DAY)
        selected, source, elapsed, reason = default, 'rule', None, None
        offered = list(range(len(choices))) if decision == 'off_time' and len(choices) > 1 else []
        if offered:
            if city.counters.get('cim_llm_budget_day') != day:
                city.counters['cim_llm_budget_day'] = day
                city.counters['cim_llm_calls_today'] = 0
            if self.model is not None and city.counters['cim_llm_calls_today'] < self.daily_calls:
                city.counters['cim_llm_calls_today'] += 1
                started = perf_counter()
                try:
                    index = self.model.choose(context, [choices[i] for i in offered])
                    if type(index) is not int or not 0 <= index < len(offered):
                        raise ValueError('Model selected an invalid candidate')
                    selected, source = offered[index], 'local_llm'
                except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
                    reason = type(error).__name__
                elapsed = round((perf_counter() - started) * 1000, 2)
            else:
                reason = 'daily_budget' if self.model is not None else 'no_model'
        elif decision == 'commute':
            reason = 'weighted_commute'
        city.counters['cim_llm_choices' if source == 'local_llm' else 'cim_rule_choices'] += 1
        city._note('cim_decision', person=person.id, decision=decision, options=[asdict(c) for c in choices],
                   selected=selected, default=default, offered=offered, source=source, reason=reason, inference_ms=elapsed,
                   context=context, scores=scores)
        return selected

    def choose_commute(self, city, person):
        if person.workplace not in city._workplaces or city._awaiting_commute_admission(person.id):
            return
        car = city.fleet.vehicles.get(person.car_id)
        available_car = car is not None and car.phase == 'parked' and car.fuel_liters > 0
        available_bus = any(bus.service_until > city.time and bus.fuel_liters > 0 for bus in city.transit.buses.values())
        if not (available_car or available_bus):
            if person.mode != 'walk':
                walk = _walking_time(city, person.home, person.workplace)
                if walk > self.weights.planned_walk_limit_minutes * 60:
                    return
                self.select(city, person, 'commute', dict(prior_mode=person.mode),
                            [Choice('walk', 'Walk the whole trip', round(walk / 60, 2))], 0)
                person.mode = 'walk'
            return
        history = city.parking_trips.preferences.prior_parking(
            person.id, home=person.home, workplace=person.workplace, day=int(city.time // DAY))
        walk = _walking_time(city, person.home, person.workplace)
        choices = []
        if isfinite(walk) and (person.mode == 'walk' or walk <= self.weights.planned_walk_limit_minutes * 60):
            choices.append(Choice('walk', 'Walk the whole trip', round(walk / 60, 2)))
        if available_car:
            drive = self._drive_time(city, person, car)
            if isfinite(drive):
                choices.append(Choice('car', 'Drive, park in an eligible lot, and walk to work', round(drive / 60, 2)))
        if available_bus:
            try:
                transit = city.transit.journey_path(city.sites[person.home]['walk_point'],
                    city.sites[person.workplace]['walk_point'], require_bus=True).cost
                choices.append(Choice('bus', 'Walk to the bus, ride, then walk to work', round(transit / 60, 2)))
            except ValueError:
                pass
        if not choices:
            return
        costs = [self.weights.commute_score(choice.kind, choice.travel_minutes, person.mode, len(history))
                 for choice in choices]
        default = min(range(len(choices)), key=lambda i: (costs[i], choices[i].kind != person.mode, i))
        context = dict(decision='morning commute', parking_experiences=[v.reason for v in history[-3:]],
                       prior_mode=person.mode, car_at_home=available_car and car.site == person.home, commitment='get to work',
                       parking_note='The listed drive includes an available parking alternative')
        proposed = self.select(city, person, 'commute', context, choices, default, scores=costs)
        person.mode = choices[proposed].kind

    @staticmethod
    def _drive_time(city, person, car):
        from mobility import vehicle_route_points
        from models import polyline_length

        origins = city.fleet.site_lane_positions(car.site)
        if not origins:
            return float('inf')
        limit = city.commute_policy.parking_walk_seconds
        try:
            to_car = city.transit.walking_cost(city.sites[person.home]['walk_point'], city.parking_trips._car_point(car))
        except ValueError:
            return float('inf')
        if to_car > limit:
            return float('inf')
        alternatives = city.parking_trips.access.candidates(person.workplace, max_distance=limit * 4.4)[:4]
        router = city.transit.traffic._native_backend(city.city)
        speed = city.transit.traffic.speed_mph * 22 / 15
        target = city.sites[person.workplace]['walk_point']
        for sid in (person.workplace, *alternatives):
            endpoint = city.fleet.sites[sid]
            space_id = city.fleet._available_space(car, sid)
            if endpoint['road_position'] is None or space_id is False:
                continue
            lot = endpoint.get('parking_lot')
            space = lot.space(space_id) if lot is not None else None
            point = space.position if space is not None else endpoint['walk_point']
            try:
                last_walk = city.transit.walking_cost(point, target)
            except ValueError:
                continue
            if last_walk > limit:
                continue
            routes = (router.find_route(start, end) for start in origins for end in city.fleet.site_lane_positions(sid))
            length = min((polyline_length(vehicle_route_points(route)) for route in routes if route is not None),
                         default=float('inf'))
            if isfinite(length) and car.fuel_liters >= length / 5280 * car.liters_per_mile:
                return to_car + length / speed + last_walk
        return float('inf')

    def _available_venues(self, city):
        revision = (id(city), city.scene_revision)
        if self._venue_revision != revision:
            venues = []
            for sid, site in city.sites.items():
                building = site['building']
                tags = building.source_tags
                if building.phase != BuildablePhase.OPERATIONAL or tags.get('access') in ('private', 'no', 'customers'):
                    continue
                authored = operation_for(building)['role'] == 'recreation'
                if authored or tags.get('amenity') == 'library':
                    hours = tags.get('opening_hours') or ('Mo-Su 08:00-22:00' if authored else '')
                    if hours:
                        venues.append(Venue(sid, hours))
            self._venues, self._venue_revision = tuple(venues), revision
        return self._venues

    def off_time(self, city, person, day):
        midnight = day * DAY
        remaining = midnight + BEDTIME - city.time
        if remaining < MIN_RELAXATION:
            city._note('leisure_missed', person=person.id, reason='no_off_duty_window')
            return
        if person.state != 'home' or city._awaiting_commute_admission(person.id):
            off_time_event(city, person.id, day, city.time + 15 * 60)
            return
        home_point = city.sites[person.home]['walk_point']
        choices = [Choice('private', 'Quiet leisure at home', relaxation_minutes=int(min(45, remaining / 60)))]
        destinations = [None]
        nearby = sorted((venue for venue in self._available_venues(city) if venue.site != person.home
                         and venue.close_at(city.time) is not None),
                        key=lambda venue: dist(home_point, city.sites[venue.site]['walk_point']))[:2]
        for venue in nearby:
            if dist(home_point, city.sites[venue.site]['walk_point']) > PUBLIC_WALK_LIMIT * 4.4:
                continue
            outbound = _walking_time(city, person.home, venue.site)
            if outbound > PUBLIC_WALK_LIMIT:
                continue
            inbound = _walking_time(city, venue.site, person.home)
            close = venue.close_at(city.time)
            minutes = min(40, (remaining - outbound - inbound) / 60, (close - city.time - outbound) / 60)
            if minutes >= MIN_RELAXATION / 60:
                name = city.sites[venue.site]['building'].name[:80]
                choices.append(Choice('public', f'Unwind at {name}', round((outbound + inbound) / 60), int(minutes)))
                destinations.append(venue.site)
        wants_out = (person.id * 17) % 5 < 3
        scores = [self.weights.leisure_score(choice.kind, choice.relaxation_minutes, choice.travel_minutes, wants_out)
                  for choice in choices]
        default = max(range(len(choices)), key=scores.__getitem__)
        context = dict(decision='after-shift or free afternoon', minutes_before_bedtime=int(remaining / 60),
                       preference='change of scene' if wants_out else 'quiet time at home',
                       has_job=bool(person.worker and person.workplace))
        selected = self.select(city, person, 'off_time', context, choices, default, scores=scores)
        option, site = choices[selected], destinations[selected]
        if site is not None:
            start = city.sites[person.home]['walk_point']
            destination = city.sites[site]['walk_point']
            try:
                city.transit.request_trip(person.id, start, destination, allow_bus=False)
            except (ValueError, RuntimeError):
                city._note('leisure_fallback', person=person.id, reason='route_unavailable', site=site)
                option = choices[0]
            else:
                city.visits[person.id] = dict(site=site, purpose='relaxation', origin=person.home, previous='home')
                person.state = 'visiting'
                city._note('leisure_trip_started', person=person.id, site=site)
                return
        start_relaxation(city, person, option.relaxation_minutes * 60, 'private')


def close_at(city, site, time):
    building = city.sites[site]['building']
    hours = building.source_tags.get('opening_hours', 'Mo-Su 08:00-22:00')
    return Venue(site, hours).close_at(time)


def arrive_at_relaxation(city, person, visit):
    now = city.time
    closing = close_at(city, visit['site'], now)
    homebound = _walking_time(city, visit['site'], visit['origin'])
    until = min(closing or now, int(now // DAY) * DAY + BEDTIME - homebound, now + 40 * 60)
    if until - now >= MIN_RELAXATION:
        start_relaxation(city, person, until - now, 'public')
    else:
        city._note('leisure_interrupted', person=person.id, reason='insufficient_time_at_venue', site=visit['site'])
        city._leave_service(person.id)


def off_time_event(city, pid, day, due):
    city._once(f'cim_off_time:{pid}:{day}', due, 'cim_off_time', [pid, day])


def schedule_off_time(city):
    day = int(city.time // DAY)
    midnight = day * DAY
    for person in city.residents.values():
        start = city._shift_end(person) + 10 * 60 if person.worker and person.workplace else 16 * 3600
        due = midnight + start + (person.id % 11) * 60
        if due >= city.time and due < midnight + BEDTIME - MIN_RELAXATION:
            off_time_event(city, person.id, day, due)


def start_relaxation(city, person, seconds, kind):
    person.state = 'relaxing'
    city._once(f'cim_relaxation_end:{person.id}', city.time + seconds,
               'cim_relaxation_end', [person.id, city.time, kind])
    city._note('leisure_started', person=person.id, kind=kind, planned_seconds=seconds)


def finish_relaxation(city, pid, started, kind):
    person = city.residents[pid]
    if person.state != 'relaxing':
        return
    seconds = city.time - started
    city.counters[f'leisure_{kind}_completed'] += 1
    city.counters[f'leisure_{kind}_seconds'] += seconds
    city._note('leisure_finished', person=pid, kind=kind, seconds=seconds)
    if kind == 'public':
        city._leave_service(pid)
    else:
        person.state = 'home'
