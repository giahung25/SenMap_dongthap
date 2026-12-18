from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.core.config import settings
from app.routers.monuments import router as monuments_router
from app.routers.tts import router as tts_router

app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.VERSION,
    description=(
        "Backend API Web GIS giới thiệu và tra cứu các di tích lịch sử, văn hóa trên địa bàn tỉnh Đồng Tháp. "
        "Sử dụng PostgreSQL 16 + PostGIS 3.4 (hệ quy chiếu WGS 84 - EPSG:4326), chuẩn GeoJSON RFC 7946 "
        "và thuyết minh giọng nói AI qua OpenRouter (`heygen/heygen-voice-1-turbo:free`)."
    ),
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "X-TTS-Model",
        "X-TTS-Voice",
        "X-TTS-Sample-Rate",
        "X-TTS-Channels",
        "X-TTS-Duration",
        "X-TTS-Cache",
        "X-Generation-Id",
    ],
)

app.include_router(monuments_router)
app.include_router(tts_router)


@app.get(
    "/",
    summary="Root Endpoint",
    description="Thông tin cơ bản và đường dẫn tài liệu Swagger UI của hệ thống SenMap Đồng Tháp.",
    tags=["Root"],
)
def root():
    return {
        "project": settings.PROJECT_NAME,
        "version": settings.VERSION,
        "docs": "/docs",
        "health": "/api/v1/health",
    }
