"""Event-driven civilian choices backed by a local llama.cpp server."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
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
from cim_planning import CimAction, CimPlan, DecisionContext, PendingDecision, PlannerMode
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
    """Loopback-only llama.cpp adapter for CIM action proposals."""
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
        content = self._request(body)
        letter = content.strip()
        if len(letter) != 1 or letter not in letters:
            raise ValueError('Model returned an unavailable option')
        return letters.index(letter)

    def _request(self, body):
        # A constrained CIM reply belongs in message.content, independent of a
        # model template's default reasoning mode.
        body.update(chat_template_kwargs={'enable_thinking': False}, reasoning_effort='none')
        request = Request(self.url, data=dumps(body).encode(), headers={'Content-Type': 'application/json'})
        with self.opener.open(request, timeout=self.timeout) as response:
            message = loads(response.read(64 * 1024))['choices'][0]['message']
        if not isinstance(message.get('content'), str):
            raise ValueError('Expected a model action proposal')
        return message['content']

    def propose(self, context):
        prompt = context.prompt()
        prompt.pop('weighted_plan')
        steps = len(context.weighted_plan)
        rules = []
        for step in range(steps):
            ids = [action.id for action in context.actions if action.step == step]
            rules.append(f"step{step} ::= " + " | ".join(dumps(dumps(key)) for key in ids))
        sequence = (' ' + dumps(',') + ' ').join(f'step{step}' for step in range(steps))
        plan = dumps('[') + ' ' + sequence + ' ' + dumps(']')
        if context.model_required:
            plan += ' | ' + dumps('[]')
        grammar = 'root ::= ' + plan + '\n' + '\n'.join(rules)
        deferral = ' Use an empty array to decline or defer the request.' if context.model_required else ''
        body = dict(messages=[
            dict(role='system', content=(
                'Plan for the listed civilian participants. Return a JSON array of action IDs, '
                'one per step in order. Respect schedules, preferences, available transport and '
                'commitments. Build the whole requested plan from the offered actions.' + deferral)),
            dict(role='user', content=dumps(prompt, ensure_ascii=True, separators=(',', ':')))],
            max_tokens=max(16, 12 * steps), temperature=0, stream=False, grammar=grammar)
        result = loads(self._request(body))
        if not isinstance(result, list) or any(type(key) is not str for key in result):
            raise ValueError('Expected a JSON array of action IDs')
        return CimPlan(context.request_id, tuple(result))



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
    def __init__(self, model, *, daily_calls=24, weights=None, mode=PlannerMode.HYBRID,
                 background=True, replay_leisure=False):
        if type(daily_calls) is not int or daily_calls < 0:
            raise ValueError('Daily model call limit must be a nonnegative integer')
        self.model = model
        self.daily_calls = daily_calls
        self.weights = weights if weights is not None else DecisionWeights()
        self.mode = PlannerMode(mode)
        self.background = background
        self.replay_leisure = replay_leisure
        self._venue_revision = None
        self._venues = ()

    @classmethod
    def from_environment(cls):
        url = environ.get('CIM_LLM_URL')
        path = environ.get('CIM_DECISION_WEIGHTS')
        mode = environ.get('CIM_PLANNER')
        if url or path or mode:
            model = LocalModel(url, timeout=float(environ.get('CIM_LLM_TIMEOUT', '8'))) if url else None
            return cls(model, mode=mode or PlannerMode.HYBRID,
                       daily_calls=int(environ.get('CIM_LLM_DAILY_CALLS', '24')),
                       weights=DecisionWeights.load(path))
        return None

    def _propose(self, context, legacy_options):
        if (self.replay_leisure and legacy_options is not None) or not hasattr(self.model, 'propose'):
            options = legacy_options or context.actions
            index = self.model.choose(context.facts, options)
            if type(index) is not int or not 0 <= index < len(options):
                raise ValueError('Model selected an invalid candidate')
            return CimPlan(context.request_id, (context.actions[index].id,))
        return self.model.propose(context)

    def decide(self, city, decision, participants, facts, actions, weighted, apply, *,
               special=False, recovery=None, scores=None, legacy_options=None, trace=True, reject=None,
               weighted_alternates=(), model_required=False):
        """Return True if a proposal is pending. Apply is called only on the sim thread."""
        key = 'cim_choice:' + decision + ':' + ','.join(map(str, participants))
        pending = getattr(city, '_cim_pending', {})
        if key in pending:
            return True
        request = DecisionContext(f'{key}:{getattr(city, "_sequence", 0)}:{city.time}', decision,
                                  tuple(participants), city.time, deepcopy(facts), tuple(actions), tuple(weighted),
                                  special, model_required)
        weighted_plan = CimPlan(request.request_id, request.weighted_plan)
        primary = weighted_plan.validate(request)
        compare = len(actions) > len(weighted) or special
        wants_model = (self.mode == PlannerMode.MODEL_ALL or self.mode == PlannerMode.HYBRID and special
                       or self.replay_leisure and decision == 'off_time')
        offered = list(range(len(actions))) if wants_model and compare and not getattr(city, '_cim_recovering', False) else []
        legacy_note = [asdict(option) for option in legacy_options] if legacy_options is not None else None

        def finish(proposal=None, elapsed=None, reason=None):
            chosen, source = (), 'deferred'
            if proposal is not None:
                try:
                    proposed = proposal.validate(request)
                except (AttributeError, ValueError, TypeError) as error:
                    reason = type(error).__name__
                else:
                    if not proposed:
                        reason = 'model_deferred'
                    elif apply(proposed):
                        chosen, source = proposed, 'local_llm'
                    else:
                        reason = 'stale_action'
            committed = source == 'local_llm'
            if not committed and not model_required:
                chosen, source = primary, 'rule'
                committed = apply(primary)
                if not committed:
                    for fallback in weighted_alternates:
                        candidate = CimPlan(request.request_id, fallback).validate(request)
                        if apply(candidate):
                            chosen, committed = candidate, True
                            break
            if not committed:
                if reject is not None:
                    reject(reason or 'infeasible')
                elif elapsed is not None and self.background and recovery is not None:
                    city._recover_cim_choice(key, recovery)
            if trace:
                counter = {'local_llm': 'cim_llm_choices', 'rule': 'cim_rule_choices',
                           'deferred': 'cim_deferred_choices'}[source]
                city.counters[counter] += 1
                indices = {option.id: index for index, option in enumerate(actions)}
                city._note('cim_decision', person=participants[0], decision=decision,
                           options=legacy_note if legacy_note is not None else [asdict(a) for a in actions],
                           selected=indices[chosen[0].id] if chosen else None,
                           default=indices[primary[0].id] if not model_required else None, offered=offered,
                           plan=[a.id for a in chosen], source=source, reason=reason, inference_ms=elapsed,
                           context=facts, scores=scores, committed=committed)

        if not offered:
            if model_required:
                reason = 'checkpoint_pending' if getattr(city, '_cim_recovering', False) else 'model_required'
            else:
                reason = 'weighted_commute' if decision == 'commute' else None
            finish(reason=reason)
            return False
        day = int(city.time // DAY)
        if city.counters.get('cim_llm_budget_day') != day:
            city.counters['cim_llm_budget_day'] = day
            city.counters['cim_llm_calls_today'] = 0
        if self.model is None or city.counters['cim_llm_calls_today'] >= self.daily_calls:
            finish(reason='daily_budget' if self.model is not None else 'no_model')
            return False
        if self.background and recovery is not None and len(pending) >= 4:
            finish(reason='planner_busy')
            return False
        city.counters['cim_llm_calls_today'] += 1
        if self.background and recovery is not None:
            if city._cim_executor is None:
                city._cim_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='cim-planner')
            future = city._cim_executor.submit(self._model_result, request, legacy_options)
            pending[key] = PendingDecision(future, finish, perf_counter())
            city._once(key, city.time + 120, 'cim_choice_expired', recovery)
            return True
        finish(*self._model_result(request, legacy_options))
        return False

    def _model_result(self, request, legacy_options):
        started = perf_counter()
        proposal, reason = None, None
        try:
            proposal = self._propose(request, legacy_options)
        except (OSError, ValueError, KeyError, IndexError, TypeError, RuntimeError) as error:
            reason = type(error).__name__
        return proposal, round((perf_counter() - started) * 1000, 2), reason

    def select(self, city, person, decision, context, choices, default, *, scores=None, execute=None,
               recovery=None, special=False):
        selected = default
        actions = tuple(CimAction(str(i), choice.kind, choice.details, choice.travel_minutes,
                                  choice.relaxation_minutes) for i, choice in enumerate(choices))

        def apply(plan):
            nonlocal selected
            index = int(plan[0].id)
            if execute is not None and not execute(index):
                return False
            selected = index
            return True

        pending = self.decide(city, decision, (person.id,), context, actions, (str(default),), apply,
                              recovery=recovery, scores=scores, legacy_options=choices, special=special)
        return None if pending else selected

    def choose_commute(self, city, person, *, depart=None):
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
        recurring = (not self.replay_leisure and len({observation.day for observation in history}) >= 2
                     and city.counters.get(f'cim_commute_reviewed:{person.id}', -1) < history[-1].day)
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
        if recurring:
            city.counters[f'cim_commute_reviewed:{person.id}'] = history[-1].day
            context['routine_review'] = 'Parking difficulty recurred on different days'
        home, workplace = person.home, person.workplace

        def apply(index):
            if (person.state != 'home' or person.home != home or person.workplace != workplace
                    or city.time % DAY >= city._shift_end(person)
                    or city._awaiting_commute_admission(person.id)):
                return False
            kind = choices[index].kind
            if kind == 'car' and not (car.phase == 'parked' and car.fuel_liters > 0):
                return False
            if kind == 'bus' and not any(bus.service_until > city.time and bus.fuel_liters > 0
                                         for bus in city.transit.buses.values()):
                return False
            if recurring and person.mode != kind:
                city._note('cim_routine_changed', person=person.id, decision='commute', previous=person.mode, mode=kind)
            person.mode = kind
            if depart is not None:
                depart(person)
            return True

        pending = self.select(city, person, 'commute', context, choices, default, scores=costs,
                              execute=apply, recovery=['leave', person.id] if depart else None, special=recurring)
        return pending is None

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
        home = person.home

        def apply(index):
            if (person.state != 'home' or person.home != home
                    or city._awaiting_commute_admission(person.id)):
                return False
            deadline = midnight + BEDTIME - city.time
            if deadline < MIN_RELAXATION:
                return False
            option, site = choices[index], destinations[index]
            if site is not None:
                if site not in city._active_sites or close_at(city, site, city.time) is None:
                    if index != default:
                        return False
                    option, site = choices[0], None
            if site is not None:
                start = city.sites[home]['walk_point']
                destination = city.sites[site]['walk_point']
                try:
                    city.transit.request_trip(person.id, start, destination, allow_bus=False)
                except (ValueError, RuntimeError):
                    city._note('leisure_fallback', person=person.id, reason='route_unavailable', site=site)
                    if index != default:
                        return False
                    option = choices[0]
                else:
                    city.visits[person.id] = dict(site=site, purpose='relaxation', origin=home, previous='home')
                    person.state = 'visiting'
                    city._note('leisure_trip_started', person=person.id, site=site)
                    return True
            start_relaxation(city, person, min(deadline, option.relaxation_minutes * 60), 'private')
            return True

        self.select(city, person, 'off_time', context, choices, default, scores=scores, execute=apply,
                    recovery=['cim_off_time', [person.id, day]])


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
