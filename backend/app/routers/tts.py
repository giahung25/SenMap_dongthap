from fastapi import APIRouter, Response

from app.core.config import settings
from app.schemas.tts import TtsSpeechRequest, TtsVoicesResponse
from app.services.tts_service import TtsService

router = APIRouter(prefix="/api/v1/tts", tags=["SenMap AI Voice Narration (HeyGen TTS)"])


@router.get(
    "/voices",
    response_model=TtsVoicesResponse,
    summary="Danh sách giọng đọc AI HeyGen Voice 1 Turbo",
    description=(
        "Trả về danh sách 10 giọng đọc được hỗ trợ bởi model `heygen/heygen-voice-1-turbo:free` "
        "trên OpenRouter cùng trạng thái cấu hình dịch vụ TTS của Backend."
    ),
)
def list_tts_voices() -> TtsVoicesResponse:
    return TtsVoicesResponse(
        provider="OpenRouter",
        model=settings.OPENROUTER_TTS_MODEL,
        default_voice=settings.OPENROUTER_TTS_DEFAULT_VOICE,
        configured=TtsService.is_configured(),
        pregenerated_voices=TtsService.get_pregenerated_voice_ids(),
        voices=TtsService.get_voices(),
    )


@router.post(
    "/speech",
    summary="Tổng hợp giọng thuyết minh di tích (Audio WAV từ HeyGen Voice 1 Turbo)",
    description=(
        "Gọi OpenRouter Speech API với model `heygen/heygen-voice-1-turbo:free` (`response_format=pcm`), "
        "chuyển đổi luồng PCM 16-bit sang chuẩn WAV (`audio/wav`) phát trực tiếp trên trình duyệt và áp dụng bộ nhớ đệm LRU."
    ),
    responses={
        200: {
            "content": {"audio/wav": {}},
            "description": "Luồng âm thanh WAV chất lượng cao (44.1kHz PCM 16-bit).",
        }
    },
)
async def generate_tts_speech(payload: TtsSpeechRequest) -> Response:
    audio = await TtsService.synthesize_speech(
        text=payload.text,
        voice=payload.voice,
    )
    headers = {
        "X-TTS-Model": audio.model,
        "X-TTS-Voice": audio.voice,
        "X-TTS-Sample-Rate": str(audio.sample_rate),
        "X-TTS-Channels": str(audio.channels),
        "X-TTS-Duration": f"{audio.duration_seconds:.2f}",
        "X-TTS-Cache": "HIT" if audio.cache_hit else "MISS",
        "Cache-Control": "public, max-age=3600",
    }
    if audio.generation_id:
        headers["X-Generation-Id"] = audio.generation_id

    return Response(
        content=audio.wav_bytes,
        media_type="audio/wav",
        headers=headers,
    )
