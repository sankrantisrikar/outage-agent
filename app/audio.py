"""Small audio helpers: WAV in and out, and resampling. Needs numpy, so only audio mode imports it."""
import io
import wave

import numpy as np

RATE = 16_000  # what Whisper and the speech check expect
MAX_SECONDS = 28


class BadAudio(ValueError):
    """The upload is not a WAV file this service accepts."""


def resample(samples: np.ndarray, source: int, target: int) -> np.ndarray:
    """Change the sample rate by cutting or padding the spectrum. Removes what the new rate cannot hold."""
    if source == target or not len(samples):
        return samples.astype(np.float32)
    n = max(1, round(len(samples) * target / source))
    spectrum = np.fft.rfft(samples)[: n // 2 + 1]
    padded = np.zeros(n // 2 + 1, dtype=complex)
    padded[: len(spectrum)] = spectrum
    return (np.fft.irfft(padded, n) * (n / len(samples))).astype(np.float32)


def write_wav(samples: np.ndarray, rate: int = RATE) -> bytes:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm.tobytes())
    return out.getvalue()


def read_wav(data: bytes) -> np.ndarray:
    """Return mono float samples at 16 kHz, or raise BadAudio with a reason a caller can act on."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            raw = w.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise BadAudio(f"not a readable WAV file ({exc})") from None
    if channels != 1 or width != 2 or not 8_000 <= rate <= 48_000:
        raise BadAudio("send mono 16-bit WAV between 8 and 48 kHz")
    if len(raw) / 2 / rate > MAX_SECONDS:
        raise BadAudio(f"one turn can be at most {MAX_SECONDS} seconds")
    samples = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
    return resample(samples, rate, RATE)
