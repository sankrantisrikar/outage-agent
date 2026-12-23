"""Speech stages behind two small interfaces.

Transcript mode (default): Simulated*. The "audio" bytes are UTF-8 text. No sound is heard or made.
Audio mode: WhisperSTT and PiperTTS. Real models on the CPU. Get them with `make models`.
"""
import asyncio
import math
import os
import random
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .config import LANGS, LATENCY, ROOT, sim_delay_scale

MODELS_DIR = Path(os.environ.get("MODELS_DIR", ROOT / "models"))
WHISPER_REPO = "Systran/faster-whisper-small"
VOICES = {  # two voices per language: "a" answers the phone, and both play callers in the evaluation
    "en": {"a": "en/en_US/kristin/medium", "b": "en/en_US/norman/medium"},
    "es": {"a": "es/es_MX/ald/medium", "b": "es/es_ES/davefx/medium"},
    "hi": {"a": "hi/hi_IN/priyamvada/medium", "b": "hi/hi_IN/pratham/medium"},
}
SAME_LANGUAGE_WEIGHT = 10.0  # callers rarely switch language mid-call, and "sí" alone sounds like "see"
MAX_COMPRESSION = 2.4  # Whisper's own limit: above it the text is a loop, such as "0002 0002 0002"


@dataclass
class Heard:
    """What the recognizer returned for one caller turn."""
    text: str
    confidence: float = 1.0  # exp(mean token log-probability)
    speech: bool = True  # False: the speech check found no voice
    lang: str | None = None  # the recognizer's own guess
    seconds: float | None = None  # None in transcript mode


class SpeechToText(Protocol):
    async def transcribe(self, audio: bytes, call_lang: str | None = None) -> Heard: ...


class TextToSpeech(Protocol):
    async def synthesize(self, text: str, lang: str) -> bytes: ...


class _SimDelay:
    """Optional seeded delay, off by default. Only the old load test turns it on."""

    def __init__(self, stage: str, seed_offset: int):
        cfg = LATENCY["simulated_speech"]
        self.p = cfg[stage]
        self.rng = random.Random(cfg["seed"] + seed_offset)

    def draw_ms(self) -> float:
        return min(self.rng.lognormvariate(math.log(self.p["median_ms"]), self.p["sigma"]), self.p["max_ms"])

    async def wait(self) -> None:
        if sim_delay_scale():
            await asyncio.sleep(self.draw_ms() * sim_delay_scale() / 1000.0)


class SimulatedSTT:
    """Pass-through: the 'audio' bytes are UTF-8 text, so nothing can be misheard."""

    def __init__(self):
        self.delay = _SimDelay("stt", 0)

    async def transcribe(self, audio: bytes, call_lang: str | None = None) -> Heard:
        await self.delay.wait()
        return Heard(audio.decode("utf-8"))


class SimulatedTTS:
    """Pass-through: returns the reply text as UTF-8 bytes. No sound is made."""

    def __init__(self):
        self.delay = _SimDelay("tts", 1)

    async def synthesize(self, text: str, lang: str) -> bytes:
        await self.delay.wait()
        return text.encode("utf-8")


def looks_like_a_loop(text: str) -> bool:
    raw = text.encode("utf-8")
    return len(raw) > 40 and len(raw) / len(zlib.compress(raw)) > MAX_COMPRESSION


class WhisperSTT:
    """Whisper `small` through faster-whisper, on the CPU.

    This calls the model directly instead of WhisperModel.transcribe(), which runs the slow
    encoder twice when the language is unknown and always on a 30 second window. One pass on
    a 15 second window gave the same words in a fraction of the time (docs/benchmarks.md).
    """

    def __init__(self, threads: int = 4):
        from faster_whisper import WhisperModel
        from faster_whisper.tokenizer import Tokenizer
        folder = MODELS_DIR / "whisper-small"
        if not folder.exists():
            raise SystemExit(f"Speech models not found in {folder}. Run: make models")
        self.model = WhisperModel(str(folder), device="cpu", compute_type="float32", cpu_threads=threads)
        self.tokenizers = {lang: Tokenizer(self.model.hf_tokenizer, True, task="transcribe", language=lang)
                           for lang in LANGS}

    async def transcribe(self, audio: bytes, call_lang: str | None = None) -> Heard:
        from .audio import read_wav
        return await asyncio.to_thread(self.listen, read_wav(audio), call_lang)

    def listen(self, samples, call_lang: str | None = None) -> Heard:
        seconds = len(samples) / 16_000
        if not self.has_speech(samples):
            return Heard("", 0.0, False, None, seconds)
        return self.recognize(samples, call_lang)

    def has_speech(self, samples) -> bool:
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        return bool(get_speech_timestamps(samples, VadOptions(min_speech_duration_ms=100)))

    def recognize(self, samples, call_lang: str | None = None) -> Heard:
        import numpy as np
        seconds = len(samples) / 16_000
        window = 15 if seconds <= 14 else 30
        padded = np.pad(samples, (0, max(0, window * 16_000 - len(samples))))
        features = self.model.feature_extractor(padded)[:, : window * 100]
        encoded = self.model.encode(features)
        lang = self._pick_language(encoded, call_lang)
        tokenizer = self.tokenizers[lang]
        prompt = [*tokenizer.sot_sequence, tokenizer.no_timestamps]
        best = self.model.model.generate(encoded, [prompt], beam_size=1, return_scores=True, max_length=200)[0]
        text = tokenizer.decode(best.sequences_ids[0]).strip()
        confidence = 0.0 if looks_like_a_loop(text) else math.exp(best.scores[0])
        return Heard(text, confidence, True, lang, seconds)

    def _pick_language(self, encoded, call_lang: str | None) -> str:
        found = {token.strip("<|>"): p for token, p in self.model.model.detect_language(encoded)[0]}
        weight = {lang: found.get(lang, 0.0) for lang in LANGS}
        if call_lang:
            weight[call_lang] *= SAME_LANGUAGE_WEIGHT
        return max(weight, key=weight.get)


class PiperTTS:
    """Piper voices. The piper-tts package is GPL-3.0, so it stays an optional install (docs/models.md)."""

    def __init__(self, voice: str = "a"):
        import piper_tts  # noqa: F401  fail at start, not in the middle of a call
        self.voice, self.loaded = voice, {}

    async def synthesize(self, text: str, lang: str) -> bytes:
        from .audio import write_wav
        return write_wav(await asyncio.to_thread(self.speak, text, lang))

    def speak(self, text: str, lang: str):
        """Return float samples at 16 kHz."""
        import numpy as np

        from .audio import RATE, resample
        chunks = list(self._voice(lang).synthesize(text))
        return resample(np.concatenate([c.audio_float_array for c in chunks]), chunks[0].sample_rate, RATE)

    def _voice(self, lang: str):
        if lang not in self.loaded:
            from piper_tts import PiperVoice
            folder = MODELS_DIR / "piper" / VOICES[lang][self.voice]
            model = next(folder.glob("*.onnx"), None)
            if model is None:
                raise SystemExit(f"Voice not found in {folder}. Run: make models")
            self.loaded[lang] = PiperVoice.load(str(model))
        return self.loaded[lang]


def make_stt() -> SpeechToText:
    """STT_BACKEND=simulated (default, transcript mode) | whisper"""
    return {"simulated": SimulatedSTT, "whisper": WhisperSTT}[os.environ.get("STT_BACKEND", "simulated")]()


def make_tts() -> TextToSpeech:
    """TTS_BACKEND=simulated (default, transcript mode) | piper"""
    return {"simulated": SimulatedTTS, "piper": PiperTTS}[os.environ.get("TTS_BACKEND", "simulated")]()
