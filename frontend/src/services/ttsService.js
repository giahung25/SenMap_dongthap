/**
 * Dịch vụ Thuyết minh Giọng nói AI (Text-to-Speech) qua Backend FastAPI -> OpenRouter
 * Model mặc định: heygen/heygen-voice-1-turbo:free
 */

const API_ORIGIN = (import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000').replace(/\/$/, '');
export const TTS_API_BASE = `${API_ORIGIN}/api/v1/tts`;
export const HEYGEN_TTS_MODEL = 'heygen/heygen-voice-1-turbo:free';
export const DEFAULT_HEYGEN_VOICE = 'nadine';
export const PREFERRED_VOICE_STORAGE_KEY = 'senmap_preferred_voice';
export const PREGENERATED_VOICE_IDS = ['nadine', 'noelle', 'bram'];

export const HEYGEN_VOICES = [
  {
    id: 'nadine',
    name: 'Nadine',
    gender: 'female',
    pregenerated: true,
    shortLabelVi: 'Nadine · Nữ truyền cảm',
    shortLabelEn: 'Nadine · Warm Female',
    labelVi: 'Nadine — Nữ truyền cảm (Mặc định)',
    labelEn: 'Nadine — Warm Narrator (Default)',
  },
  {
    id: 'noelle',
    name: 'Noelle',
    gender: 'female',
    pregenerated: true,
    shortLabelVi: 'Noelle · Nữ trong trẻo',
    shortLabelEn: 'Noelle · Clear Female',
    labelVi: 'Noelle — Nữ thanh lịch, trong trẻo',
    labelEn: 'Noelle — Graceful & Clear Female',
  },
  {
    id: 'sabrina',
    name: 'Sabrina',
    gender: 'female',
    pregenerated: false,
    labelVi: 'Sabrina — Nữ tự nhiên, thân thiện',
    labelEn: 'Sabrina — Natural & Friendly Female',
  },
  {
    id: 'meredith',
    name: 'Meredith',
    gender: 'female',
    pregenerated: false,
    labelVi: 'Meredith — Nữ kể chuyện di sản',
    labelEn: 'Meredith — Heritage Storyteller Female',
  },
  {
    id: 'tabitha',
    name: 'Tabitha',
    gender: 'female',
    pregenerated: false,
    labelVi: 'Tabitha — Nữ sống động, hiện đại',
    labelEn: 'Tabitha — Expressive Modern Female',
  },
  {
    id: 'bram',
    name: 'Bram',
    gender: 'male',
    pregenerated: true,
    shortLabelVi: 'Bram · Nam trầm ấm',
    shortLabelEn: 'Bram · Warm Male',
    labelVi: 'Bram — Nam trầm ấm, chững chạc',
    labelEn: 'Bram — Warm Baritone Male',
  },
  {
    id: 'gareth',
    name: 'Gareth',
    gender: 'male',
    pregenerated: false,
    labelVi: 'Gareth — Nam cổ điển, học thuật',
    labelEn: 'Gareth — Classic Historic Male',
  },
  {
    id: 'lucian',
    name: 'Lucian',
    gender: 'male',
    pregenerated: false,
    labelVi: 'Lucian — Nam sâu lắng, truyền cảm',
    labelEn: 'Lucian — Resonant Storyteller Male',
  },
  {
    id: 'weston',
    name: 'Weston',
    gender: 'male',
    pregenerated: false,
    labelVi: 'Weston — Nam rõ ràng, tự tin',
    labelEn: 'Weston — Clear Guide Male',
  },
  {
    id: 'vincent',
    name: 'Vincent',
    gender: 'male',
    pregenerated: false,
    labelVi: 'Vincent — Nam điềm đạm, tự sự',
    labelEn: 'Vincent — Calm Narrative Male',
  },
];

export const PREGENERATED_VOICES = HEYGEN_VOICES.filter((v) => v.pregenerated);
export const ON_DEMAND_HEYGEN_VOICES = HEYGEN_VOICES.filter((v) => !v.pregenerated);

const VALID_VOICE_ID_SET = new Set(HEYGEN_VOICES.map((v) => v.id));

export function getSavedVoice() {
  if (typeof window === 'undefined') return DEFAULT_HEYGEN_VOICE;
  try {
    const saved = (window.localStorage.getItem(PREFERRED_VOICE_STORAGE_KEY) || '')
      .trim()
      .toLowerCase();
    return VALID_VOICE_ID_SET.has(saved) ? saved : DEFAULT_HEYGEN_VOICE;
  } catch {
    return DEFAULT_HEYGEN_VOICE;
  }
}

export function savePreferredVoice(voiceId) {
  const normalized = String(voiceId || DEFAULT_HEYGEN_VOICE).trim().toLowerCase();
  const resolved = VALID_VOICE_ID_SET.has(normalized) ? normalized : DEFAULT_HEYGEN_VOICE;
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.setItem(PREFERRED_VOICE_STORAGE_KEY, resolved);
    } catch {
      // Ignore storage quota or private mode errors
    }
  }
  return resolved;
}

// Bộ nhớ đệm manifest & audio phía trình duyệt để phát tức thì
let manifestPromise = null;
let cachedManifest = null;

export async function loadPregeneratedManifest() {
  if (cachedManifest) return cachedManifest;
  if (!manifestPromise) {
    manifestPromise = fetch('/audio/tts/manifest.json')
      .then((res) => {
        if (!res.ok) throw new Error(`Manifest HTTP ${res.status}`);
        return res.json();
      })
      .then((data) => {
        if (data && typeof data === 'object' && data.entries && typeof data.entries === 'object') {
          cachedManifest = data;
          return data;
        }
        return null;
      })
      .catch(() => {
        manifestPromise = null;
        return null;
      });
  }
  return manifestPromise;
}

export function getPregeneratedAudioEntry(
  manifest,
  { monumentId, voice = DEFAULT_HEYGEN_VOICE, lang = 'vi' } = {}
) {
  if (!manifest || !manifest.entries || monumentId == null) return null;
  const numericId = Number(monumentId);
  if (!Number.isInteger(numericId) || numericId <= 0) return null;

  const resolvedVoice = String(voice || DEFAULT_HEYGEN_VOICE).trim().toLowerCase();
  const normalizedLang = lang === 'en' ? 'en' : 'vi';
  const key = `${resolvedVoice}:${normalizedLang}:${numericId}`;
  const entry = manifest.entries[key];
  if (!entry || !entry.path) return null;

  const parsedDuration = Number(entry.duration);
  const parsedSize = Number(entry.sizeBytes);
  return {
    path: entry.path,
    duration: Number.isFinite(parsedDuration) && parsedDuration > 0 ? parsedDuration : 0,
    sizeBytes: Number.isFinite(parsedSize) && parsedSize > 0 ? parsedSize : 0,
    pregenerated: true,
    voice: resolvedVoice,
    lang: normalizedLang,
  };
}

// Bộ nhớ đệm phía trình duyệt để phát lại tức thì không tốn lượt gọi OpenRouter
const MAX_CLIENT_CACHE = 40;
const audioBlobCache = new Map();

function normalizeSpeechText(text) {
  return String(text || '').replace(/\s+/g, ' ').trim();
}

function getCacheKey(voice, text) {
  return `${(voice || DEFAULT_HEYGEN_VOICE).toLowerCase()}::${text}`;
}

function putClientCache(key, entry) {
  if (audioBlobCache.has(key)) {
    audioBlobCache.delete(key);
  }
  audioBlobCache.set(key, entry);
  while (audioBlobCache.size > MAX_CLIENT_CACHE) {
    const oldestKey = audioBlobCache.keys().next().value;
    const oldestEntry = audioBlobCache.get(oldestKey);
    if (!oldestEntry?.isStaticAsset && oldestEntry?.blobUrl?.startsWith('blob:')) {
      try {
        URL.revokeObjectURL(oldestEntry.blobUrl);
      } catch {
        // Ignore revoke error
      }
    }
    audioBlobCache.delete(oldestKey);
  }
}

/**
 * Ưu tiên trả về MP3 tạo sẵn từ manifest (/audio/tts/...) nếu tồn tại,
 * nếu không sẽ gọi Backend FastAPI (/api/v1/tts/speech) để tổng hợp từ HeyGen Voice 1 Turbo.
 */
export async function synthesizeHeyGenSpeech({
  text,
  voice = DEFAULT_HEYGEN_VOICE,
  lang = 'vi',
  monumentId,
  skipPregenerated = false,
  signal,
}) {
  const normalizedText = normalizeSpeechText(text);
  if (!normalizedText) {
    throw new Error('Empty narration text.');
  }

  const resolvedVoice = (voice || DEFAULT_HEYGEN_VOICE).toLowerCase();
  const normalizedLang = lang === 'en' ? 'en' : 'vi';

  if (!skipPregenerated && monumentId != null) {
    const manifest = await loadPregeneratedManifest();
    if (signal?.aborted) {
      const abortErr = new Error('Aborted');
      abortErr.name = 'AbortError';
      throw abortErr;
    }
    const staticEntry = getPregeneratedAudioEntry(manifest, {
      monumentId,
      voice: resolvedVoice,
      lang: normalizedLang,
    });
    if (staticEntry) {
      return {
        blobUrl: staticEntry.path,
        duration: staticEntry.duration,
        model: manifest.model || HEYGEN_TTS_MODEL,
        voice: resolvedVoice,
        cacheStatus: 'PREGENERATED',
        isStaticAsset: true,
      };
    }
  }

  const cacheKey = getCacheKey(resolvedVoice, normalizedText);
  const cached = audioBlobCache.get(cacheKey);
  if (cached) {
    // Move to most-recently-used position
    audioBlobCache.delete(cacheKey);
    audioBlobCache.set(cacheKey, cached);
    return {
      ...cached,
      cacheStatus: 'CLIENT_HIT',
    };
  }

  const response = await fetch(`${TTS_API_BASE}/speech`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      text: normalizedText,
      voice: resolvedVoice,
      lang: normalizedLang,
    }),
    signal,
  });

  if (!response.ok) {
    let errorDetail = `TTS request failed (${response.status})`;
    try {
      const errJson = await response.json();
      if (errJson?.detail) {
        errorDetail = typeof errJson.detail === 'string'
          ? errJson.detail
          : JSON.stringify(errJson.detail);
      }
    } catch {
      // Ignore JSON parse error
    }
    const err = new Error(errorDetail);
    err.status = response.status;
    throw err;
  }

  const audioBlob = await response.blob();
  if (!audioBlob || audioBlob.size === 0) {
    throw new Error('Backend returned empty audio stream.');
  }

  const blobUrl = URL.createObjectURL(audioBlob);
  const parsedDuration = Number(response.headers.get('X-TTS-Duration') || 0);
  const result = {
    blobUrl,
    duration: Number.isFinite(parsedDuration) && parsedDuration > 0 ? parsedDuration : 0,
    model: response.headers.get('X-TTS-Model') || HEYGEN_TTS_MODEL,
    voice: response.headers.get('X-TTS-Voice') || resolvedVoice,
    cacheStatus: response.headers.get('X-TTS-Cache') || 'MISS',
  };

  putClientCache(cacheKey, result);
  return result;
}

/**
 * Dự phòng bằng Web Speech API của trình duyệt nếu Backend FastAPI chưa bật hoặc bị giới hạn mạng.
 */
export function speakWithBrowserFallback({
  text,
  lang = 'vi',
  rate = 1.0,
  volume = 1.0,
  onEnd,
  onError,
}) {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
    return null;
  }

  const normalizedText = normalizeSpeechText(text);
  if (!normalizedText) return null;

  const synth = window.speechSynthesis;
  synth.cancel();

  const utterance = new SpeechSynthesisUtterance(normalizedText);
  const isEn = lang === 'en';
  utterance.lang = isEn ? 'en-US' : 'vi-VN';
  utterance.rate = rate;
  utterance.volume = volume;

  const voices = synth.getVoices() || [];
  if (voices.length > 0) {
    const prefix = isEn ? 'en' : 'vi';
    const matched = voices.find((v) => v.lang.toLowerCase().startsWith(prefix));
    if (matched) {
      utterance.voice = matched;
    }
  }

  utterance.onend = () => onEnd?.();
  utterance.onerror = (event) => onError?.(event);

  synth.speak(utterance);
  return utterance;
}

export function estimateSpeechDurationSeconds(text) {
  const words = normalizeSpeechText(text).split(/\s+/).filter(Boolean).length;
  if (!words) return 0;
  // Trung bình khoảng 145 từ/phút (~2.4 từ/giây)
  return Math.max(5, Math.round(words / 2.4));
}
