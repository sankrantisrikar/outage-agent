"""Audio helpers and scoring. No speech model needed."""
import io
import json
import wave

import pytest
from fastapi.testclient import TestClient

from app import gate
from app.config import ROOT
from app.nlu import mask_pin, parse
from app.speech import Heard, SimulatedTTS
from evals.audio_eval import judge
from evals.spoken import spoken
from evals.wer import align, errors, words

np = pytest.importorskip("numpy")
from app.audio import BadAudio, read_wav, resample, write_wav  # noqa: E402
from evals.degrade import add_noise, phone_band, pink_noise, rms  # noqa: E402


def tone(hz=440, seconds=1.0, rate=16_000):
    return (0.3 * np.sin(np.arange(int(rate * seconds)) * 2 * np.pi * hz / rate)).astype(np.float32)


def test_wav_round_trip_and_resampling():
    assert np.allclose(read_wav(write_wav(tone())), tone(), atol=1e-4)
    back = read_wav(write_wav(resample(tone(), 16_000, 8_000), 8_000))
    assert len(back) == 16_000 and np.allclose(back[500:-500], tone()[500:-500], atol=0.02)
    assert rms(resample(tone(6_000), 16_000, 8_000)) < 0.01  # a phone line cannot carry 6 kHz


@pytest.mark.parametrize("data", [b"", b"not audio", b"RIFF\x00\x00\x00\x00WAVE"])
def test_broken_uploads_are_refused(data):
    with pytest.raises(BadAudio):
        read_wav(data)


def test_wrong_format_and_long_recordings_are_refused():
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setparams((2, 2, 16_000, 0, "NONE", ""))
        w.writeframes(b"\x00" * 6400)
    with pytest.raises(BadAudio, match="mono"):
        read_wav(out.getvalue())
    with pytest.raises(BadAudio, match="seconds"):
        read_wav(write_wav(np.zeros(16_000 * 29, np.float32)))


@pytest.mark.parametrize("snr", [10, 0])
def test_noise_is_added_at_the_stated_level(snr):
    speech, noise = tone(), pink_noise(16_000, np.random.default_rng(1))
    quiet = speech * 0.1  # small enough that nothing is scaled down to avoid clipping
    added = add_noise(quiet, noise, snr) - quiet
    assert 20 * np.log10(rms(quiet) / rms(added)) == pytest.approx(snr, abs=0.1)
    assert rms(phone_band(speech) - speech) < 0.01


def test_alignment_marks_each_kind_of_mistake():
    assert align(words("the bill looks very high"), words("The pill looks high now")) == [
        ("same", "the", "the"), ("changed", "bill", "pill"), ("same", "looks", "looks"), ("missed", "very", None),
        ("same", "high", "high"), ("added", None, "now")]
    assert errors(words("account one zero zero zero two"), words("Account 1,0002.")) == 0
    assert errors([], ["a", "b"]) == 2 and errors(["a"], []) == 1


@pytest.mark.parametrize("text,slots", [
    ("one zero zero zero two", {"account_id": "10002"}), ("1,0002", {"account_id": "10002"}),
    ("uno 0008", {"account_id": "10008"}),
    ("1-0-0-0-7 and the pin is 1-7-2-5", {"account_id": "10007", "pin": "1725"}), ("एक शून्य शून्य शून्य पाँच", {"account_id": "10005"}),
    ("100002", {}), ("one technician", {}), ("कर दो", {})])
def test_spoken_numbers(text, slots):
    assert parse(text).slots == slots


def test_pin_is_masked_when_spoken_as_words():
    assert mask_pin("my pin is four three two one") == "my pin is * * * *"
    assert mask_pin("account 10002") == "account 10002"


def test_every_typed_line_has_a_speakable_form():
    rows = [json.loads(line) for line in (ROOT / "evals" / "utterances.jsonl").read_text(encoding="utf-8").splitlines()]
    for r in rows:
        said = spoken(r["text"], r["lang"])
        assert not any(c.isdigit() for c in said)
        assert r["lang"] != "hi" or not any(c.isascii() and c.isalpha() for c in said), said
        assert parse(said).intent == parse(r["text"]).intent or "typo" in r["tags"] or r["lang"] == "hi"


def test_judge_separates_safe_misses_from_wrong_actions():
    line = {"intent": "book_technician", "slots": {"account_id": "10004", "day": "wed"}, "angry": False}
    row = lambda text, confidence=0.9: {"heard": text, "confidence": confidence, "speech": True}
    assert judge(row("technician for 10004 on wednesday"), line, 0.5) == "right"
    assert judge(row("technician on wednesday"), line, 0.5) == "safe_miss"  # it will ask for the account
    assert judge(row("technician for 10005 on wednesday"), line, 0.5) == "wrong"
    assert judge(row("technician for 10005 on wednesday", 0.2), line, 0.5) == "safe_miss"
    assert judge(row("why is my bill high"), line, 0.5) == "wrong"


class FakeWhisper:
    async def transcribe(self, audio, call_lang=None):
        return Heard("my internet is down in Northgate", 0.9, True, "en", len(read_wav(audio)) / 16_000)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DB_PATH", str(tmp_path / "api.db"))
    from app.server import app
    with TestClient(app) as c:
        yield c


def test_audio_endpoint(client):
    call = client.post("/calls").json()["call_id"]
    assert client.post(f"/calls/{call}/audio", content=write_wav(tone())).status_code == 409  # transcript mode
    client.app.state.stt, client.app.state.tts = FakeWhisper(), SimulatedTTS()
    call = client.post("/calls").json()["call_id"]
    assert client.get("/health").json()["mode"] == "audio"
    assert client.post(f"/calls/{call}/turns", json={"text": "hi"}).status_code == 409
    assert client.post(f"/calls/{call}/audio", content=b"junk").status_code == 422
    assert client.post(f"/calls/{call}/audio", content=b"0" * 3_000_001).status_code == 413
    turn = client.post(f"/calls/{call}/audio", content=write_wav(tone())).json()
    assert turn["tools"] == ["check_outage"] and turn["heard"]["seconds"] == 1.0
    assert turn["reply_audio"].startswith("data:audio/wav;base64,")


def test_recorded_calls_end_the_same_way_when_run_again(client):
    recorded = json.loads((ROOT / "console" / "calls.json").read_text(encoding="utf-8"))
    assert recorded["threshold"] == gate.MIN_CONFIDENCE
    for call in recorded["calls"]:
        result = client.post(f"/demo/rerun/{call['id']}").json()
        assert (result["outcome"], len(result["turns"])) == (call["outcome"], len(call["turns"])), call["id"]
    assert client.post("/demo/rerun/nope").status_code == 404
