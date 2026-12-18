"""Pre-generate MP3 narration files for curated HeyGen voices across 20 Đồng Tháp monuments (VI & EN)."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Dict, List, Optional, Set, Tuple

import httpx
import imageio_ffmpeg

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPO_ROOT / "backend"
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import settings
from app.services.tts_service import PLACEHOLDER_API_KEYS, TtsService

CURATED_VOICES: Tuple[str, ...] = ("nadine", "noelle", "bram", "gareth")
GENERATION_VOICE_ORDER: Tuple[str, ...] = ("nadine", "bram", "noelle", "gareth")
LANGUAGES: Tuple[str, ...] = ("vi", "en")

OUTPUT_ROOT = REPO_ROOT / "frontend" / "public" / "audio" / "tts"
MANIFEST_PATH = OUTPUT_ROOT / "manifest.json"

MIN_VALID_MP3_BYTES = 4096
MAX_CONCURRENCY = 3
RETRY_BACKOFFS: Tuple[int, ...] = (3, 8, 15, 30, 45)
BITRATE = "64k"
BITRATE_BPS = 64000
EXPECTED_MONUMENT_IDS: Set[int] = set(range(1, 21))


class DailyQuotaExhaustedError(RuntimeError):
    """Raised immediately when OpenRouter reports daily free-tier limit exhausted."""


def load_monument_scripts() -> List[Dict[str, str]]:
    """Extract verbatim VI and EN narration texts from frontend data modules via Node."""
    monuments_url = (REPO_ROOT / "frontend" / "src" / "data" / "monumentsData.js").as_uri()
    translations_url = (
        REPO_ROOT / "frontend" / "src" / "data" / "monumentsTranslationsEn.js"
    ).as_uri()

    node_script = f"""
import {{ INITIAL_MONUMENTS }} from {json.dumps(monuments_url)};
import {{ getLocalizedMonument }} from {json.dumps(translations_url)};

const items = INITIAL_MONUMENTS.map((m) => {{
  const vi = getLocalizedMonument(m, 'vi');
  const en = getLocalizedMonument(m, 'en');
  return {{
    id: m.id,
    vi: (vi.displayAudioScript || vi.displayHistory || '').trim(),
    en: (en.displayAudioScript || en.displayHistory || '').trim(),
  }};
}});
process.stdout.write(JSON.stringify(items));
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", node_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    items = json.loads(proc.stdout)
    normalized: List[Dict[str, str]] = []
    for item in items:
        normalized.append(
            {
                "id": int(item["id"]),
                "vi": " ".join(str(item["vi"]).split()).strip(),
                "en": " ".join(str(item["en"]).split()).strip(),
            }
        )
    return sorted(normalized, key=lambda x: x["id"])


def load_existing_manifest() -> Dict[str, dict]:
    if not MANIFEST_PATH.exists():
        return {}
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        entries = data.get("entries")
        return entries if isinstance(entries, dict) else {}
    except Exception:
        return {}


def compute_ready_voices_by_lang(entries: Dict[str, dict]) -> Dict[str, List[str]]:
    ready: Dict[str, List[str]] = {lang: [] for lang in LANGUAGES}
    for lang in LANGUAGES:
        for voice in CURATED_VOICES:
            present_ids: Set[int] = set()
            prefix = f"{voice}:{lang}:"
            for key in entries:
                if key.startswith(prefix):
                    try:
                        present_ids.add(int(key.split(":", 2)[2]))
                    except ValueError:
                        pass
            if EXPECTED_MONUMENT_IDS.issubset(present_ids):
                ready[lang].append(voice)
    return ready


def save_manifest(entries: Dict[str, dict], model: str) -> None:
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    ordered_entries = {key: entries[key] for key in sorted(entries.keys())}
    ready_by_lang = compute_ready_voices_by_lang(ordered_entries)
    manifest_payload = {
        "generatedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "model": model,
        "format": "mp3",
        "bitrate": BITRATE,
        "voices": ready_by_lang.get("vi", []),
        "readyVoicesByLang": ready_by_lang,
        "languages": list(LANGUAGES),
        "totalFiles": len(ordered_entries),
        "entries": ordered_entries,
    }
    tmp_manifest = MANIFEST_PATH.with_suffix(".json.tmp")
    tmp_manifest.write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(tmp_manifest, MANIFEST_PATH)


def probe_mp3_duration(ffmpeg_exe: str, mp3_path: Path, size_bytes: int) -> float:
    """Measure exact MP3 duration via ffmpeg stderr, falling back to CBR bitrate estimate."""
    try:
        proc = subprocess.run(
            [ffmpeg_exe, "-i", str(mp3_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="ignore",
        )
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
        if match:
            hours, mins, secs = int(match.group(1)), int(match.group(2)), float(match.group(3))
            measured = hours * 3600 + mins * 60 + secs
            if measured > 0:
                return round(measured, 2)
    except Exception:
        pass
    return round((size_bytes * 8.0) / BITRATE_BPS, 2)


def rebuild_manifest_from_disk(model: str) -> Dict[str, dict]:
    """Scan existing MP3 files under OUTPUT_ROOT and rebuild manifest.json offline."""
    existing_entries = load_existing_manifest()
    rebuilt: Dict[str, dict] = {}
    ffmpeg_exe: Optional[str] = None
    try:
        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        ffmpeg_exe = None

    if OUTPUT_ROOT.exists():
        for voice_dir in sorted(OUTPUT_ROOT.iterdir()):
            if not voice_dir.is_dir():
                continue
            voice = voice_dir.name
            for lang_dir in sorted(voice_dir.iterdir()):
                if not lang_dir.is_dir():
                    continue
                lang = lang_dir.name
                for mp3_path in sorted(lang_dir.glob("monument_*.mp3")):
                    size_bytes = mp3_path.stat().st_size
                    if size_bytes <= MIN_VALID_MP3_BYTES:
                        continue
                    try:
                        monument_id = int(mp3_path.stem.split("_", 1)[1])
                    except (IndexError, ValueError):
                        continue
                    entry_key = f"{voice}:{lang}:{monument_id}"
                    public_path = f"/audio/tts/{voice}/{lang}/monument_{monument_id}.mp3"
                    old_duration = existing_entries.get(entry_key, {}).get("duration")
                    if isinstance(old_duration, (int, float)) and old_duration > 0:
                        duration = round(float(old_duration), 2)
                    elif ffmpeg_exe:
                        duration = probe_mp3_duration(ffmpeg_exe, mp3_path, size_bytes)
                    else:
                        duration = round((size_bytes * 8.0) / BITRATE_BPS, 2)
                    rebuilt[entry_key] = {
                        "path": public_path,
                        "duration": duration,
                        "sizeBytes": int(size_bytes),
                    }

    save_manifest(rebuilt, model)
    return rebuilt


def convert_wav_to_mp3(ffmpeg_exe: str, wav_bytes: bytes, out_path: Path) -> int:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = out_path.with_suffix(".mp3.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    cmd = [
        ffmpeg_exe,
        "-y",
        "-f",
        "wav",
        "-i",
        "pipe:0",
        "-codec:a",
        "libmp3lame",
        "-b:a",
        BITRATE,
        "-ar",
        "24000",
        "-ac",
        "1",
        "-f",
        "mp3",
        str(tmp_path),
    ]
    proc = subprocess.run(cmd, input=wav_bytes, capture_output=True)
    if proc.returncode != 0:
        err_msg = proc.stderr.decode("utf-8", errors="ignore")[-400:]
        if tmp_path.exists():
            tmp_path.unlink()
        raise RuntimeError(f"ffmpeg failed (rc={proc.returncode}): {err_msg}")

    size_bytes = tmp_path.stat().st_size if tmp_path.exists() else 0
    if size_bytes <= MIN_VALID_MP3_BYTES:
        if tmp_path.exists():
            tmp_path.unlink()
        raise RuntimeError(f"Generated MP3 too small ({size_bytes} bytes) for {out_path.name}")

    os.replace(tmp_path, out_path)
    return size_bytes


async def fetch_pcm_with_retry(
    client: httpx.AsyncClient,
    headers: Dict[str, str],
    model: str,
    voice: str,
    text: str,
    label: str,
) -> Tuple[bytes, str]:
    payload = {
        "model": model,
        "input": text,
        "voice": voice,
        "response_format": "pcm",
    }
    max_attempts = len(RETRY_BACKOFFS) + 1
    last_error: str = "Unknown error"

    for attempt in range(1, max_attempts + 1):
        try:
            response = await client.post(
                settings.OPENROUTER_TTS_URL,
                headers=headers,
                json=payload,
            )
            if response.status_code == 200 and response.content:
                return response.content, response.headers.get("Content-Type", "")

            raw_text = response.text or ""
            if response.status_code == 429 and "free-models-per-day" in raw_text:
                raise DailyQuotaExhaustedError(
                    f"[{label}] OpenRouter daily free limit exhausted (free-models-per-day): {raw_text[:200]}"
                )

            retryable = response.status_code == 429 or response.status_code >= 500
            snippet = raw_text[:200].replace("\n", " ")
            last_error = f"HTTP {response.status_code}: {snippet}"
            if not retryable:
                raise RuntimeError(f"[{label}] Non-retryable OpenRouter error: {last_error}")
        except (httpx.TimeoutException, httpx.HTTPError) as exc:
            last_error = f"{type(exc).__name__}: {exc}"

        if attempt < max_attempts:
            delay = RETRY_BACKOFFS[attempt - 1]
            print(
                f"  [RETRY] {label} attempt {attempt}/{max_attempts} failed ({last_error}); waiting {delay}s...",
                flush=True,
            )
            await asyncio.sleep(delay)

    raise RuntimeError(f"[{label}] Exhausted retries: {last_error}")


async def process_single_task(
    semaphore: asyncio.Semaphore,
    client: httpx.AsyncClient,
    ffmpeg_exe: str,
    headers: Dict[str, str],
    model: str,
    voice: str,
    lang: str,
    monument_id: int,
    text: str,
    entries: Dict[str, dict],
    lock: asyncio.Lock,
    state: Dict[str, int],
) -> None:
    entry_key = f"{voice}:{lang}:{monument_id}"
    public_path = f"/audio/tts/{voice}/{lang}/monument_{monument_id}.mp3"
    out_path = OUTPUT_ROOT / voice / lang / f"monument_{monument_id}.mp3"

    if out_path.exists() and out_path.stat().st_size > MIN_VALID_MP3_BYTES:
        size_bytes = out_path.stat().st_size
        existing = entries.get(entry_key, {})
        duration = existing.get("duration")
        if not isinstance(duration, (int, float)) or duration <= 0:
            duration = round((size_bytes * 8.0) / BITRATE_BPS, 2)
        async with lock:
            entries[entry_key] = {
                "path": public_path,
                "duration": round(float(duration), 2),
                "sizeBytes": int(size_bytes),
            }
            state["skipped"] += 1
            state["done"] += 1
        return

    async with semaphore:
        raw_audio, content_type = await fetch_pcm_with_retry(
            client=client,
            headers=headers,
            model=model,
            voice=voice,
            text=text,
            label=entry_key,
        )

    wav_bytes, _, _, duration = TtsService.pcm_to_wav_bytes(raw_audio, content_type)
    size_bytes = await asyncio.to_thread(convert_wav_to_mp3, ffmpeg_exe, wav_bytes, out_path)

    async with lock:
        entries[entry_key] = {
            "path": public_path,
            "duration": round(float(duration), 2),
            "sizeBytes": int(size_bytes),
        }
        state["generated"] += 1
        state["done"] += 1
        completed = state["done"]
        total = state["total"]
        print(
            f"[{completed}/{total}] OK {entry_key} ({duration:.2f}s, {size_bytes // 1024} KB)",
            flush=True,
        )
        if state["generated"] % 10 == 0:
            save_manifest(entries, model)


async def main() -> int:
    api_key = (settings.OPENROUTER_API_KEY or "").strip()
    if api_key in PLACEHOLDER_API_KEYS:
        print("ERROR: OPENROUTER_API_KEY is not configured in .env.", file=sys.stderr)
        return 1

    model = (settings.OPENROUTER_TTS_MODEL or "heygen/heygen-voice-1-turbo:free").strip()
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    scripts = load_monument_scripts()
    entries = load_existing_manifest()

    # Priority: all VI (nadine -> bram -> noelle -> gareth), then all EN (nadine -> bram -> noelle -> gareth)
    jobs: List[Tuple[str, str, int, str]] = []
    for lang in LANGUAGES:
        for voice in GENERATION_VOICE_ORDER:
            for item in scripts:
                text = item[lang]
                if not text:
                    raise RuntimeError(f"Missing {lang} text for monument {item['id']}")
                jobs.append((voice, lang, item["id"], text))

    state = {"done": 0, "generated": 0, "skipped": 0, "total": len(jobs)}
    print(
        f"Starting TTS pre-generation: {len(jobs)} targets | model={model} | concurrency={MAX_CONCURRENCY}",
        flush=True,
    )

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://senmap.dongthap.gov.vn",
        "X-Title": "SenMap Dong Thap Cultural Heritage WebGIS",
    }

    semaphore = asyncio.Semaphore(MAX_CONCURRENCY)
    lock = asyncio.Lock()
    failures: List[str] = []

    try:
        quota_exhausted = False
        async with httpx.AsyncClient(timeout=settings.TTS_TIMEOUT_SECONDS) as client:
            # Run by (lang, voice) batches so priority order is strictly preserved even with concurrency=3
            for lang in LANGUAGES:
                if quota_exhausted:
                    break
                for voice in GENERATION_VOICE_ORDER:
                    if quota_exhausted:
                        break
                    batch = [j for j in jobs if j[0] == voice and j[1] == lang]
                    print(f"\n--- Batch {lang.upper()} / voice={voice} ({len(batch)} items) ---", flush=True)
                    results = await asyncio.gather(
                        *[
                            process_single_task(
                                semaphore=semaphore,
                                client=client,
                                ffmpeg_exe=ffmpeg_exe,
                                headers=headers,
                                model=model,
                                voice=v,
                                lang=l,
                                monument_id=mid,
                                text=txt,
                                entries=entries,
                                lock=lock,
                                state=state,
                            )
                            for v, l, mid, txt in batch
                        ],
                        return_exceptions=True,
                    )
                    for (v, l, mid, _), res in zip(batch, results):
                        if isinstance(res, DailyQuotaExhaustedError):
                            quota_exhausted = True
                            err = f"{v}:{l}:{mid} -> {res}"
                            failures.append(err)
                            print(f"  [QUOTA STOP] {err}", file=sys.stderr, flush=True)
                        elif isinstance(res, Exception):
                            err = f"{v}:{l}:{mid} -> {res}"
                            failures.append(err)
                            print(f"  [FAIL] {err}", file=sys.stderr, flush=True)
                    save_manifest(entries, model)
                    if quota_exhausted:
                        print(
                            "Stopping immediately because OpenRouter free-models-per-day quota is exhausted.",
                            file=sys.stderr,
                            flush=True,
                        )
                        break
    finally:
        save_manifest(entries, model)

    print(
        f"\nSummary: total={state['total']}, generated={state['generated']}, "
        f"skipped={state['skipped']}, failed={len(failures)}, manifest_entries={len(entries)}",
        flush=True,
    )
    if failures:
        print("Failures:", file=sys.stderr)
        for f_err in failures:
            print(f"  - {f_err}", file=sys.stderr)
        return 1
    return 0


def cli() -> int:
    parser = argparse.ArgumentParser(description="Pre-generate HeyGen TTS MP3 audio files for SenMap.")
    parser.add_argument(
        "--rebuild-manifest",
        action="store_true",
        help="Scan existing MP3 files on disk and rebuild manifest.json without calling OpenRouter.",
    )
    args = parser.parse_args()
    model = (settings.OPENROUTER_TTS_MODEL or "heygen/heygen-voice-1-turbo:free").strip()

    if args.rebuild_manifest:
        rebuilt = rebuild_manifest_from_disk(model)
        ready = compute_ready_voices_by_lang(rebuilt)
        print(
            f"Rebuilt manifest.json: totalFiles={len(rebuilt)}, readyVoicesByLang={ready}",
            flush=True,
        )
        return 0

    return asyncio.run(main())


if __name__ == "__main__":
    raise SystemExit(cli())
