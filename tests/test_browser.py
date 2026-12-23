"""The console in a real browser: live transcript mode, the static replay, desktop and phone width."""
import json
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.config import ROOT

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect
WIDTHS = {"desktop": {"width": 1366, "height": 850}, "phone": {"width": 390, "height": 844}}
STEPS = len(json.loads((ROOT / "console" / "calls.json").read_text(encoding="utf-8"))["guide"])


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except sync_api.Error:
            try:
                b = p.chromium.launch(channel="chrome")
            except sync_api.Error:
                pytest.skip("no browser installed")
        yield b
        b.close()


@pytest.fixture(scope="module")
def live_link():
    server = subprocess.Popen([sys.executable, "-m", "app", "--no-browser"], cwd=ROOT, stdout=subprocess.PIPE, text=True)
    link = re.search(r"http://\S+", server.stdout.readline())[0]  # printed only once the server answers
    yield link
    server.terminate()
    server.wait(10)


@pytest.fixture(scope="module")
def replay_link(tmp_path_factory):
    """Served under a folder, as GitHub Pages does, so an absolute path would break."""
    root = tmp_path_factory.mktemp("pages")
    shutil.copytree(ROOT / "docs" / "demo", root / "outage-agent" / "demo")
    handler = partial(type("Quiet", (SimpleHTTPRequestHandler,), {"log_message": lambda *a: None}), directory=str(root))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/outage-agent/demo/"
    server.shutdown()


@pytest.fixture(params=WIDTHS)
def page(browser, request):
    context = browser.new_context(viewport=WIDTHS[request.param], reduced_motion="reduce")
    context.set_default_timeout(20000)
    page = context.new_page()
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.on("response", lambda r: page.problems.append(f"{r.status} {r.url}") if r.status >= 400 else None)
    yield page
    assert page.problems == []
    context.close()


def ready(page, link):
    page.goto(link)
    expect(page.locator("#main")).to_have_attribute("aria-busy", "false", timeout=20000)
    assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
    assert page.evaluate("scrollY") == 0


def walk(page):
    page.get_by_role("button", name="Start guided demo").click()
    for n in range(1, STEPS + 1):
        expect(page.locator("#guide-count")).to_contain_text(f"Step {n} of {STEPS}")
        assert page.evaluate("document.documentElement.scrollWidth - innerWidth") <= 0
        page.locator("#guide-next").click()
    expect(page.locator("#guide")).to_be_hidden()


def test_replay_is_labelled_and_walks_to_the_end(page, replay_link):
    ready(page, replay_link)
    expect(page.locator("#notice")).to_be_in_viewport()
    expect(page.locator("#notice")).to_contain_text("Recorded replay")
    for name in ("Run this call again", "Send", "New call"):
        expect(page.get_by_role("button", name=name)).to_be_disabled()
    walk(page)
    expect(page.locator("#notice")).to_be_in_viewport()


def test_replay_clip_plays(page, replay_link):
    ready(page, replay_link)
    page.get_by_role("button", name="Play caller, turn 1").click()
    page.wait_for_function("performance.getEntriesByType('resource').some(e => e.name.endsWith('-1-caller.wav'))")
    expect(page.get_by_text("No audio")).to_have_count(0)


def test_live_guided_demo_and_rerun(page, live_link):
    ready(page, live_link)
    expect(page.locator("#notice")).to_contain_text("transcript mode")
    walk(page)
    for tab in page.locator("#tabs button").all():
        tab.click()
        page.get_by_role("button", name="Run this call again").click()
        expect(page.locator("#rerun-note")).to_contain_text("Same ending")


def test_live_typed_call_reaches_a_person(page, live_link):
    ready(page, live_link)
    for text, answer in (("no tengo internet en Riverside", "avería conocida"), ("quiero hablar con una persona", "conectando")):
        page.get_by_label("What the caller says").fill(text)
        page.get_by_role("button", name="Send").click()
        expect(page.locator("#try-line li").last).to_contain_text(answer)
    expect(page.locator("#try-status")).to_contain_text("The call has ended")
    expect(page.get_by_role("button", name="Send")).to_be_disabled()
    page.get_by_role("button", name="New call").click()
    expect(page.locator("#try-line li")).to_have_count(0)


def test_works_when_the_network_is_slow(page, live_link):
    page.route("**/*", lambda route: (time.sleep(0.4), route.continue_()))
    ready(page, live_link)
    walk(page)


def test_missing_data_says_what_to_do(browser, live_link):
    page = browser.new_page()
    page.route("**/calls.json", lambda route: route.fulfill(status=500, body=""))
    page.goto(live_link)
    expect(page.locator("#notice")).to_contain_text("could not be loaded")
    page.close()


def test_address_is_printed_only_when_the_server_listens(live_link):
    host, port = re.match(r"http://(.+):(\d+)/", live_link).groups()
    socket.create_connection((host, int(port)), timeout=2).close()
