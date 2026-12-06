"""Camera-driven presentation audio. All distances use the map's feet."""
from __future__ import annotations

from dataclasses import dataclass
from math import ceil, exp, floor, hypot, sqrt
from pathlib import Path
from time import monotonic

from native_viewer import AudioQuery

ASSETS = Path(__file__).resolve().parents[1] / "assets" / "world_audio"
SAMPLE_PERIOD = .125
CELL = 64
ENGINE_VOICES = 4
STEP_VOICES = 3


def clamp(value):
    return max(0., min(1., value))


class Soundscape:
    """Sparse occupancy of road and tree cells, built when the map changes."""
    def __init__(self, city):
        self.trees = {(floor(x/CELL), floor(y/CELL)) for x, y in city.terrain.trees}
        self.roads = set()
        for road in city.roads:
            # A drivable road stays in the sound field until removed from the map.
            major = (road.forward_lane_count + road.reverse_lane_count >= 4
                     or (road.speed_limit_mph or 0) >= 40
                     or road.name.lower().endswith(("[motorway]", "[trunk]", "[primary]",
                                                    "[motorway_link]", "[trunk_link]", "[primary_link]")))
            if major:
                for (x,y), (bx,by) in zip(road.centerline, road.centerline[1:]):
                    dx, dy = bx-x, by-y
                    count = max(1, ceil(hypot(dx,dy)/(CELL/2)))
                    for i in range(count+1):
                        self.roads.add((floor((x+dx*i/count)/CELL), floor((y+dy*i/count)/CELL)))

    @staticmethod
    def proximity(cells, x, y, radius):
        # Distance to occupied cell rectangles keeps the field continuous on pan.
        best = radius**2
        for gx in range(floor((x-radius)/CELL), floor((x+radius)/CELL)+1):
            for gy in range(floor((y-radius)/CELL), floor((y+radius)/CELL)+1):
                if (gx, gy) in cells:
                    dx = max(gx*CELL-x, x-(gx+1)*CELL, 0)
                    dy = max(gy*CELL-y, y-(gy+1)*CELL, 0)
                    best = min(best, dx*dx+dy*dy)
        return 1-sqrt(best)/radius

    def levels(self, x, y, height, overview):
        road = self.proximity(self.roads, x, y, 400)
        trees = self.proximity(self.trees, x, y, 150)
        scale = (.42 if overview else 1.) / (1 + max(0., height-30)/950)
        wind = .25 * (.17 + .16*(1-road) + .19*trees)
        return wind*scale, .57*road*scale


class Strides:
    """Track only shortlisted walkers; first sighting and teleports are silent."""
    def __init__(self):
        self.positions = {}

    def step(self, key, x, y):
        previous = self.positions.get(key, (x, y, 0.))
        travel = hypot(x-previous[0], y-previous[1])
        phase = previous[2] + travel if travel < 12 else 0.
        self.positions[key] = (x, y, phase % 2.45)
        return phase >= 2.45

    def retain(self, keys):
        self.positions = {k:v for k,v in self.positions.items() if k in keys}


@dataclass
class Voice:
    sound: object
    key: int | None = None
    gain: float = 0.
    target: float = 0.


@dataclass
class EngineVoice(Voice):
    previous_speed: float = 0.
    observed: float = -1.
    load: float = 0.
    pitch: float = 1.
    target_pitch: float = 1.

    def observe(self, car, now):
        # Track only this voice's incumbent. Camera cuts and pool reuse start neutral.
        dt = now - self.observed
        continuous = self.key == car.id and self.observed >= 0 and 0 < dt < .6
        speed = clamp(car.speed/85)
        if continuous:
            acceleration = (car.speed-self.previous_speed)/dt
            demand = min(1., max(-1., acceleration/10)) if abs(acceleration)>1 else 0.
            self.load += (demand-self.load)*(1-exp(-dt/.22))
        else:
            self.load = 0.
        self.previous_speed, self.observed = car.speed, now
        # Loaded engine rises through a short gear and drops revs on the shift.
        # Closed throttle reduces both revs and level; steady cruising stays even.
        gear_rise = min(car.speed, 75) % 20 / 20
        cruise = .86 + .64*speed + (car.id%5)*.012
        self.target_pitch = cruise + max(self.load,0)*(.30+.55*gear_rise) + min(self.load,0)*.22
        if not continuous:
            self.pitch = self.target_pitch
        gain = min(1., (.48 + .52*speed)*(1+.40*self.load))
        self.target = gain*clamp((200-sqrt(car.distance2))/40)


class WorldAudio:
    def __init__(self, base, asset_dir=ASSETS):
        from panda3d.core import Filename

        self.manager = base.sfxManagerList[0] if base.sfxManagerList else None
        self.available = bool(self.manager and self.manager.isValid()
                              and self.manager.getType().getName() != "NullAudioManager")
        self.beds = {}
        self.engines = []
        self.steps = []
        self.requests = []
        self.strides = Strides()
        self.map_key = self.field = None
        self.volume = .7
        self.muted = False
        self.active = False
        self.next_sample = self.last_frame = 0.
        self.sampled = False
        self.step_cursor = 0
        if self.available:
            for name, count in (("wind", 1), ("traffic", 1), ("engine", ENGINE_VOICES), ("stone", STEP_VOICES)):
                path = asset_dir / (name + ".wav")
                if path.is_file():
                    filenames = [str(Filename.fromOsSpecific(str(path)))] * count
                    self.requests.append(base.loader.loadSfx(filenames, positional=name in ('engine','stone'),
                                                             callback=self._loaded, extraArgs=[name]))

    @property
    def volume(self):
        return self._volume

    @volume.setter
    def volume(self, value):
        self._volume = clamp(value)
        if self.available:
            self.manager.setVolume(self._volume)

    def _loaded(self, sounds, name):
        for sound in sounds:
            if not sound or sound.length() <= 0:
                continue
            sound.setLoop(name != "stone")
            sound.setVolume(0)
            if name in ("wind", "traffic"):
                self.beds[name] = Voice(sound)
            elif name == "engine":
                sound.set3dMinDistance(24)
                self.engines.append(EngineVoice(sound))
            else:
                sound.set3dMinDistance(16)
                self.steps.append(sound)

    def set_city(self, city):
        key = (id(city), city.mobility_revision, id(city.terrain.trees))
        if key != self.map_key and self.available:
            self.stop()
            self.field = Soundscape(city)
            self.map_key = key

    def stop(self):
        if self.active:
            for v in (*self.beds.values(), *self.engines):
                v.sound.stop()
                v.gain = v.target = 0.
                v.key = None
            for sound in self.steps:
                sound.stop()
        self.active = self.sampled = False
        self.next_sample = 0.
        self.strides.retain(set())

    def prepare(self, view, running):
        """Set targets and optionally ask the upcoming native draw for nearby actors."""
        if not (running and self.available and self.field and (self.beds or self.engines or self.steps)
                and not self.muted and self.volume > 0
                and view.frame.winfo_ismapped() and view.base.camera):
            if self.active:
                self.stop()
            return None
        now = monotonic()
        self.dt = min(.25, now-self.last_frame) if self.active else 1/60
        self.last_frame = now
        self.active = True
        self.sampled = now >= self.next_sample
        if not self.sampled:
            return None
        self.next_sample = now + SAMPLE_PERIOD
        overview = view.mode == "map"
        if overview:
            x, y = view.map_view.screen_to_world((view.frame.winfo_width()/2, view.frame.winfo_height()/2))
            height = 300/max(.01, view.map_view.zoom)
        else:
            orbit = view.orbit
            cx, cy, cz = orbit.position
            # The center ray may target an elevated road instead of the ground.
            tx, ty, tz = orbit.target
            f = cz/max(.001, cz-tz)
            x, y = cx + (tx-cx)*f, cy + (ty-cy)*f
            height = cz
        wind, traffic = self.field.levels(x, y, height, overview)
        for name, target in (("wind", wind), ("traffic", traffic)):
            if name in self.beds:
                self.beds[name].target = target
        if overview or orbit.distance > 520 or not (self.engines or self.steps):
            return None

        # Virtual microphone partway up the orbit boom, facing with the camera.
        # Elevation and slant distance both separate the street from a high view.
        lx, ly, lz = tx+.42*(cx-tx), ty+.42*(cy-ty), tz+5+.48*(cz-tz)
        quat = view.base.camera.getQuat(view.base.render)
        self.manager.audio3dSetListenerAttributes(lx,-ly,lz, 0,0,0, *quat.getForward(), *quat.getUp())
        return AudioQuery(x=lx, y=ly, z=lz)

    def _actors(self, query):
        cars = query.nearest[0][:query.counts[0]] if query else []
        assigned = {v.key for v in self.engines if v.key is not None}
        # An incumbent gets a modest distance advantage and a wider exit radius.
        cars = [c for c in cars if c.distance2 < (200 if c.id in assigned else 175)**2]
        cars.sort(key=lambda c: c.distance2*(.78 if c.id in assigned else 1.))
        chosen = {c.id:c for c in cars[:len(self.engines)]}
        for voice in self.engines:
            if voice.key not in chosen:
                voice.target = 0.
        for car in chosen.values():
            voice = next((v for v in self.engines if v.key == car.id), None)
            if voice is None:
                voice = next((v for v in self.engines if v.key is None), None)
            if voice is None:
                continue  # a departing engine is fading before the slot can be reused
            voice.sound.set3dAttributes(car.x, -car.y, car.z, 0, 0, 0)
            voice.observe(car, self.last_frame)
            if voice.key is None:
                voice.sound.setVolume(0)
                voice.sound.setTime((car.id%17)/17 * voice.sound.length())
                voice.sound.play()
                voice.key = car.id
        walkers = query.nearest[1][:query.counts[1]] if query else []
        self.strides.retain({p.id for p in walkers})
        for p in walkers:
            if self.strides.step(p.id, p.x, p.y) and self.steps:
                for offset in range(len(self.steps)):
                    index = (self.step_cursor + offset) % len(self.steps)
                    sound = self.steps[index]
                    if sound.status() != sound.PLAYING:
                        sound.set3dAttributes(p.x, -p.y, p.z, 0, 0, 0)
                        sound.setVolume(.63 * clamp((78-sqrt(p.distance2))/22))
                        sound.setPlayRate(.92 + .04*(p.id%5))
                        sound.play()
                        self.step_cursor = (index+1) % len(self.steps)
                        break

    def mix(self, query):
        if not self.active:
            return
        if self.sampled:
            self._actors(query)
        for v in self.beds.values():
            v.gain += (v.target-v.gain)*(1-exp(-self.dt/.6))
            v.sound.setVolume(v.gain)
            if v.target > 0 and v.sound.status() != v.sound.PLAYING:
                v.sound.play()
        for v in self.engines:
            if v.key is not None:
                v.pitch += (v.target_pitch-v.pitch)*(1-exp(-self.dt/.07))
                v.sound.setPlayRate(v.pitch)
                v.gain += (v.target-v.gain)*(1-exp(-self.dt/.09))
                v.sound.setVolume(v.gain)
                if v.target == 0 and v.gain < .004:
                    v.sound.stop()
                    v.key = None
                    v.gain = 0.

    def close(self):
        self.stop()
        for request in self.requests:
            request.cancel()
        self.requests.clear()
        self.beds.clear()
        self.steps.clear()
        self.engines.clear()
        self.field = self.manager = None
        self.available = False
