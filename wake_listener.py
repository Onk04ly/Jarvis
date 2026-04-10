"""
JARVIS Wake Listener — double-clap detection via microphone.
Run this in a separate terminal: python wake_listener.py
"""
import time
import os
import httpx
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent / ".env")

try:
    import sounddevice as sd
    import numpy as np
except ImportError:
    print("Missing dependencies. Run: pip install sounddevice numpy")
    raise SystemExit(1)

THRESHOLD     = float(os.getenv("JARVIS_CLAP_THRESHOLD", "0.25"))  # amplitude 0-1
WAKE_URL      = os.getenv("JARVIS_WAKE_URL", "https://localhost:8340/api/wake")
WAKE_KEY      = os.getenv("JARVIS_WAKE_KEY", "")
SAMPLE_RATE   = 16000
BLOCK_SIZE    = 512   # ~32ms per block
MIN_GAP       = 0.15  # seconds between claps
MAX_GAP       = 1.2   # max seconds between first and second clap
COOLDOWN      = 2.0   # seconds after wake before listening again

last_clap_time: float = 0.0
first_clap_time: float = 0.0
clap_count: int = 0
last_wake_time: float = 0.0
in_clap: bool = False  # debounce — don't count held noise as multiple claps


def _send_wake():
    headers = {}
    if WAKE_KEY:
        headers["X-Jarvis-Wake-Key"] = WAKE_KEY
    try:
        httpx.post(WAKE_URL, headers=headers, verify=False, timeout=3)
        print("  ✓ Wake signal sent to JARVIS")
    except Exception as e:
        print(f"  ✗ Could not reach JARVIS: {e}")


def audio_callback(indata, frames, time_info, status):
    global last_clap_time, first_clap_time, clap_count, last_wake_time, in_clap

    now = time.time()

    # Ignore during cooldown after a wake
    if now - last_wake_time < COOLDOWN:
        return

    amplitude = float(np.max(np.abs(indata)))

    if amplitude >= THRESHOLD:
        if not in_clap:
            in_clap = True
            gap = now - last_clap_time

            if gap < MIN_GAP:
                # Too fast — part of same clap burst, ignore
                return

            last_clap_time = now

            if clap_count == 0:
                # First clap
                clap_count = 1
                first_clap_time = now
                print("  · clap 1")
            elif clap_count == 1:
                # Second clap — check it's within the window
                if now - first_clap_time <= MAX_GAP:
                    print("  · clap 2 — WAKE!")
                    clap_count = 0
                    last_wake_time = now
                    _send_wake()
                else:
                    # Too slow — restart count
                    print("  · clap too slow, resetting")
                    clap_count = 1
                    first_clap_time = now
    else:
        in_clap = False

    # Reset if first clap was too long ago
    if clap_count == 1 and (now - first_clap_time) > MAX_GAP:
        clap_count = 0


def main():
    print("JARVIS Wake Listener")
    print(f"  Threshold : {THRESHOLD}")
    print(f"  Wake URL  : {WAKE_URL}")
    print(f"  Listening for double-clap...")
    print()

    with sd.InputStream(
        samplerate=SAMPLE_RATE,
        blocksize=BLOCK_SIZE,
        channels=1,
        dtype="float32",
        callback=audio_callback,
    ):
        try:
            while True:
                time.sleep(0.1)
        except KeyboardInterrupt:
            print("\nStopped.")


if __name__ == "__main__":
    main()
