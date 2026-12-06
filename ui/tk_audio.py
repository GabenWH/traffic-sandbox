"""Drive the shared world mixer from a Tk canvas without opening a 3D window."""
from direct.showbase.EventManager import EventManager
from direct.showbase.Loader import Loader
from panda3d.core import AudioManager, EventQueue

from .world_audio import WorldAudio


class TkMapAudio:
    mode = "map"

    def __init__(self, canvas, viewport):
        self.frame = canvas
        self.map_view = viewport
        self.sfxManagerList = [AudioManager.createAudioManager()]
        self.loader = Loader(self)
        self.events = EventManager(EventQueue.getGlobalEventQueue())
        self.audio = WorldAudio(self)
        self.frame.bind("<Destroy>", self._destroy, add="+")

    def update_backend(self):
        self.events.doEvents()
        self.sfxManagerList[0].update()

    def prepare(self, city, running):
        self.audio.set_city(city)
        return self.audio.prepare(self, running)

    def _destroy(self, event):
        if event.widget is self.frame:
            self.audio.close()
            self.loader.ignoreAll()
            self.sfxManagerList[0].shutdown()
