# make demo          open the console in transcript mode. No models, key or account
# make models        download the speech models once (about 830 MB, licences in docs/models.md)
# make demo-audio    open the console with microphone, Whisper and Piper (needs make models)
# make test          every test (browser tests skip if no browser is installed)
# make lint          check only
# make eval          rerun the text evaluation and rescore the saved transcripts (no models)
# make bench         speak, damage, transcribe and time everything again (about 35 minutes, needs make models)
# make record        re-record the calls, screenshots, video and static replay (needs make models)
PY := .venv/bin/python

.PHONY: demo models demo-audio test lint eval bench record
demo: .venv/ready
	$(PY) -m app

models: .venv/audio
	$(PY) -m scripts.fetch_models

demo-audio: .venv/audio
	$(PY) -m app --audio

test: .venv/dev
	$(PY) -m pytest -q

lint: .venv/dev
	$(PY) -m ruff check .

eval: .venv/dev
	$(PY) evals/run_eval.py
	$(PY) -m evals.audio_eval
	$(PY) -m scripts.report

bench: .venv/audio .venv/dev
	$(PY) -m evals.transcribe --voice a
	$(PY) -m evals.transcribe --voice b
	$(PY) -m evals.transcribe --extra
	$(PY) -m evals.audio_calls
	$(PY) -m evals.bench_audio
	$(PY) -m evals.audio_eval
	$(PY) -m scripts.report

record: .venv/audio .venv/dev
	$(PY) -m scripts.record_calls
	$(PY) -m scripts.report
	$(PY) -m scripts.record_demo

.venv/ready: requirements.txt
	python3 -m venv .venv
	$(PY) -m pip install -q -r requirements.txt
	touch $@

.venv/dev: .venv/ready requirements-dev.txt
	$(PY) -m pip install -q -r requirements-dev.txt
	touch $@

.venv/audio: .venv/ready requirements-audio.txt
	$(PY) -m pip install -q -r requirements-audio.txt
	touch $@
