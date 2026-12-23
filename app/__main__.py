"""Start the console on a free port, wait until it answers, then open it.

  python -m app                 transcript mode, needs no models
  python -m app --audio         microphone, Whisper and Piper (run `make models` first)
"""
import argparse
import os
import socket
import tempfile
import threading
import time
import webbrowser

import uvicorn


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--audio", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--port", type=int, default=0, help="0 picks a free port")
    args = ap.parse_args()
    if args.audio:
        os.environ |= {"STT_BACKEND": "whisper", "TTS_BACKEND": "piper"}
        print("Loading the speech models…", flush=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ.setdefault("DB_PATH", os.path.join(folder, "support.db"))  # throwaway synthetic data
        sock = socket.socket()
        sock.bind(("127.0.0.1", args.port))
        link = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        server = uvicorn.Server(uvicorn.Config("app.server:app", log_level="warning"))

        def announce() -> None:
            while not server.started and not server.should_exit:
                time.sleep(0.05)
            if server.started:
                print(f"Outage Agent ({'audio' if args.audio else 'transcript'} mode): {link}\nPress Ctrl+C to stop.", flush=True)
                if not args.no_browser:
                    webbrowser.open(link)

        threading.Thread(target=announce, daemon=True).start()
        server.run(sockets=[sock])


if __name__ == "__main__":
    main()
