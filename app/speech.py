"""Speech stages behind interfaces.

Simulated*: used for everything measured in this repo. Text stands in for audio. The
"processing time" is a SIMULATED delay drawn from a seeded lognormal set in config/latency.json.
FasterWhisperSTT / PiperTTS: real adapters, UNTESTED. They were never run in the build
environment (no audio, no model downloads). Treat them as a starting sketch.
"""
import asyncio
import math
import os
import random
from typing import Protocol

from .config import LATENCY, sim_delay_scale


class SpeechToText(Protocol):
    async def transcribe(self, audio: bytes) -> str: ...


class TextToSpeech(Protocol):
    async def synthesize(self, text: str, lang: str) -> bytes: ...


class _SimDelay:
    def __init__(self, stage: str, seed_offset: int):
        cfg = LATENCY["simulated_speech"]
        self.p = cfg[stage]
        self.rng = random.Random(cfg["seed"] + seed_offset)

    def draw_ms(self) -> float:
        return min(self.rng.lognormvariate(math.log(self.p["median_ms"]), self.p["sigma"]), self.p["max_ms"])

    async def wait(self) -> None:
        await asyncio.sleep(self.draw_ms() * sim_delay_scale() / 1000.0)


class SimulatedSTT:
    """Pass-through: the 'audio' bytes are UTF-8 text. Adds a simulated delay. No recognition errors."""

    def __init__(self):
        self.delay = _SimDelay("stt", 0)

    async def transcribe(self, audio: bytes) -> str:
        await self.delay.wait()
        return audio.decode("utf-8")


class SimulatedTTS:
    """Pass-through: returns the reply text as UTF-8 bytes. Adds a simulated delay. No audio is made."""

    def __init__(self):
        self.delay = _SimDelay("tts", 1)

    async def synthesize(self, text: str, lang: str) -> bytes:
        await self.delay.wait()
        return text.encode("utf-8")


class FasterWhisperSTT:
    """UNTESTED sketch. Needs `pip install faster-whisper numpy` and 16 kHz mono 16-bit PCM input."""

    def __init__(self):
        from faster_whisper import WhisperModel  # imported lazily: not installed here
        self.model = WhisperModel(os.environ.get("WHISPER_MODEL", "small"), device="cpu", compute_type="int8")

    async def transcribe(self, audio: bytes) -> str:
        import numpy as np
        pcm = np.frombuffer(audio, dtype=np.int16).astype(np.float32) / 32768.0
        segments, _info = await asyncio.to_thread(self.model.transcribe, pcm)
        return " ".join(s.text.strip() for s in segments)


class PiperTTS:
    """UNTESTED sketch. Needs the `piper` binary and one voice model path per language in
    PIPER_VOICE_EN / PIPER_VOICE_ES / PIPER_VOICE_HI. Returns raw PCM bytes."""

    async def synthesize(self, text: str, lang: str) -> bytes:
        voice = os.environ[f"PIPER_VOICE_{lang.upper()}"]
        proc = await asyncio.create_subprocess_exec(
            "piper", "--model", voice, "--output-raw",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        out, _ = await proc.communicate(text.encode("utf-8"))
        return out


def make_stt() -> SpeechToText:
    """STT_BACKEND=simulated (default) | faster_whisper"""
    return {"simulated": SimulatedSTT, "faster_whisper": FasterWhisperSTT}[os.environ.get("STT_BACKEND", "simulated")]()


def make_tts() -> TextToSpeech:
    """TTS_BACKEND=simulated (default) | piper"""
    return {"simulated": SimulatedTTS, "piper": PiperTTS}[os.environ.get("TTS_BACKEND", "simulated")]()
