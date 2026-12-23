"""Make clean speech worse in known, seeded ways."""
import numpy as np

from app.audio import RATE, resample


def rms(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean(samples ** 2)) or 1e-9)


def phone_band(samples: np.ndarray) -> np.ndarray:
    """8 kHz and 8-bit mu-law, like a landline call, then back to 16 kHz."""
    narrow = np.clip(resample(samples, RATE, 8_000), -1, 1)
    squeezed = np.sign(narrow) * np.log1p(255 * np.abs(narrow)) / np.log(256)
    stepped = np.round(squeezed * 127) / 127
    return resample(np.sign(stepped) * (np.power(256, np.abs(stepped)) - 1) / 255, 8_000, RATE)


def pink_noise(n: int, rng: np.random.Generator) -> np.ndarray:
    """Noise with more energy at low frequencies, like wind, traffic or a fan."""
    spectrum = np.fft.rfft(rng.normal(size=n))
    spectrum[1:] /= np.sqrt(np.arange(1, len(spectrum)))
    spectrum[0] = 0
    return np.fft.irfft(spectrum, n).astype(np.float32)


def babble(n: int, rng: np.random.Generator, voices: list[np.ndarray], talkers: int = 4) -> np.ndarray:
    """Several other people talking at once, at equal loudness."""
    mix = np.zeros(n, dtype=np.float32)
    for index in rng.choice(len(voices), talkers, replace=False):
        other = np.resize(voices[index], n)
        mix += np.roll(other, int(rng.integers(n))) / rms(other)
    return mix


def add_noise(speech: np.ndarray, noise: np.ndarray, snr_db: float) -> np.ndarray:
    """Mix so that speech power over noise power equals snr_db, then avoid clipping."""
    mixed = speech + noise * (rms(speech) / rms(noise) / 10 ** (snr_db / 20))
    return (mixed / max(1.0, float(np.abs(mixed).max()) / 0.99)).astype(np.float32)
