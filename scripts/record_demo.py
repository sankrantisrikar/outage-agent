"""Film the guided demo on a real local server and build the static replay from the same files.

  python -m scripts.record_demo

Writes docs/media/ (demo.mp4, demo.gif, console.png, phone.png) and docs/demo/. The video has no sound;
the clips play in the page. Takes about 90 seconds.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import Error, sync_playwright

from app.config import ROOT

MEDIA, REPLAY, CONSOLE = ROOT / "docs" / "media", ROOT / "docs" / "demo", ROOT / "console"
SIZE = {"width": 1366, "height": 850}
READ_SECONDS = [10, 9, 8, 9, 9, 11, 10, 11]


def build_replay() -> None:
    shutil.rmtree(REPLAY, ignore_errors=True)
    shutil.copytree(CONSOLE, REPLAY)
    page = REPLAY / "index.html"
    live, replay = 'name="console-mode" content="live"', 'name="console-mode" content="replay"'
    html = page.read_text(encoding="utf-8")
    assert live in html
    page.write_text(html.replace(live, replay), encoding="utf-8")
    (ROOT / "docs" / ".nojekyll").touch()


def encode(video: Path) -> None:
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    base = [ffmpeg, "-y", "-loglevel", "error", "-i", str(video)]
    subprocess.run([*base, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "24", "-movflags", "+faststart",
                    str(MEDIA / "demo.mp4")], check=True)
    subprocess.run([*base, "-vf", "fps=2,scale=900:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128:stats_mode=diff[p];"
                    "[b][p]paletteuse=dither=none:diff_mode=rectangle", str(MEDIA / "demo.gif")], check=True)


def launch(p):
    try:
        return p.chromium.launch()
    except Error:
        return p.chromium.launch(channel="chrome")


def main() -> None:
    MEDIA.mkdir(parents=True, exist_ok=True)
    build_replay()
    server = subprocess.Popen([sys.executable, "-m", "app", "--no-browser"], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    try:
        link = re.search(r"http://\S+", server.stdout.readline())[0]
        with tempfile.TemporaryDirectory() as folder, sync_playwright() as p:
            browser = launch(p)
            context = browser.new_context(viewport=SIZE, record_video_dir=folder, record_video_size=SIZE)
            page = context.new_page()
            page.goto(link)
            page.locator("#guide-start:enabled").wait_for()
            page.wait_for_timeout(2500)
            page.locator("#guide-start").click()
            for step, seconds in enumerate(READ_SECONDS, start=1):
                page.get_by_text(f"Step {step} of {len(READ_SECONDS)}").wait_for()
                page.wait_for_timeout(900)
                if step == 2:
                    page.screenshot(path=MEDIA / "console.png")
                if step == 1:
                    page.locator("#guide-play").click()
                page.wait_for_timeout(seconds * 1000)
                page.locator("#guide-next").click()
            context.close()
            phone = browser.new_page(viewport={"width": 390, "height": 844})
            phone.goto(link)
            phone.locator("#guide-start:enabled").wait_for()
            phone.screenshot(path=MEDIA / "phone.png")
            browser.close()
            encode(next(Path(folder).glob("*.webm")))
    finally:
        server.terminate()
        server.wait(10)
    print(f"Wrote {MEDIA} and {REPLAY}")


if __name__ == "__main__":
    main()
