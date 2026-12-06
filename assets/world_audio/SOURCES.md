# World audio sources

The five playback assets are mono 16-bit PCM WAV at 22,050 Hz. The playback files total about 0.87 MiB. The simulator uses local files only.

| Asset | Creator and source | License and treatment | SHA-256 of shipped bytes |
|---|---|---|---|
| wind.wav | Traffic Simulator prototype, original synthesis | CC0 1.0. Eight-second circular filtered noise with a slow gust and leaf-like high band. | 6ee89a3b94af600ba25e06bad7c7760ee9cc7f1935a09ef8403da28cd6351165 |
| traffic.wav | Traffic Simulator prototype, original synthesis | CC0 1.0. Eight-second diffuse road rumble and modulated tire hiss. | 60b7bd62d2f086a400b3dfebb8fe46084b9838ffe6de0eef71c7a0b93b457742 |
| engine.wav | Traffic Simulator prototype, original synthesis | CC0 1.0. Two-second periodic motor pulse, harmonics and broadband tire noise. Playback rate follows road speed. | b8dde926f44106c069347e3af0bf118d4786926b308b982135a23a41d72b9a2a |
| bicycle.wav | Traffic Simulator prototype, original synthesis | CC0 1.0. Two-second band-limited rolling tire and 31 Hz freewheel ratchet loop. | ef745678b8760a1930f931d97fb8f1b24c5d475e59d0a7bb22692245572b791c |
| stone.wav | TinyWorlds, stone01.ogg in *Different steps on wood, stone, leaves, gravel and mud* | CC0. Decoded with FFmpeg, mixed to mono and resampled to 22,050 Hz. | c45e117431f04037f341cd57fe9f455596c7b82b8bfd7b6895242c006fcef120 |

TinyWorlds credits recordings from pdsounds.org and describes editing them for Minetest. Verified the archive's eight members, extracted stone01.ogg, decoded it, and played the derivative through Panda/OpenAL. Archive SHA-256 is `987d072b7deaa65177e005ddd8185f2351be7c9a76cd7575dea560549c39b33b`. The extracted Ogg has SHA-256 `99b04d784eb6b531777a64fb0e319f104eb7cdd6b625c1fac68f511605930a2c`. [Creator and license](https://opengameart.org/content/different-steps-on-wood-stone-leaves-gravel-and-mud) · [Original archive](https://opengameart.org/sites/default/files/%5Bkdd%5DDifferentSteps_0.zip) · [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/)

The bicycle, wind, traffic and engine are synthesized placeholders. Regenerate those four with `python tools/generate_world_audio.py` from the worktree. The step conversion was `ffmpeg -i stone01.ogg -ac 1 -ar 22050 stone.wav`.

## Recording candidates

The following original Freesound listings show CC0 and require signing in for the original download. Only their published metadata was verified. The three synthesized loops contain no audio from these recordings.

- [Noted451 — Wind Through Trees ambience.wav](https://freesound.org/people/Noted451/sounds/531016/)
- [Anya_Media — Forest, close up of trees rustling in the wind.wav](https://freesound.org/people/Anya_Media/sounds/523389/)
- [colorsCrimsonTears — Car passing by](https://freesound.org/people/colorsCrimsonTears/sounds/538687/)
- [AndrewAlexander — car_idle_ext_loop.wav](https://freesound.org/people/AndrewAlexander/sounds/369054/)

Kenney lists the RPG Audio pack as CC0. TinyWorlds supplied the shipped footstep. [Kenney RPG Audio](https://www.kenney.nl/assets/rpg-audio)
