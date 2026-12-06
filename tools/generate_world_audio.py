"""Regenerate the original mono placeholder loops. Requires NumPy."""
from pathlib import Path
import wave

import numpy as np

RATE = 22050
OUT = Path(__file__).resolve().parents[1] / 'assets' / 'world_audio'
rng = np.random.default_rng(531)


def noise(seconds, low, high):
    """Band-limited circular noise, seamless at the loop boundary."""
    n = RATE * seconds
    freq = np.fft.rfftfreq(n, 1 / RATE)
    spectrum = np.fft.rfft(rng.normal(size=n))
    spectrum *= (1 - np.exp(-(freq / low)**2)) / (1 + (freq / high)**4)
    signal = np.fft.irfft(spectrum, n=n)
    return signal / np.std(signal)


def write(name, signal):
    samples = (signal * (23500 / np.max(np.abs(signal)))).astype('<i2')
    with wave.open(str(OUT / (name + '.wav')), 'wb') as output:
        output.setparams((1, 2, RATE, 0, 'NONE', ''))
        output.writeframes(samples.tobytes())


if __name__ == '__main__':
    OUT.mkdir(parents=True, exist_ok=True)
    t = 2 * np.pi * np.arange(8 * RATE) / (8 * RATE)
    gust = .60 + .22 * np.cos(t) + .13 * np.sin(3*t)
    write('wind', gust * noise(8, 70, 1200) + gust**2 * .45 * noise(8, 1900, 5200))
    passing = .58 + .21 * np.sin(t) + .14 * np.cos(2*t)
    write('traffic', noise(8, 45, 290) + passing * noise(8, 400, 1550))
    t = 2 * np.pi * np.arange(2 * RATE) / RATE
    phase = 37*t + .13*np.sin(2*t)
    engine = np.sin(phase) + .72*np.sin(2*phase) + .44*np.sin(4*phase)
    write('engine', engine + .24*noise(2, 65, 520) + .12*noise(2, 450, 1550))
    # Quiet tire texture with the periodic ratchet of a coasting freewheel.
    ratchet = (.5 + .5*np.cos(31*t))**9
    write('bicycle', .42*noise(2, 450, 2900) + ratchet*.34*noise(2, 1600, 5400))
