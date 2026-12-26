"""Record a short command with your device recorder, then review and submit it."""
import argparse
import os
from pathlib import Path

import httpx


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording", type=Path)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--user", default="voice-demo")
    args = parser.parse_args()
    types = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4",
             ".ogg": "audio/ogg", ".webm": "audio/webm", ".flac": "audio/flac"}
    mime = types.get(args.recording.suffix.lower())
    if not mime or not args.recording.is_file() or args.recording.stat().st_size > 10 * 1024 * 1024:
        parser.error("Provide a supported recording no larger than 10 MiB.")
    headers = {"X-User-ID": args.user}
    if token := os.getenv("KUBER_USER_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    with httpx.Client(base_url=args.url, headers=headers, timeout=30) as client:
        result = client.post("/voice/transcribe", content=args.recording.read_bytes(), headers={"Content-Type": mime})
        result.raise_for_status()
        transcript = result.json()["transcript"]
        print(f"Recognized: {transcript}")
        correction = input("Optional correction (Enter to keep the transcript): ").strip()
        if correction:
            transcript = correction
        if input("Send this exact text to chat? [yes/no] ").strip().lower() == "yes":
            reply = client.post("/chat", json={"message": transcript})
            reply.raise_for_status()
            print(reply.json())


if __name__ == "__main__":
    main()
