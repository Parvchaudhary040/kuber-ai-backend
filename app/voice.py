"""Optional speech recognition; transcribed text never executes a command."""
from typing import Protocol

import httpx
from pydantic import BaseModel

from app.errors import DomainError

MAX_AUDIO_BYTES = 10 * 1024 * 1024
AUDIO_EXTENSIONS = {
    "audio/wav": "wav", "audio/x-wav": "wav", "audio/mpeg": "mp3",
    "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/m4a": "m4a",
    "audio/ogg": "ogg", "audio/webm": "webm", "audio/flac": "flac",
}


class TranscriptResponse(BaseModel):
    transcript: str
    requires_review: bool = True


class SpeechProvider(Protocol):
    def transcribe(self, audio: bytes, content_type: str) -> str: ...


class GroqSpeechProvider:
    def __init__(self, api_key: str):
        self.api_key = api_key

    def transcribe(self, audio: bytes, content_type: str) -> str:
        response = httpx.post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {self.api_key}"},
            files={"file": (f"command.{AUDIO_EXTENSIONS[content_type]}", audio, content_type)},
            data={"model": "whisper-large-v3-turbo", "response_format": "json"},
            timeout=20.0,
        )
        response.raise_for_status()
        return response.json()["text"]


def transcribe_audio(provider: SpeechProvider | None, audio: bytes, content_type: str) -> TranscriptResponse:
    if not audio:
        raise DomainError("empty_audio", "Provide a non-empty audio recording.")
    if provider is None:
        raise DomainError("voice_unavailable", "Voice requires a configured speech provider.", 503)
    try:
        transcript = provider.transcribe(audio, content_type)
    except Exception:
        raise DomainError("voice_unavailable", "Speech recognition failed. Retry or type your command.", 503) from None
    if not isinstance(transcript, str) or not transcript.strip() or len(transcript.strip()) > 2000:
        raise DomainError("invalid_transcript", "No usable command was recognized. Retry or type your command.", 422)
    return TranscriptResponse(transcript=transcript.strip())
