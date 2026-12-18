import asyncio
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["SIM_DELAY_SCALE"] = "0"  # no simulated speech sleep in tests

from app.brain import OfflineBrain  # noqa: E402
from app.db import init_db  # noqa: E402
from app.pipeline import CallSession  # noqa: E402
from app.speech import SimulatedSTT, SimulatedTTS  # noqa: E402
from app.tools import ToolBox  # noqa: E402


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "support.db")
    init_db(path)
    return path


@pytest.fixture
def tools(db_path):
    return ToolBox(db_path)


@pytest.fixture
def play(db_path):
    """play(["utterance", ...]) -> CallSession after running the turns."""
    def _play(turns, enabled=True):
        call = CallSession("test", SimulatedSTT(), SimulatedTTS(), OfflineBrain(), db_path, lambda: enabled)
        for text in turns:
            if call.state.ended:
                break
            asyncio.run(call.turn(text.encode("utf-8")))
        return call
    return _play
