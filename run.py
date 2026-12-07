"""Start the Legal AI Assistant web server and open the browser when it is ready."""
import socket
import sys
import threading
import time
import traceback
import webbrowser

import config

URL = f"http://127.0.0.1:{config.PORT}"


def port_in_use(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex(("127.0.0.1", port)) == 0


def open_when_ready():
    for _ in range(120):  # wait up to 60 seconds
        if port_in_use(config.PORT):
            webbrowser.open(URL)
            return
        time.sleep(0.5)
    print(f"\n  The server did not start within 60 seconds. Look for an error message above.")


def main():
    print("\n  Starting Legal AI Assistant ...")
    if port_in_use(config.PORT):
        print(f"\n  Port {config.PORT} is already in use - the app may already be running.\n"
              f"  Opening {URL}\n  If that page does not work, close the other window, or set a different\n"
              f"  port in run.bat (set PORT=8080) and start again.")
        webbrowser.open(URL)
        return 1

    # Load the app first so that any problem is shown clearly here.
    try:
        import uvicorn
        from app.main import app
    except Exception:
        print("\n  ERROR: the application could not start. Details:\n")
        traceback.print_exc()
        print("\n  Fixes: run setup.bat again (it reinstalls the libraries), and check that\n"
              "  Python 3.11 or 3.12 is installed. Send the error text above if it continues.")
        return 1

    print(f"\n  Legal AI Assistant is running at  {URL}\n"
          f"  Model: {config.LLM_MODEL}   Embeddings: {config.EMBED_MODEL}\n"
          "  Keep this window open while you use the app. Press Ctrl+C to stop.\n")
    threading.Thread(target=open_when_ready, daemon=True).start()
    try:
        uvicorn.run(app, host=config.HOST, port=config.PORT, reload=False)
    except Exception:
        traceback.print_exc()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
