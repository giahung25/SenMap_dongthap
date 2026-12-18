"""Dịch vụ chuyển đổi văn bản sang giọng nói (Text-to-Speech) qua OpenRouter HeyGen Voice 1 Turbo."""

from collections import OrderedDict
from dataclasses import dataclass
import hashlib
import io
from typing import List, Optional, Tuple
import wave

from fastapi import HTTPException, status
import httpx

from app.core.config import settings
from app.schemas.tts import HEYGEN_VOICE_IDS, PREGENERATED_VOICE_IDS, TtsVoiceOption


DEFAULT_PCM_RATE = 44100
DEFAULT_PCM_CHANNELS = 1
PCM_SAMPLE_WIDTH = 2  # 16-bit signed linear PCM
PLACEHOLDER_API_KEYS = {"", "your_openrouter_api_key_here"}

HEYGEN_VOICE_CATALOG: List[TtsVoiceOption] = [
    TtsVoiceOption(
        id="nadine",
        name="Nadine",
        gender="female",
        label_vi="Nadine — Nữ truyền cảm (Mặc định)",
        label_en="Nadine — Warm Narrator (Default)",
        pregenerated=True,
    ),
    TtsVoiceOption(
        id="noelle",
        name="Noelle",
        gender="female",
        label_vi="Noelle — Nữ thanh lịch, trong trẻo",
        label_en="Noelle — Graceful & Clear Female",
        pregenerated=True,
    ),
    TtsVoiceOption(
        id="sabrina",
        name="Sabrina",
        gender="female",
        label_vi="Sabrina — Nữ tự nhiên, thân thiện",
        label_en="Sabrina — Natural & Friendly Female",
    ),
    TtsVoiceOption(
        id="meredith",
        name="Meredith",
        gender="female",
        label_vi="Meredith — Nữ kể chuyện di sản",
        label_en="Meredith — Heritage Storyteller Female",
    ),
    TtsVoiceOption(
        id="tabitha",
        name="Tabitha",
        gender="female",
        label_vi="Tabitha — Nữ sống động, hiện đại",
        label_en="Tabitha — Expressive Modern Female",
    ),
    TtsVoiceOption(
        id="bram",
        name="Bram",
        gender="male",
        label_vi="Bram — Nam trầm ấm, chững chạc",
        label_en="Bram — Warm Baritone Male",
        pregenerated=True,
    ),
    TtsVoiceOption(
        id="gareth",
        name="Gareth",
        gender="male",
        label_vi="Gareth — Nam cổ điển, học thuật",
        label_en="Gareth — Classic Historic Male",
    ),
    TtsVoiceOption(
        id="lucian",
        name="Lucian",
        gender="male",
        label_vi="Lucian — Nam sâu lắng, truyền cảm",
        label_en="Lucian — Resonant Storyteller Male",
    ),
    TtsVoiceOption(
        id="weston",
        name="Weston",
        gender="male",
        label_vi="Weston — Nam rõ ràng, tự tin",
        label_en="Weston — Clear Guide Male",
    ),
    TtsVoiceOption(
        id="vincent",
        name="Vincent",
        gender="male",
        label_vi="Vincent — Nam điềm đạm, tự sự",
        label_en="Vincent — Calm Narrative Male",
    ),
]


@dataclass(frozen=True)
class SynthesizedAudio:
    wav_bytes: bytes
    sample_rate: int
    channels: int
    duration_seconds: float
    model: str
    voice: str
    generation_id: Optional[str] = None
    cache_hit: bool = False


class TtsService:
    """Service gọi OpenRouter Audio Speech API với model heygen/heygen-voice-1-turbo:free."""

    _cache: "OrderedDict[str, SynthesizedAudio]" = OrderedDict()

    @classmethod
    def clear_cache(cls) -> None:
        cls._cache.clear()

    @staticmethod
    def is_configured() -> bool:
        api_key = (settings.OPENROUTER_API_KEY or "").strip()
        return api_key not in PLACEHOLDER_API_KEYS

    @staticmethod
    def get_voices() -> List[TtsVoiceOption]:
        return HEYGEN_VOICE_CATALOG

    @staticmethod
    def get_pregenerated_voice_ids() -> List[str]:
        return list(PREGENERATED_VOICE_IDS)

    @staticmethod
    def parse_pcm_params(content_type: str) -> Tuple[int, int]:
        """Trích xuất sample rate và số kênh từ header Content-Type (mặc định 44100 Hz, 1 kênh)."""
        framerate = DEFAULT_PCM_RATE
        channels = DEFAULT_PCM_CHANNELS

        for part in (content_type or "").split(";"):
            part = part.strip()
            if part.startswith("rate="):
                try:
                    parsed_rate = int(part.split("=", 1)[1].strip(' "\''))
                    if parsed_rate > 0:
                        framerate = parsed_rate
                except ValueError:
                    pass
            elif part.startswith("channels="):
                try:
                    parsed_channels = int(part.split("=", 1)[1].strip(' "\''))
                    if parsed_channels > 0:
                        channels = parsed_channels
                except ValueError:
                    pass

        return framerate, channels

    @classmethod
    def pcm_to_wav_bytes(
        cls, audio_bytes: bytes, content_type: str
    ) -> Tuple[bytes, int, int, float]:
        """Đóng gói luồng PCM thô (16-bit) từ HeyGen thành dữ liệu WAV chuẩn phát trên trình duyệt."""
        framerate, channels = cls.parse_pcm_params(content_type)

        if audio_bytes[:4] == b"RIFF":
            try:
                with wave.open(io.BytesIO(audio_bytes), "rb") as existing_wav:
                    framerate = existing_wav.getframerate() or framerate
                    channels = existing_wav.getnchannels() or channels
                    frames = existing_wav.getnframes()
                    duration = frames / float(framerate) if framerate > 0 else 0.0
                    return audio_bytes, framerate, channels, duration
            except wave.Error:
                pass

        # Căn chỉnh kích thước khung mẫu (frame alignment) cho PCM 16-bit
        frame_size = PCM_SAMPLE_WIDTH * channels
        aligned_len = (len(audio_bytes) // frame_size) * frame_size
        pcm_payload = audio_bytes[:aligned_len]

        wav_buffer = io.BytesIO()
        with wave.open(wav_buffer, "wb") as wav_file:
            wav_file.setnchannels(channels)
            wav_file.setsampwidth(PCM_SAMPLE_WIDTH)
            wav_file.setframerate(framerate)
            wav_file.writeframes(pcm_payload)

        num_frames = aligned_len / float(frame_size) if frame_size > 0 else 0.0
        duration = num_frames / float(framerate) if framerate > 0 else 0.0
        return wav_buffer.getvalue(), framerate, channels, duration

    @staticmethod
    def _build_cache_key(model: str, voice: str, text: str) -> str:
        digest = hashlib.sha256(f"{model}|{voice}|{text}".encode("utf-8")).hexdigest()
        return digest

    @classmethod
    def _cache_get(cls, key: str) -> Optional[SynthesizedAudio]:
        item = cls._cache.get(key)
        if item is not None:
            cls._cache.move_to_end(key)
            return SynthesizedAudio(
                wav_bytes=item.wav_bytes,
                sample_rate=item.sample_rate,
                channels=item.channels,
                duration_seconds=item.duration_seconds,
                model=item.model,
                voice=item.voice,
                generation_id=item.generation_id,
                cache_hit=True,
            )
        return None

    @classmethod
    def _cache_put(cls, key: str, item: SynthesizedAudio) -> None:
        max_items = max(1, int(settings.TTS_CACHE_MAX_ITEMS))
        cls._cache[key] = item
        cls._cache.move_to_end(key)
        while len(cls._cache) > max_items:
            cls._cache.popitem(last=False)

    @classmethod
    async def synthesize_speech(
        cls,
        text: str,
        voice: Optional[str] = None,
    ) -> SynthesizedAudio:
        """Gọi OpenRouter HeyGen Voice 1 Turbo (PCM) và trả về WAV kèm metadata."""
        api_key = (settings.OPENROUTER_API_KEY or "").strip()
        if api_key in PLACEHOLDER_API_KEYS:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Chưa cấu hình OPENROUTER_API_KEY trên máy chủ Backend SenMap.",
            )

        model = (settings.OPENROUTER_TTS_MODEL or "heygen/heygen-voice-1-turbo:free").strip()
        resolved_voice = (voice or settings.OPENROUTER_TTS_DEFAULT_VOICE or "nadine").strip().lower()
        if resolved_voice not in HEYGEN_VOICE_IDS:
            resolved_voice = "nadine"

        cache_key = cls._build_cache_key(model=model, voice=resolved_voice, text=text)
        cached = cls._cache_get(cache_key)
        if cached is not None:
            return cached

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://senmap.dongthap.gov.vn",
            "X-Title": "SenMap Dong Thap Cultural Heritage WebGIS",
        }
        payload = {
            "model": model,
            "input": text,
            "voice": resolved_voice,
            "response_format": "pcm",
        }

        try:
            async with httpx.AsyncClient(timeout=settings.TTS_TIMEOUT_SECONDS) as client:
                response = await client.post(
                    settings.OPENROUTER_TTS_URL,
                    headers=headers,
                    json=payload,
                )
        except httpx.TimeoutException as exc:
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Hết thời gian chờ khi kết nối tới OpenRouter HeyGen Voice TTS.",
            ) from exc
        except httpx.HTTPError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Không thể kết nối tới OpenRouter TTS API: {exc}",
            ) from exc

        if response.status_code != 200:
            upstream_detail = ""
            try:
                err_json = response.json()
                if isinstance(err_json, dict):
                    err_obj = err_json.get("error")
                    if isinstance(err_obj, dict):
                        upstream_detail = str(err_obj.get("message") or "")
                    elif err_obj:
                        upstream_detail = str(err_obj)
            except Exception:
                upstream_detail = response.text[:240]

            if response.status_code == 429:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"OpenRouter HeyGen TTS đang giới hạn tần suất (429): {upstream_detail or 'Vui lòng thử lại sau giây lát.'}",
                )
            if response.status_code in (401, 403):
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="OpenRouter API Key không hợp lệ hoặc bị từ chối quyền truy cập TTS.",
                )
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Lỗi từ OpenRouter HeyGen TTS ({response.status_code}): {upstream_detail or 'Không xác định.'}",
            )

        if not response.content:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="OpenRouter HeyGen TTS trả về luồng âm thanh rỗng.",
            )

        content_type = response.headers.get("Content-Type", "")
        wav_bytes, sample_rate, channels, duration = cls.pcm_to_wav_bytes(
            response.content, content_type
        )
        result = SynthesizedAudio(
            wav_bytes=wav_bytes,
            sample_rate=sample_rate,
            channels=channels,
            duration_seconds=duration,
            model=model,
            voice=resolved_voice,
            generation_id=response.headers.get("X-Generation-Id"),
            cache_hit=False,
        )
        cls._cache_put(cache_key, result)
        return result
