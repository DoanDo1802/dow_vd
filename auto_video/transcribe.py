import json
from pathlib import Path
from typing import Any, Dict, List, Tuple

import requests

from .constants import DEEPGRAM_LISTEN_URL
from .subtitle import write_srt


def fallback_segments_from_words(words: List[Dict[str, Any]], max_words: int = 5) -> List[Tuple[float, float, str]]:
    segments: List[Tuple[float, float, str]] = []
    if not words:
        return segments

    chunk_words: List[str] = []
    chunk_start = float(words[0].get("start", 0.0))
    chunk_end = chunk_start

    for w in words:
        word = str(w.get("punctuated_word") or w.get("word") or "").strip()
        if not word:
            continue

        start = float(w.get("start", chunk_end))
        end = float(w.get("end", start))

        if not chunk_words:
            chunk_start = start

        chunk_words.append(word)
        chunk_end = end

        if len(chunk_words) >= max_words or word.endswith((".", "!", "?")):
            segments.append((chunk_start, chunk_end, " ".join(chunk_words)))
            chunk_words = []

    if chunk_words:
        segments.append((chunk_start, chunk_end, " ".join(chunk_words)))

    return segments


def _extract_segments_from_deepgram(
    data: Dict[str, Any],
    max_words_per_segment: int,
) -> List[Tuple[float, float, str]]:
    results = data.get("results", {})
    segments: List[Tuple[float, float, str]] = []

    words = (
        results.get("channels", [{}])[0]
        .get("alternatives", [{}])[0]
        .get("words", [])
    )

    if isinstance(words, list) and words:
        segments = fallback_segments_from_words(words, max_words=max(1, max_words_per_segment))

    if not segments:
        utterances = results.get("utterances") or []
        if isinstance(utterances, list):
            for u in utterances:
                if not isinstance(u, dict):
                    continue
                text = str(u.get("transcript") or "").strip()
                start = float(u.get("start", 0.0))
                end = float(u.get("end", start + 0.1))
                if text:
                    segments.append((start, max(end, start + 0.1), text))

    if not segments:
        paragraphs = (
            results.get("channels", [{}])[0]
            .get("alternatives", [{}])[0]
            .get("paragraphs", {})
            .get("paragraphs", [])
        )
        if isinstance(paragraphs, list):
            for p in paragraphs:
                if not isinstance(p, dict):
                    continue
                text = str(p.get("sentences", [{}])[0].get("text") if p.get("sentences") else p.get("transcript") or "").strip()
                start = float(p.get("start", 0.0))
                end = float(p.get("end", start + 0.1))
                if text:
                    segments.append((start, max(end, start + 0.1), text))

    if not segments:
        transcript_text = str(
            results.get("channels", [{}])[0]
            .get("alternatives", [{}])[0]
            .get("transcript", "")
        ).strip()
        duration = float(data.get("metadata", {}).get("duration", 0.0) or 0.0)
        if transcript_text:
            end = max(duration, 0.1)
            segments.append((0.0, end, transcript_text))

    return segments


def _call_deepgram(
    *,
    audio_wav: Path,
    api_key: str,
    language: str,
    detect_language: bool,
) -> Dict[str, Any]:
    params = {
        "model": "nova-3",
        "smart_format": "true",
        "punctuate": "true",
        "utterances": "true",
        "paragraphs": "true",
    }
    if detect_language:
        params["detect_language"] = "true"
    else:
        params["language"] = language

    headers = {
        "Authorization": f"Token {api_key}",
        "Content-Type": "audio/wav",
    }

    with audio_wav.open("rb") as f:
        response = requests.post(DEEPGRAM_LISTEN_URL, params=params, headers=headers, data=f, timeout=600)

    if response.status_code >= 300:
        raise RuntimeError(f"Deepgram API error {response.status_code}: {response.text}")

    return response.json()


def deepgram_transcribe_to_srt(
    audio_wav: Path,
    api_key: str,
    language: str,
    transcript_json_path: Path,
    srt_path: Path,
    max_words_per_segment: int = 5,
) -> List[Tuple[float, float, str]]:
    print("\n[STEP] Transcribing with Deepgram API")
    data = _call_deepgram(audio_wav=audio_wav, api_key=api_key, language=language, detect_language=False)
    segments = _extract_segments_from_deepgram(data, max_words_per_segment=max_words_per_segment)

    if not segments:
        print("[WARN] Empty transcript with fixed language, retrying with auto language detection...")
        data = _call_deepgram(audio_wav=audio_wav, api_key=api_key, language=language, detect_language=True)
        segments = _extract_segments_from_deepgram(data, max_words_per_segment=max_words_per_segment)

    transcript_json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    if not segments:
        raise RuntimeError(
            "Deepgram trả về transcript rỗng cả khi auto-detect language. "
            "Audio có thể không có giọng nói rõ ràng hoặc nhạc/tiếng ồn quá lớn. "
            f"Kiểm tra file: {transcript_json_path}"
        )

    write_srt(segments, srt_path)
    return segments
