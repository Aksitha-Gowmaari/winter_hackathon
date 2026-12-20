"""Voice synthesis interfaces for WinterGuard alerts.

Keeps voice alert orchestration decoupled from AWS Polly during local work.
"""

from __future__ import annotations

from dataclasses import dataclass
import threading
from typing import Protocol

from .models import Language


@dataclass(frozen=True)
class VoiceArtifact:
    """Metadata describing a synthesised voice alert (local mock or cloud audio)."""

    language: Language
    text: str
    provider: str
    audio_reference: str


class VoiceSynthesizer(Protocol):
    """Contract for converting alert text into playable voice output."""

    def synthesize(self, text: str, language: Language) -> VoiceArtifact:
        """Synthesize speech from alert text in the requested language."""
        ...


class MockVoiceSynthesizer:
    """Local mock voice synthesizer recording generated voice payloads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.synthesized_artifacts: list[VoiceArtifact] = []

    def synthesize(self, text: str, language: Language) -> VoiceArtifact:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Voice synthesis requires non-empty text.")
        with self._lock:
            artifact = VoiceArtifact(
                language=language,
                text=text,
                provider="mock_polly",
                audio_reference=f"mock://voice/{language.value}/{len(self.synthesized_artifacts) + 1}",
            )
            self.synthesized_artifacts.append(artifact)
            return artifact


class AWSPollyAdapter:
    """Placeholder adapter for future AWS Polly integration."""

    def synthesize(self, text: str, language: Language) -> VoiceArtifact:
        """Future AWS Polly implementation (requires boto3 and AWS credentials)."""
        raise NotImplementedError("AWS Polly integration is deferred.")
