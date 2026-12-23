# Speech models and their licences

Checked on 24 December 2026. Nothing here is in git. `make models` downloads it (about 830 MB) from pinned Hugging Face revisions.

| Part | Used for | Licence as published | Notes |
|---|---|---|---|
| Whisper `small`, [Systran/faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small) `536b066` | Listening | MIT | OpenAI's weights converted for CTranslate2 |
| Silero VAD | Speech check | MIT | Ships inside the `faster-whisper` package |
| `faster-whisper`, `ctranslate2` | Runs Whisper | MIT | |
| `piper-tts` 1.9.2 | Runs the voices | **GPL-3.0** | Optional install, imported only in audio mode. This repository's own code is MIT. If you ship a product that bundles Piper, the GPL applies to that product |

Voices, all from [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) `97f2183`. The licence is the one on each voice's model card.

| Voice | Role | Training data licence | Allowed here |
|---|---|---|---|
| `en_US-kristin-medium` | English agent, test caller | Public domain (LibriVox) | Yes |
| `en_US-norman-medium` | English test caller | Public domain (LibriVox) | Yes |
| `es_MX-ald-medium` | Spanish agent, test caller | Unlicense | Yes |
| `es_ES-davefx-medium` | Spanish test caller | CC0 | Yes |
| `hi_IN-priyamvada-medium` | Hindi agent, test caller | **CC BY-NC-SA 4.0** | Non-commercial only |
| `hi_IN-pratham-medium` | Hindi test caller | **CC BY-NC-SA 4.0** | Non-commercial only |

## What this means for the clips in this repository

The short clips in `console/clips/` and `docs/demo/clips/` are made by these voices. Whether speech made by a model inherits the licence of its training data is not settled. This project takes the careful reading: **the Hindi clips are shared under CC BY-NC-SA 4.0**, credited to the voice authors ([PravalX](https://github.com/PravalX), data from AI4Bharat), and are not covered by the MIT licence. A business would need a different Hindi voice.

The Hindi cards name a text collection as their dataset, not a set of recordings. Where the recorded voices came from is therefore not clear, and it is not verified here.

## Voices that were looked at and rejected

- `hi_IN-rohan-medium` was trained on the IIT Madras Indic TTS data. That [agreement](https://web.archive.org/web/2023/https://www.iitm.ac.in/donlab/indictts/downloads/license.pdf) limits use to the licensee's organisation and forbids passing the data on in any form.
- `es_AR-daniela-high` is share-alike and larger. It adds nothing the CC0 voice does not.
