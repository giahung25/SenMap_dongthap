import io
import sys
from pathlib import Path
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings
from app.main import app
from app.services.tts_service import TtsService

client = TestClient(app)


def test_list_tts_voices_contract():
    """Kiểm tra danh sách 10 giọng đọc HeyGen Voice 1 Turbo và cấu hình model OpenRouter."""
    response = client.get("/api/v1/tts/voices")
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "OpenRouter"
    assert data["model"] == "heygen/heygen-voice-1-turbo:free"
    assert data["default_voice"] == "nadine"
    assert isinstance(data["configured"], bool)
    assert data["pregenerated_voices"] == ["nadine", "noelle", "bram"]
    voice_ids = [v["id"] for v in data["voices"]]
    assert len(voice_ids) == 10
    for expected in ("nadine", "noelle", "sabrina", "bram", "gareth", "vincent"):
        assert expected in voice_ids
    pregenerated_by_id = {v["id"]: v["pregenerated"] for v in data["voices"]}
    for vid in ("nadine", "noelle", "bram"):
        assert pregenerated_by_id[vid] is True
    for vid in ("sabrina", "meredith", "tabitha", "gareth", "lucian", "weston", "vincent"):
        assert pregenerated_by_id[vid] is False


def test_tts_speech_validation_errors():
    """Kiểm tra chặn văn bản rỗng và giọng đọc không hợp lệ (HTTP 422)."""
    res_empty = client.post("/api/v1/tts/speech", json={"text": "   ", "voice": "nadine"})
    assert res_empty.status_code == 422

    res_bad_voice = client.post(
        "/api/v1/tts/speech",
        json={"text": "Xin chào Đồng Tháp", "voice": "nonexistent_voice"},
    )
    assert res_bad_voice.status_code == 422


def test_tts_speech_pcm_to_wav_and_cache(monkeypatch):
    """Kiểm tra gọi OpenRouter HeyGen Voice 1 Turbo (PCM -> WAV hợp lệ), ánh xạ giọng cũ và bộ nhớ đệm LRU."""
    TtsService.clear_cache()
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "sk-or-v1-test-key-mock")
    monkeypatch.setattr(settings, "OPENROUTER_TTS_MODEL", "heygen/heygen-voice-1-turbo:free")

    # Giả lập 0.5 giây PCM 16-bit mono @ 44100 Hz = 44100 bytes
    fake_pcm = b"\x00\x01" * 22050
    captured_requests = []

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None):
            captured_requests.append({"url": url, "headers": headers, "json": json})
            return httpx.Response(
                status_code=200,
                content=fake_pcm,
                headers={
                    "Content-Type": "audio/pcm;rate=44100;channels=1",
                    "X-Generation-Id": "gen-tts-mock-001",
                },
            )

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)

    # Lần 1: dùng alias cũ 'nu-nam-bo' -> phải tự động chuyển thành 'nadine'
    res1 = client.post(
        "/api/v1/tts/speech",
        json={"text": "Chào mừng đến với Đất Sen Hồng Đồng Tháp.", "voice": "nu-nam-bo", "lang": "vi"},
    )
    assert res1.status_code == 200
    assert res1.headers["content-type"].startswith("audio/wav")
    assert res1.headers["x-tts-model"] == "heygen/heygen-voice-1-turbo:free"
    assert res1.headers["x-tts-voice"] == "nadine"
    assert res1.headers["x-tts-cache"] == "MISS"
    assert res1.headers["x-generation-id"] == "gen-tts-mock-001"
    assert len(captured_requests) == 1
    assert captured_requests[0]["json"] == {
        "model": "heygen/heygen-voice-1-turbo:free",
        "input": "Chào mừng đến với Đất Sen Hồng Đồng Tháp.",
        "voice": "nadine",
        "response_format": "pcm",
    }

    # Xác minh file WAV trả về hợp lệ đúng chuẩn RIFF WAVE 44.1kHz 16-bit mono
    assert res1.content[:4] == b"RIFF"
    with wave.open(io.BytesIO(res1.content), "rb") as wav_file:
        assert wav_file.getnchannels() == 1
        assert wav_file.getsampwidth() == 2
        assert wav_file.getframerate() == 44100
        assert wav_file.getnframes() == 22050

    # Lần 2: cùng nội dung & giọng đọc -> phải HIT cache, không gọi lại OpenRouter
    res2 = client.post(
        "/api/v1/tts/speech",
        json={"text": "Chào mừng đến với Đất Sen Hồng Đồng Tháp.", "voice": "nadine", "lang": "vi"},
    )
    assert res2.status_code == 200
    assert res2.headers["x-tts-cache"] == "HIT"
    assert len(captured_requests) == 1
    TtsService.clear_cache()


def test_tts_missing_api_key_returns_503(monkeypatch):
    """Kiểm tra trả về HTTP 503 rõ ràng nếu máy chủ chưa cấu hình OPENROUTER_API_KEY."""
    TtsService.clear_cache()
    monkeypatch.setattr(settings, "OPENROUTER_API_KEY", "")
    res = client.post(
        "/api/v1/tts/speech",
        json={"text": "Thử nghiệm thiếu API key", "voice": "nadine"},
    )
    assert res.status_code == 503
