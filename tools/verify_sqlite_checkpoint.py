"""Exercise the desktop map file actions with real native gameplay and no graphical frontend."""
import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
import gc
import hashlib
import math
import json
from pathlib import Path
import platform
import sqlite3
import statistics
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from city import CityMap, Terrain
from city_simulation import CitySimulation
from construction import ConstructionSimulation, UnlimitedConstructionProvider
from land_ports import ensure_western_land_port
from models import BuildablePhase
from resources import load_construction_catalog
from simulation import TrafficSimulation
from traffic_testbed import RoadVehicleSimulation
from ui.files import FileActionsMixin
from ui.gameplay import CityGameplayMixin, retire_city_runtime
from ui.interactions import InteractionMixin
from ui_tools.tools.road_tool import BuildingTool


class Desktop(FileActionsMixin, CityGameplayMixin, InteractionMixin):
    """Use normal file, runtime and traffic actions; omit Tk dialogs and rendering."""
    def __init__(self, city, runtime=None):
        self.root = None
        self.tools = []
        self.simulation = TrafficSimulation()
        self.city_map = city
        self.unit_system = 'metric'
        self.camera_x, self.camera_y, self.camera_zoom = 23., 42., 1.25
        self.camera = dict(target=[13., 41., 7.], yaw=28., pitch=72., distance=580.)
        traffic = runtime.transit.traffic if runtime else RoadVehicleSimulation(update_mode='cpp')
        construction = (runtime.construction if runtime else None) or ConstructionSimulation(
            *load_construction_catalog(), UnlimitedConstructionProvider(), road_vehicles=traffic)
        self.road_vehicles = self.test_traffic = traffic
        self.construction_simulation = construction
        self.city_simulation = runtime or CitySimulation(city, traffic, construction)
        self.blank_map = True

    def select_lane(self, lane):
        self.selected_lane = lane

    def redraw_world(self):
        pass

    def camera_3d_state(self):
        return self.camera

    def restore_3d_camera(self, camera):
        self.camera = camera

    def close(self):
        retire_city_runtime(self.city_simulation)


def file_action(desktop, path, save):
    dialog = 'asksaveasfilename' if save else 'askopenfilename'
    with patch('ui.files.filedialog.' + dialog, return_value=str(path)), patch('ui.files.messagebox.showerror') as errors:
        before = time.perf_counter()
        if save:
            desktop.save_state()
        else:
            desktop.load_state()
        seconds = time.perf_counter() - before
    if errors.called:
        raise AssertionError(errors.call_args.args[1])
    return seconds


def build_coupled():
    city = CityMap(terrain=Terrain(trees=[]))
    city.add_road([(0,30),(4500,30)], road_id='main')
    tool = BuildingTool(SimpleNamespace(city_map=city, redraw_world=lambda: None))
    def place(template, x, y=70):
        tool.selected_spec = next(s for s in tool.specs if s.id == template)
        building = tool.place_building((x,y))
        building.phase = BuildablePhase.OPERATIONAL
        return building
    recipient = place('small_house',600)
    home = place('small_house',200)
    target = place('small_house',3200)
    place('cafe',3400)
    bakery = place('bakery',3600)
    market = place('market',3300)
    stops = [place('bus_stop',x,50).id for x in (200,3200)]
    desktop = Desktop(city)
    sim = desktop.city_simulation
    try:
        sim.create_line(stops)
        sim.invite_household(recipient.id,3)
        truck = sim.commission_truck(market.id)
        sim.import_resources(market.id,'food',9)
        sim.import_resources(bakery.id,'steel',25)
        # Normal logistics reserves the finite stock, loads it and admits the truck.
        for _ in range(20):
            sim.update(30)
            if truck.phase=='driving' and truck.cargo.get('food',0)>0:
                break
        else:
            raise AssertionError('Freight did not reach its loaded outbound road leg')
        family = sim.invite_household(home.id,3,car=True)
        sim.relocate(family.id,target.id)
        for _ in range(10):
            sim.update(3)
            if any(bus.passengers for bus in sim.transit.buses.values()):
                break
        job = dict(sim.jobs[truck.id])
        if not (truck.phase=='driving' and truck.reserved_space_id and
                job['stage']=='outbound' and truck.cargo.get('food')==job['amount'] and
                any(bus.passengers for bus in sim.transit.buses.values())):
            raise AssertionError('Coincident freight, physical parking claim and rider roster required')
        return desktop, dict(truck=truck.id, resource=job['resource'], amount=job['amount'],
                             source=job['source'], destination=job['destination'], household=family.id,
                             moving_to=target.id, deliveries_at_save=sim.deliveries, stock_site=bakery.id)
    except BaseException:
        desktop.close()
        raise


def build_arcata(population):
    from tools.live_city_fixture import build_live_city
    def with_desktop_construction(city,traffic):
        works = ConstructionSimulation(*load_construction_catalog(),UnlimitedConstructionProvider(),road_vehicles=traffic)
        return CitySimulation(city,traffic,works)
    with patch('tools.live_city_fixture.CitySimulation',with_desktop_construction):
        runtime, info = build_live_city('arcata',population,42,lambda *_:None)
    ensure_western_land_port(runtime.city)
    runtime.sync_network()
    runtime.sync_buildings()
    return Desktop(runtime.city, runtime), info


def observe(desktop):
    sim = desktop.city_simulation
    store = sim.relationship_store.connection
    return dict(
        time=sim.time, households=len(sim.households), people=len(sim.residents),
        fleet=len(sim.fleet.vehicles), active_actor_ids=sorted(car.id for car in sim.transit.traffic.cars),
        native_cars={car.id: [round(car.distance,7), round(car.speed,7), *map(lambda f:round(f,7),car.position)]
                     for car in sim.transit.traffic.cars},
        native_walkers={p.id:[round(p.distance,7),round(p.x,7),round(p.y,7),bool(p.waiting)]
                        for p in sim.transit.engine.pedestrian_states()},
        parking={v.id:[v.phase,v.site,v.parking_space_id,v.destination,v.reserved_space_id]
                 for v in sim.fleet.vehicles.values()},
        riders=[list(r) for r in store.execute('SELECT bus_id,person_id,boarding_order FROM transit_rider ORDER BY bus_id,boarding_order')],
        assignments=[list(r) for r in store.execute('SELECT person_id,vehicle_id FROM driver_assignment ORDER BY person_id')],
        freight={v:dict(j) for v,j in sim.jobs.items()},
        cargo={v.id:dict(v.cargo) for v in sim.fleet.vehicles.values() if v.cargo},
        phases=dict(Counter(row.state for row in sim.residents.values())),
        shift_events=sorted([kind,person,round(when,7)] for when,_,kind,(_,person) in sim._events
                           if kind in ('leave','return_person')),
        stock=[list(r) for r in store.execute('SELECT holder_kind,holder_id,resource_id,amount FROM supply_balance WHERE amount<>0 ORDER BY 1,2,3')],
        deliveries=sim.deliveries, roads=len(sim.city.roads), buildings=len(sim.city.buildings),
        parking_lots=len(sim.city.parking_lots), unit_system=desktop.unit_system,
        view=[desktop.camera_x,desktop.camera_y,desktop.camera_zoom,desktop.camera],
    )


def resume_freight(desktop, sample, postfile):
    sim = desktop.city_simulation
    vid = sample['truck']
    before = sim.time
    sim.update(.05)
    assert abs(sim.time-before-.05)<1e-7
    for _ in range(20):
        if sim.deliveries > sample['deliveries_at_save']:
            break
        sim.update(30)
    expected = sample['deliveries_at_save'] + 1
    assert sim.deliveries == expected
    assert not sim.fleet.vehicles[vid].cargo.get(sample['resource'],0)
    assert sim.jobs.get(vid,{}).get('stage','return') == 'return'
    assert sim.sites[sample['stock_site']]['building'].inventory.amounts['steel'] == 25
    # Reopen after unloading but before letting this map continue. The same
    # shipment must not get credited again, even across a second checkpoint.
    delivered_at = sim.time
    stock_after = sim.sites[sample['destination']]['building'].inventory.amounts.get(sample['resource'],0)
    assert stock_after > 0 and stock_after <= sample['amount']
    file_action(desktop,postfile,True)
    file_action(desktop,postfile,False)
    sim = desktop.city_simulation
    assert sim.sites[sample['destination']]['building'].inventory.amounts.get(sample['resource'],0)==stock_after
    sim.update(120)
    assert sim.deliveries == expected and not sim.fleet.vehicles[vid].cargo.get(sample['resource'],0)
    return dict(deliveries=sim.deliveries,amount=sample['amount'],stock_at_first_unload=stock_after,
                first_unload_observed_at=delivered_at,after_second_open_advanced_to=sim.time,
                finite_control_stock=sim.sites[sample['stock_site']]['building'].inventory.amounts['steel'])


def stats(samples):
    return dict(seconds=samples,median_seconds=statistics.median(samples))


def verify(output, scenario, runs, population):
    from world_file import read_world_file
    output.mkdir(parents=True,exist_ok=True)
    source, details = build_coupled() if scenario=='coupled' else build_arcata(population)
    try:
        expected = observe(source)
        paths = {ext:output/(scenario+'.'+ext) for ext in ('json','sqlite3')}
        times = {k:dict(save=[],open=[]) for k in paths}
        for i in range(runs):
            for ext in (list(paths) if i%2==0 else reversed(paths)):
                times[ext]['save'].append(file_action(source,paths[ext],True))
        result = dict(scenario=scenario,source=details,runs=runs,measurements={},
                      save_state={k:expected[k] for k in ('time','households','people','fleet','roads','buildings','parking_lots')},
                      environment=dict(python=sys.version,sqlite=sqlite3.sqlite_version,platform=platform.platform()))
        if scenario=='coupled':
            result['start_evidence']=expected
        # Normalize Python tuples and JSON object keys to the v10 file representation.
        baseline = read_world_file(paths['json'])
        restored_file = json.loads(json.dumps(read_world_file(paths['sqlite3']),allow_nan=False))
        from checkpoint_construction import capture_construction
        expected_extension = {'gameplay':{}}
        capture_construction(source.city_simulation,expected_extension)
        addon = restored_file.pop('construction')
        assert 'construction' not in baseline
        assert addon == json.loads(json.dumps(expected_extension['construction'],allow_nan=False))
        only_construction = {trip['id'] for trip in addon['trips'] if trip['phase']=='active'}
        actors = restored_file['gameplay']['transport']['actors']
        legacy_ids = {a['id'] for a in baseline['gameplay']['transport']['actors']}
        assert {a['id'] for a in actors} - legacy_ids == only_construction
        restored_file['gameplay']['transport']['actors'] = [a for a in actors if a['id'] not in only_construction]
        result['sqlite_construction_extension']=dict(schema=addon['schema'],provider=addon['provider_id'],
            trips=len(addon['trips']),demolitions=len(addon['demolitions']),active_actor_ids=sorted(only_construction))
        if baseline != restored_file:
            diff = first_difference(baseline,restored_file)
            raise AssertionError('SQLite/JSON file reconstruction differs: '+diff)
        del baseline, restored_file
        for i in range(runs):
            for ext in (list(paths) if i%2==0 else reversed(paths)):
                host = Desktop(CityMap(terrain=Terrain(trees=[])))
                try:
                    times[ext]['open'].append(file_action(host,paths[ext],False))
                    actual = observe(host)
                    if ext=='sqlite3':
                        opened_extension = {'gameplay':{}}
                        capture_construction(host.city_simulation,opened_extension)
                        assert json.loads(json.dumps(opened_extension['construction']))==addon
                    if actual != expected:
                        raise AssertionError('Fresh runtime differs: '+first_difference(expected,actual))
                    if i==runs-1 and scenario=='coupled':
                        result.setdefault('resumed',{})[ext] = resume_freight(host,details,output/('after-unload.'+ext))
                    else:
                        start = host.city_simulation.time
                        host.city_simulation.update(.05)
                        assert abs(host.city_simulation.time-start-.05)<1e-7
                finally:
                    host.close()
        for ext,path in paths.items():
            result['measurements'][ext]=dict(bytes=path.stat().st_size,save=stats(times[ext]['save']),
                                              open=stats(times[ext]['open']))
        from contextlib import closing
        with closing(sqlite3.connect(paths['sqlite3'].resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
            assert db.execute('PRAGMA integrity_check').fetchall()==[('ok',)]
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
            result['physical_tables']=len(db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND substr(name,1,7)<>'sqlite_'").fetchall())
        result['method']='One process, alternating file-format order, same frozen source, fresh native runtime per open, Tk chooser/rendering omitted. Save includes capture, staged file fsync and atomic replacement. The parent directory is not fsynced. Filesystem caches were not flushed. Open includes decoding, native reconstruction and runtime replacement. Comparisons, integrity checks and resumed ticks occur outside timing.'
        (output/(scenario+'-results.json')).write_text(json.dumps(result,indent=2)+'\n')
        return result
    finally:
        source.close()


def first_difference(left,right,path='$'):
    if isinstance(left,dict) and isinstance(right,dict):
        if set(left)!=set(right):
            return f'{path} keys: only left {list(left.keys()-right.keys())[:5]}, only right {list(right.keys()-left.keys())[:5]}'
        for k,v in left.items():
            if v!=right[k]:
                return first_difference(v,right[k],f'{path}.{k}')
    if isinstance(left,(list,tuple)) and isinstance(right,(list,tuple)):
        if len(left)!=len(right):
            return f'{path}: length {len(left)} vs {len(right)}'
        for i,(a,b) in enumerate(zip(left,right)):
            if a!=b:
                return first_difference(a,b,f'{path}[{i}]')
    return f'{path}: {str(left)[:150]} vs {str(right)[:150]}'


def timing_summary(milliseconds):
    ranked = sorted(milliseconds)
    return dict(ticks=len(ranked), total_ms=sum(ranked), mean_ms=statistics.fmean(ranked),
                median_ms=statistics.median(ranked), p95_ms=ranked[math.ceil(.95*len(ranked))-1],
                max_ms=ranked[-1], ticks_over_50=sum(x>50 for x in ranked))


@contextmanager
def observe_sqlite_calls(clock):
    # Only the freshly loaded gameplay connection is enabled for measurement.
    # Connection shortcuts must create our cursor for fetches and iteration too.
    functions = ('execute','executemany','executescript','fetchone','fetchmany','fetchall','__next__')
    class ProbeCursor(sqlite3.Cursor):
        pass
    def method(name):
        operation = getattr(sqlite3.Cursor,name)
        timed = clock.wrap(operation,'sqlite_driver')
        def traced(cursor,*args,**kwargs):
            if cursor.connection.measured and clock.active:
                if name in ('execute','executemany','executescript'):
                    clock.sql_statements += 1
                return timed(cursor,*args,**kwargs)
            return operation(cursor,*args,**kwargs)
        return traced
    for name in functions:
        setattr(ProbeCursor,name,method(name))

    class ProbeConnection(sqlite3.Connection):
        measured = False
        def cursor(self, factory=ProbeCursor):
            return super().cursor(factory)
        def execute(self,*args):
            return self.cursor().execute(*args)
        def executemany(self,*args):
            return self.cursor().executemany(*args)
        def executescript(self,*args):
            return self.cursor().executescript(*args)

    original_connect = sqlite3.connect
    def connect(database,*args,**kwargs):
        if database==':memory:' and 'factory' not in kwargs:
            kwargs['factory']=ProbeConnection
        return original_connect(database,*args,**kwargs)
    with patch('sqlite3.connect',connect):
        yield


def tick_profile(output, scenario, steps, input_ext='sqlite3', input_path=None):
    """Measure normal and separately instrumented play from the same file."""
    from tools.profile_commute_phases import PhaseClock

    output.mkdir(parents=True,exist_ok=True)
    path = input_path if input_path is not None else output/(scenario+'.'+input_ext)
    with path.open('rb') as source:
        digest = hashlib.file_digest(source,'sha256').hexdigest()
    report = {'input':path.name,'input_sha256':digest,'ticks_per_pass':steps,'step_seconds':.05}
    for instrumented in (False,True):
        gc.collect()
        clock = PhaseClock()
        clock.sql_statements = 0
        with ExitStack() as stack:
            if instrumented:
                stack.enter_context(observe_sqlite_calls(clock))
            desktop = Desktop(CityMap(terrain=Terrain(trees=[])))
            stack.callback(desktop.close)
            file_action(desktop,path,False)
            runtime = desktop.city_simulation
            if scenario=='arcata':
                first = runtime.relationship_store.connection.execute(
                    "SELECT min(due_time) FROM scheduled_event WHERE kind='leave'"
                ).fetchone()[0]
                if first is not None and runtime.time<first:
                    runtime.update(first-runtime.time+.5)
            if instrumented:
                runtime.relationship_store.connection.measured = True
                phases = [
                    (runtime.transit.engine,'step','native_movement'),
                    (runtime.transit.traffic,'update','road_bridge'),
                    (runtime.transit.traffic,'admit_route','road_admission'),
                    (runtime.transit,'update','transit'),
                    (runtime,'_arrivals','arrivals'),
                    (runtime.fleet,'observe','fleet_observation'),
                    (runtime,'_settle_households','households'),
                    (runtime,'_settle_economy','economy'),
                    (runtime,'_logistics','logistics'),
                    (runtime,'_run_event','events'),
                    (runtime,'_service_departures','commute_admission'),
                    (runtime.fleet.routing,'begin_update','planner'),
                    (runtime.fleet.routing,'get_route','planner'),
                ]
                for owner,name,label in phases:
                    stack.enter_context(patch.object(owner,name,clock.wrap(getattr(owner,name),label)))
            elapsed = []
            labels = {}
            sql_calls = []
            active = []
            native_samples = []
            start = runtime.time
            output_name = scenario + ('-tick-phases.jsonl' if instrumented else '-tick-reference.jsonl')
            with (output/output_name).open('w') as trace:
                for index in range(steps):
                    if instrumented:
                        previous = clock.total_wall
                        clock.sql_statements = 0
                        clock.update(runtime.update,runtime.time,.05)
                        wall_ms = (clock.total_wall-previous)/1e6
                        spans = {name:[v[0]/1e6,v[1]/1e6] for name,v in clock.rows.items()}
                        for label, values in spans.items():
                            if label not in labels:
                                labels[label] = [[0.,0.] for _ in range(index)]
                            labels[label].append(values)
                        for label, queue in labels.items():
                            if label not in spans:
                                queue.append([0.,0.])
                        sql_calls.append(clock.sql_statements)
                    else:
                        before = time.perf_counter_ns()
                        runtime.update(.05)
                        wall_ms = (time.perf_counter_ns()-before)/1e6
                    elapsed.append(wall_ms)
                    active.append(len(runtime.transit.traffic.cars))
                    row=dict(tick=index+1,clock=runtime.time,update_wall_ms=wall_ms,native_road_actors=active[-1])
                    if index==0 or (index+1)%20==0 or index==steps-1:
                        engine = runtime.transit.engine
                        alive = set()
                        moving = 0
                        for body in engine.vehicle_views():
                            if body.alive:
                                alive.add(engine._ids[body.handle])
                                moving += body.speed>1.
                        if alive != {car.id for car in runtime.transit.traffic.cars}:
                            raise AssertionError('Native C++ vehicle IDs diverged from the world roster')
                        native_samples.append((len(alive),moving))
                        row.update(native_alive=len(alive),native_moving_over_one_ft_s=moving)
                    if instrumented:
                        row.update(sql_statement_calls=clock.sql_statements,exclusive_wall_and_cpu_ms=spans)
                    trace.write(json.dumps(row,separators=(',',':'))+'\n')
            data=dict(start_clock=start,end_clock=runtime.time,update_wall=timing_summary(elapsed),
                      native_road_actors_min=min(active),native_road_actors_max=max(active),raw=output_name,
                      households=len(runtime.households),
                      registered_household_cars=sum(v.kind=='car' for v in runtime.fleet.vehicles.values()),
                      native_identity_samples=len(native_samples),
                      sampled_native_alive_min=min(n for n,_ in native_samples),
                      sampled_native_alive_max=max(n for n,_ in native_samples),
                      sampled_native_moving_min=min(m for _,m in native_samples),
                      sampled_native_moving_max=max(m for _,m in native_samples))
            if instrumented:
                data['exclusive_wall']={k:timing_summary([r[0] for r in v]) for k,v in labels.items()}
                data['exclusive_owner_cpu']={k:timing_summary([r[1] for r in v]) for k,v in labels.items()}
                data['sql_statement_calls']=sum(sql_calls)
                assert data['sql_statement_calls']>0
            report['instrumented' if instrumented else 'unprobed']=data
        # Remove the old graph before the next large native runtime is built.
        del runtime, desktop, stack
        if instrumented:
            del phases, owner
        gc.collect()
    report['method']=('Two separately reopened copies; renderer, snapshot I/O, file verification, '
        'trace serialization and actor counts outside the update. Timed SQLite calls on the actual live '
        'in-memory connection include execute, fetch and cursor iteration; exclude surrounding Python '
        'store and domain work. Driver boundaries and row conversion are included. Other exclusive '
        'spans partition the owner thread. CPU excludes background workers. Instrumentation adds overhead.')
    (output/(scenario+'-tick-results.json')).write_text(json.dumps(report,indent=2)+'\n')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario',choices=('coupled','arcata','owned16k','stock16k'),required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--runs',type=int,default=3)
    parser.add_argument('--population',type=int,default=64)
    parser.add_argument('--profile-existing',type=int,metavar='TICKS',help='measure two fresh runs from an existing same-scenario SQLite file')
    parser.add_argument('--input',type=Path,help='exact playable checkpoint path for profiling only')
    args=parser.parse_args()
    if args.runs<1 or args.population<1:parser.error('positive runs and population required')
    if args.profile_existing is None and (args.input or args.scenario in ('owned16k','stock16k')):
        parser.error('large external checkpoints and --input require --profile-existing')
    if args.profile_existing is not None:
        if args.profile_existing<1:parser.error('positive tick count required')
        result=tick_profile(args.output,args.scenario,args.profile_existing,input_path=args.input)
        print(json.dumps(dict(ticks=args.profile_existing,reference=result['unprobed']['update_wall'],sql=result['instrumented']['exclusive_wall']['sqlite_driver'])))
    else:
        report=verify(args.output,args.scenario,args.runs,args.population)
        print(json.dumps(dict(scenario=args.scenario,measurements=report['measurements'],save_state=report['save_state']),indent=2))
