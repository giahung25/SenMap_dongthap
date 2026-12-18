from typing import List, Literal, Optional
from pydantic import BaseModel, Field, field_validator


HEYGEN_VOICE_IDS = (
    "nadine",
    "tabitha",
    "bram",
    "gareth",
    "noelle",
    "meredith",
    "sabrina",
    "lucian",
    "weston",
    "vincent",
)

PREGENERATED_VOICE_IDS = (
    "nadine",
    "noelle",
    "bram",
)

# Ánh xạ tương thích ngược từ ID giọng đọc cũ trên giao diện sang giọng HeyGen Voice Turbo
LEGACY_VOICE_ALIASES = {
    "nu-nam-bo": "nadine",
    "nam-nam-bo": "bram",
    "nu-bac-bo": "noelle",
    "en-us": "nadine",
    "en-gb": "gareth",
}


class TtsSpeechRequest(BaseModel):
    text: str = Field(
        ...,
        min_length=1,
        max_length=2500,
        description="Nội dung kịch bản thuyết minh cần chuyển sang giọng nói (Tiếng Việt hoặc Tiếng Anh).",
    )
    voice: str = Field(
        default="nadine",
        description=(
            "Tên giọng đọc HeyGen Voice 1 Turbo trên OpenRouter "
            "(nadine, noelle, sabrina, meredith, tabitha, bram, gareth, lucian, weston, vincent)."
        ),
    )
    lang: Optional[Literal["vi", "en"]] = Field(
        default="vi",
        description="Ngôn ngữ thuyết minh hiện tại trên giao diện ('vi' hoặc 'en').",
    )

    @field_validator("text")
    @classmethod
    def validate_non_empty_text(cls, value: str) -> str:
        cleaned = " ".join(value.split()).strip()
        if not cleaned:
            raise ValueError("Nội dung thuyết minh không được để trống.")
        return cleaned

    @field_validator("voice")
    @classmethod
    def validate_voice(cls, value: str) -> str:
        normalized = value.strip().lower()
        resolved = LEGACY_VOICE_ALIASES.get(normalized, normalized)
        if resolved not in HEYGEN_VOICE_IDS:
            allowed = ", ".join(HEYGEN_VOICE_IDS)
            raise ValueError(
                f"Giọng đọc '{value}' không được hỗ trợ. Danh sách giọng HeyGen hợp lệ: {allowed}."
            )
        return resolved


class TtsVoiceOption(BaseModel):
    id: str
    name: str
    gender: Literal["female", "male"]
    label_vi: str
    label_en: str
    pregenerated: bool = False


class TtsVoicesResponse(BaseModel):
    provider: str = "OpenRouter"
    model: str
    default_voice: str
    configured: bool
    pregenerated_voices: List[str]
    voices: List[TtsVoiceOption]
