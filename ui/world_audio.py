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
        self.expressways = set()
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
                        cell = (floor((x+dx*i/count)/CELL), floor((y+dy*i/count)/CELL))
                        self.roads.add(cell)
                        if road.forward_lane_count + road.reverse_lane_count >= 6:
                            self.expressways.add(cell)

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
        expressway = self.proximity(self.expressways, x, y, 180) if self.expressways else 0.
        return wind*scale, (.57*road + .36*expressway)*scale


class Strides:
    """Track only shortlisted walkers; first sighting and teleports are silent."""
    def __init__(self):
        self.positions = {}

    def step(self, key, x, y):
        """Return the fraction of this travel interval at foot contact."""
        # Walker-specific gait and starting phase keep groups out of lockstep.
        length = 2.34 + .24 * ((key * .41421356) % 1)
        previous = self.positions.get(key)
        if previous is None:
            distance = 0.
            phase = length * ((key * .61803399) % 1)
            contact = 0
        else:
            distance = hypot(x-previous[0], y-previous[1])
            phase, contact = previous[2:]
        hit = None
        if distance >= 12:
            phase = 0.
        elif distance > 0:
            if phase + distance >= length:
                hit = (length - phase) / distance
                contact += 1
            phase = (phase + distance) % length
        self.positions[key] = (x, y, phase, contact)
        return hit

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

        self.loader = getattr(base, "loader", None)
        self.asset_dir = asset_dir
        self.manager = base.sfxManagerList[0] if base.sfxManagerList else None
        self.available = bool(self.manager and self.manager.isValid()
                              and self.manager.getType().getName() != "NullAudioManager")
        self.beds = {}
        self.engines = []
        self.steps = []
        self.cycles = []
        self.listener = None
        self.cycle_request = None
        self.step_mask = 1.
        self.requests = []
        self.strides = Strides()
        self.map_key = self.field = None
        self.volume = .7
        self.muted = False
        self.active = False
        self.next_sample = self.last_frame = 0.
        self.sampled = False
        self.step_cursor = 0
        self.contacts = []
        self.last_walk_sample = None
        if self.available:
            for name, count in (("wind", 1), ("traffic", 1), ("engine", ENGINE_VOICES), ("stone", STEP_VOICES)):
                path = asset_dir / (name + ".wav")
                if path.is_file():
                    filenames = [str(Filename.fromOsSpecific(str(path)))] * count
                    self.requests.append(base.loader.loadSfx(filenames, positional=name in ('engine','stone'),
                                                             callback=self._loaded, extraArgs=[name]))

    def load_cycle_sound(self):
        from panda3d.core import Filename
        path = self.asset_dir / "bicycle.wav"
        if self.available and self.cycle_request is None and path.is_file():
            filename = str(Filename.fromOsSpecific(str(path)))
            self.cycle_request = self.loader.loadSfx([filename]*2, positional=True,
                                                      callback=self._loaded, extraArgs=["bicycle"])
            self.requests.append(self.cycle_request)

    def mix_cycles(self, riders):
        # Only demo cyclists use these two pooled positional tire/freewheel loops.
        nearest = []
        if self.active and self.listener and self.cycles:
            lx, ly, lz = self.listener
            for key, x, y, speed in riders:
                distance = sqrt((x-lx)**2 + (y-ly)**2 + (2-lz)**2)
                if distance < 92:
                    nearest.append((distance, key, x, y, speed))
        selected = {row[1]: row for row in sorted(nearest)[:len(self.cycles)]}
        for voice in self.cycles:
            if voice.key not in selected and voice.key is not None:
                voice.sound.stop()
                voice.key = None
        for distance, key, x, y, speed in selected.values():
            voice = next((v for v in self.cycles if v.key == key), None)
            if voice is None:
                voice = next(v for v in self.cycles if v.key is None)
            voice.sound.set3dAttributes(x, -y, 2, 0, 0, 0)
            voice.sound.setVolume(.28 * clamp((92-distance)/70))
            voice.sound.setPlayRate(.82 + speed/58)
            if voice.key is None:
                voice.sound.setTime((key%7)/7 * voice.sound.length())
                voice.sound.play()
                voice.key = key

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
            elif name == "bicycle":
                sound.set3dMinDistance(10)
                self.cycles.append(Voice(sound))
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
            for v in (*self.beds.values(), *self.engines, *self.cycles):
                v.sound.stop()
                v.gain = v.target = 0.
                v.key = None
            for sound in self.steps:
                sound.stop()
        self.active = self.sampled = False
        self.next_sample = 0.
        self.listener = None
        self.strides.retain(set())
        self.contacts.clear()
        self.last_walk_sample = None

    def prepare(self, view, running):
        """Set targets and optionally ask the upcoming native draw for nearby actors."""
        if not (running and self.available and self.field and (self.beds or self.engines or self.steps or self.cycles)
                and not self.muted and self.volume > 0
                and view.frame.winfo_ismapped() and (view.mode == "map" or view.base.camera)):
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
            height = 36/max(.01, view.map_view.zoom)**1.7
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
        self.step_mask = 1 - .72*clamp((traffic-.53)/.4)
        self.listener = None
        if not (self.engines or self.steps or self.cycles):
            return None

        # Virtual microphone partway up the orbit boom, facing with the camera.
        # Elevation and slant distance both separate the street from a high view.
        if overview:
            lx, ly, lz = x, y, height
            forward, up = (0, 0, -1), (0, 1, 0)
        else:
            if orbit.distance > 520:
                return None
            lx, ly, lz = tx+.42*(cx-tx), ty+.42*(cy-ty), tz+5+.48*(cz-tz)
            quat = view.base.camera.getQuat(view.base.render)
            forward, up = quat.getForward(), quat.getUp()
        self.listener = (lx, ly, lz)
        self.manager.audio3dSetListenerAttributes(lx,-ly,lz, 0,0,0, *forward, *up)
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
        walkers = sorted((p for p in walkers if p.distance2 < 78**2),
                         key=lambda p: p.distance2)
        self.strides.retain({p.id for p in walkers})
        now = self.last_frame
        interval = now-self.last_walk_sample if self.last_walk_sample is not None else 0.
        self.last_walk_sample = now
        audible = {p.id for p in walkers[:4]}
        self.contacts = [event for event in self.contacts if event[1] in audible and interval < .3]
        # Keep the closest few feet distinct. The rest of the sidewalk should
        # not project equally sharp heel strikes into the listener's foreground.
        for rank, p in enumerate(walkers):
            fraction = self.strides.step(p.id, p.x, p.y)
            if fraction is None or rank >= 4 or not 0 < interval < .3:
                continue
            contact = self.strides.positions[p.id][3]
            variation = (p.id * .381966 + contact * .754878) % 1
            distance = sqrt(p.distance2)
            gain = .63 * clamp((78-distance)/45) * (.93 + .07*variation)
            gain *= self.step_mask * (1., .71, .48, .34)[rank]
            pitch = .93 + .14*((p.id * .414214) % 1) + .04*(variation-.5)
            self.contacts.append((now + fraction*interval, p.id, p.x, p.y, p.z, gain, pitch))
        self.contacts.sort()

    def _play_contacts(self):
        # Dispatch at render cadence between the slower native position queries.
        while self.contacts and self.contacts[0][0] <= self.last_frame:
            due, _, x, y, z, gain, pitch = self.contacts.pop(0)
            if self.last_frame - due > .08:
                continue
            for offset in range(len(self.steps)):
                index = (self.step_cursor + offset) % len(self.steps)
                sound = self.steps[index]
                if sound.status() != sound.PLAYING:
                    sound.set3dAttributes(x, -y, z, 0, 0, 0)
                    sound.setVolume(gain)
                    sound.setPlayRate(pitch)
                    sound.play()
                    self.step_cursor = (index+1) % len(self.steps)
                    break

    def mix(self, query):
        if not self.active:
            return
        if self.sampled:
            self._actors(query)
        self._play_contacts()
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
        self.cycles.clear()
        self.steps.clear()
        self.engines.clear()
        self.field = self.manager = self.loader = None
        self.available = False
