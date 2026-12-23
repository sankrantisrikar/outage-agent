"""Real models, real sound. Skipped unless `make models` has been run."""
import re
import subprocess
import sys

import pytest

from app.config import ROOT
from app.speech import MODELS_DIR, PiperTTS, WhisperSTT

pytest.importorskip("faster_whisper")
pytest.importorskip("piper_tts")
if not (MODELS_DIR / "whisper-small" / "model.bin").exists():
    pytest.skip("speech models not downloaded", allow_module_level=True)

CLIPS = ROOT / "console" / "clips"


@pytest.fixture(scope="module")
def whisper():
    return WhisperSTT()


def test_whisper_hears_a_recorded_clip(whisper):
    import asyncio
    heard = asyncio.run(whisper.transcribe((CLIPS / "second-try-2-caller.wav").read_bytes()))
    assert "outage in riverside" in heard.text.lower() and heard.lang == "en" and heard.confidence > 0.65


def test_silence_never_becomes_words(whisper):
    import asyncio
    heard = asyncio.run(whisper.transcribe((CLIPS / "silent-1-caller.wav").read_bytes()))
    assert (heard.text, heard.speech) == ("", False)


@pytest.mark.parametrize("lang,text", [("en", "Hello there."), ("es", "Buenos días."), ("hi", "नमस्ते।")])
def test_piper_speaks_every_language(whisper, lang, text):
    sound = PiperTTS().speak(text, lang)
    assert len(sound) > 6_000 and whisper.has_speech(sound)


def test_microphone_button_in_audio_mode(tmp_path):
    """Chromium plays a recorded clip into a fake microphone. Everything after that is real."""
    sync_api = pytest.importorskip("playwright.sync_api")
    import numpy as np

    from app.audio import read_wav, write_wav
    clip = read_wav((CLIPS / "second-try-2-caller.wav").read_bytes())
    microphone = tmp_path / "microphone.wav"  # a second of quiet first, because the recorder starts after the microphone
    microphone.write_bytes(write_wav(np.concatenate([np.zeros(16_000, np.float32), clip, np.zeros(48_000, np.float32)])))
    server = subprocess.Popen([sys.executable, "-m", "app", "--audio", "--no-browser"], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        link = next(m[0] for line in server.stdout if (m := re.search(r"http://\S+", line)))
        with sync_api.sync_playwright() as p:
            browser = p.chromium.launch(args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
                                              f"--use-file-for-fake-audio-capture={microphone}%noloop"])
            page = browser.new_page()
            page.goto(link)
            sync_api.expect(page.locator("#notice")).to_contain_text("audio mode")
            page.get_by_role("button", name="Record").click()
            page.wait_for_timeout(4500)
            page.get_by_role("button", name="Stop and send").click()
            turn = page.locator("#try-line li").first
            sync_api.expect(turn).to_contain_text("There is a known outage in Riverside", timeout=30000)
            sync_api.expect(turn).to_contain_text("Confidence 0.")
            page.get_by_role("button", name="Run this call again").click()
            sync_api.expect(page.locator("#rerun-note")).to_contain_text("Whisper heard the clips again", timeout=60000)
            sync_api.expect(page.locator("#rerun-note")).to_contain_text("Same ending")
            browser.close()
    finally:
        server.terminate()
        server.wait(20)
