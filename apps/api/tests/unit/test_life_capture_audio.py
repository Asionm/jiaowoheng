import base64
import io
import wave
from dataclasses import replace

import httpx
import pytest

from app.core.config import settings
from app.modules.integrations.domain.life_capture import decode_audio
from app.modules.integrations.infrastructure import transcription
from tests.integration.test_life_capture import payload


@pytest.mark.parametrize("channels,rate,width", [(2, 16000, 2), (1, 8000, 2), (1, 16000, 1)])
def test_reject_wrong_pcm_format(channels, rate, width):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as audio:
        audio.setnchannels(channels)
        audio.setframerate(rate)
        audio.setsampwidth(width)
        audio.writeframes(b"\0" * (channels * rate * width))
    from app.modules.integrations.domain.life_capture import LifeClipInput

    with pytest.raises(ValueError):
        decode_audio(
            LifeClipInput(**payload(audio_base64=base64.b64encode(stream.getvalue()).decode()))
        )


def test_asr_uses_only_configured_endpoint_and_approved_audio(monkeypatch):
    monkeypatch.setattr(
        transcription,
        "settings",
        replace(
            settings,
            asr_base_url="https://asr.local/v1",
            asr_model="local-whisper",
            asr_api_key="test-asr-key",
        ),
    )
    original = httpx.Client
    requests = []

    def handle(request):
        requests.append(request)
        assert request.url == "https://asr.local/v1/audio/transcriptions"
        assert request.headers["authorization"] == "Bearer test-asr-key"
        assert b"approved-audio-only" in request.content
        assert b"local-whisper" in request.content
        return httpx.Response(200, json={"text": " 实际返回文字 "})

    monkeypatch.setattr(
        httpx, "Client", lambda **kw: original(transport=httpx.MockTransport(handle), **kw)
    )
    assert transcription.transcribe(b"approved-audio-only") == "实际返回文字"
    assert len(requests) == 1


@pytest.mark.parametrize("response", [{}, {"text": ""}, {"text": 23}, {"text": "a" * 20001}])
def test_bad_recognizer_response_is_not_saved(monkeypatch, response):
    monkeypatch.setattr(
        transcription,
        "settings",
        replace(settings, asr_base_url="https://asr.local/v1", asr_model="local-whisper"),
    )
    original = httpx.Client
    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kw: original(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=response)), **kw
        ),
    )
    with pytest.raises(RuntimeError, match="未收到"):
        transcription.transcribe(b"approved")


def test_status_does_not_expose_credentials(monkeypatch):
    monkeypatch.setattr(
        transcription,
        "settings",
        replace(settings, asr_base_url="https://secret:password@asr.local:8000/v1"),
    )
    assert transcription.processor_origin() == "https://asr.local:8000"
