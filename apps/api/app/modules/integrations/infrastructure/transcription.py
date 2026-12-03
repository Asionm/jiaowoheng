from urllib.parse import urlsplit

import httpx

from app.core.config import settings


def processor_origin() -> str:
    parsed = urlsplit(settings.asr_base_url)
    if not parsed.hostname:
        return "未配置自建转写服务"
    host = f"[{parsed.hostname}]" if ":" in parsed.hostname else parsed.hostname
    return f"{parsed.scheme}://{host}" + (f":{parsed.port}" if parsed.port else "")


def transcribe(audio: bytes) -> str:
    """Forward only this explicitly approved clip to an administrator-configured ASR.

    This gateway never writes audio to disk or includes it in application logs.
    """
    if not settings.asr_base_url or not settings.asr_model:
        raise RuntimeError("尚未配置自建语音转写服务，原音频仍保留在手表")
    parsed = urlsplit(settings.asr_base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
        raise RuntimeError("自建语音转写服务地址无效")
    headers = {"Authorization": f"Bearer {settings.asr_api_key}"} if settings.asr_api_key else {}
    try:
        with httpx.Client(timeout=25, follow_redirects=False) as client:
            response = client.post(
                settings.asr_base_url.rstrip("/") + "/audio/transcriptions",
                headers=headers,
                files={"file": ("clip.wav", audio, "audio/wav")},
                data={"model": settings.asr_model, "language": "zh", "response_format": "json"},
            )
            response.raise_for_status()
            text = response.json().get("text", "")
    except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
        raise RuntimeError("转写暂时失败，可保留本地片段后重试") from exc
    if not isinstance(text, str) or not text.strip() or len(text) > 20000:
        raise RuntimeError("未收到可保存的转写文字，原音频仍在手表")
    return text.strip()
