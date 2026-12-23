"""Download the speech models once (about 870 MB) into models/, which git ignores.

  python -m scripts.fetch_models

Every file comes from a pinned Hugging Face revision. Licences are listed in docs/models.md.
"""
from huggingface_hub import snapshot_download

from app.speech import MODELS_DIR, VOICES, WHISPER_REPO

WHISPER_REVISION = "536b0662742c02347bc0e980a01041f333bce120"
VOICES_REVISION = "97f2183611472245675bc257b5849a85ad0e853e"


def main() -> None:
    snapshot_download(WHISPER_REPO, revision=WHISPER_REVISION, local_dir=MODELS_DIR / "whisper-small")
    wanted = [f"{folder}/{part}" for voices in VOICES.values() for folder in voices.values()
              for part in ("*.onnx", "*.onnx.json", "MODEL_CARD")]
    snapshot_download("rhasspy/piper-voices", revision=VOICES_REVISION, allow_patterns=wanted,
                      local_dir=MODELS_DIR / "piper")
    size = sum(f.stat().st_size for f in MODELS_DIR.rglob("*") if f.is_file())
    print(f"Models ready in {MODELS_DIR} ({size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
