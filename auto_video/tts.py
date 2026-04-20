import re
import subprocess
from pathlib import Path
from typing import List, Optional, Tuple

import requests

from .constants import TTS_MAX_ATEMPO, TTS_MIN_SLOT_SECONDS
from .io_utils import run_cmd


def sanitize_subtitle_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def clip_audio_duration_seconds(audio_path: Path) -> float:
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {audio_path}: {result.stderr.strip()}")
    raw = result.stdout.strip()
    try:
        return float(raw)
    except ValueError as e:
        raise RuntimeError(f"Invalid duration from ffprobe for {audio_path}: {raw}") from e


def fit_clip_to_slot(input_wav: Path, output_wav: Path, slot_seconds: float) -> None:
    slot = max(slot_seconds, TTS_MIN_SLOT_SECONDS)
    duration = clip_audio_duration_seconds(input_wav)

    if duration <= 0:
        create_silence_wav(slot, output_wav)
        return

    ratio = duration / slot
    if ratio <= 1.0:
        # Không cần dùng apad bù khoảng trống vì bộ trộn Numpy tự động hiểu khoảng tĩnh.
        # Giữ nguyên tốc độ giọng đọc hoàn toàn tự nhiên (1.0x).
        import shutil
        shutil.copy2(input_wav, output_wav)
        return

    tempo = min(ratio, TTS_MAX_ATEMPO)
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_wav),
            "-af",
            f"atempo={tempo:.4f}",
            str(output_wav),
        ],
        "Apply speedup for TTS clip",
    )

    fitted_duration = clip_audio_duration_seconds(output_wav)
    if fitted_duration > slot + 0.01:
        trimmed_path = output_wav.with_name(f"{output_wav.stem}_trim.wav")
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(output_wav),
                "-t",
                f"{slot:.3f}",
                str(trimmed_path),
            ],
            "Trim TTS clip to subtitle slot",
        )
        import shutil
        shutil.move(trimmed_path, output_wav)

    fitted_duration = clip_audio_duration_seconds(output_wav)
    if fitted_duration < slot - 0.01:
        padded_path = output_wav.with_name(f"{output_wav.stem}_pad.wav")
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(output_wav),
                "-af",
                "apad",
                "-t",
                f"{slot:.3f}",
                str(padded_path),
            ],
            "Pad TTS clip to subtitle slot",
        )
        import shutil
        shutil.move(padded_path, output_wav)


def delay_clip(input_wav: Path, output_wav: Path, start_seconds: float) -> None:
    ms = max(0, int(round(start_seconds * 1000)))
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_wav),
            "-af",
            f"adelay={ms}|{ms}",
            str(output_wav),
        ],
        "Delay TTS clip to subtitle timestamp",
    )


def create_silence_wav(duration_seconds: float, output_path: Path) -> None:
    dur = max(duration_seconds, TTS_MIN_SLOT_SECONDS)
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=stereo",
            "-t",
            f"{dur:.3f}",
            str(output_path),
        ],
        "Create silence segment",
    )


import base64

def synthesize_google_tts(
    *,
    text: str,
    api_key: str,
    voice_name: str,
    speed: float,
    output_audio: Path,
) -> None:
    url = f"https://texttospeech.googleapis.com/v1/text:synthesize?key={api_key}"
    headers = {"Content-Type": "application/json"}
    
    # Mặc định lấy language code từ prefix của voice_name (vd: "vi-VN" từ "vi-VN-Standard-A")
    language_code = "-".join(voice_name.split("-")[:2]) if "-" in voice_name else "vi-VN"
    
    payload = {
        "input": {"text": text},
        "voice": {"languageCode": language_code, "name": voice_name},
        "audioConfig": {
            "audioEncoding": "MP3",
            "speakingRate": speed
        }
    }
    
    response = requests.post(url, headers=headers, json=payload, timeout=90)
    if response.status_code >= 300:
        raise RuntimeError(f"Google TTS error {response.status_code}: {response.text}")
        
    data = response.json()
    audio_content = data.get("audioContent", "")
    if not audio_content:
        raise RuntimeError("Google TTS returned empty audioContent")
        
    output_audio.write_bytes(base64.b64decode(audio_content))


def normalize_tts_clip(input_audio: Path, output_wav: Path) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_audio),
            "-ac",
            "2",
            "-ar",
            "44100",
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ],
        "Normalize TTS clip",
    )


import wave
import numpy as np

def merge_tts_segments(delayed_segments: List[Path], fallback_duration: float, out_path: Path) -> None:
    if not delayed_segments:
        create_silence_wav(fallback_duration, out_path)
        return

    if len(delayed_segments) == 1:
        out_path.write_bytes(delayed_segments[0].read_bytes())
        return

    try:
        # Sử dụng numpy để overlay các đoạn wav chồng lên nhau thay vì ffmpeg amix
        sr = 44100
        channels = 2
        
        # Tìm buffer size lớn nhất (file dài nhất)
        max_frames = 0
        waves_data = []
        for seg in delayed_segments:
            with wave.open(str(seg), "rb") as w:
                if w.getframerate() != sr or w.getnchannels() != channels:
                    continue # Bỏ qua nếu không đúng định dạng (stereo, 44100Hz)
                frames = w.getnframes()
                data = np.frombuffer(w.readframes(frames), dtype=np.int16)
                waves_data.append(data)
                if len(data) > max_frames:
                    max_frames = len(data)
                    
        if not waves_data:
            create_silence_wav(fallback_duration, out_path)
            return

        # Tạo một mảng timeline trống
        timeline = np.zeros(max_frames, dtype=np.int32)
        
        for data in waves_data:
            timeline[:len(data)] += data
            
        # Chống tràn (clipping)
        timeline = np.clip(timeline, -32768, 32767).astype(np.int16)
        
        with wave.open(str(out_path), "wb") as w:
            w.setnchannels(channels)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(timeline.tobytes())
            
        print("[INFO] Timeline merged successfully using Numpy")
    except Exception as e:
        print(f"[WARN] Numpy merge failed, fallback to FFMPEG amix: {e}")
        # Fallback lại lệnh cũ nếu có vấn đề
        cmd: List[str] = ["ffmpeg", "-y"]
        for seg in delayed_segments:
            cmd.extend(["-i", str(seg)])

        amix_inputs = "".join([f"[{idx}:a]" for idx in range(len(delayed_segments))])
        filter_complex = f"{amix_inputs}amix=inputs={len(delayed_segments)}:normalize=0[aout]"
        cmd.extend([
            "-filter_complex",
            filter_complex,
            "-map",
            "[aout]",
            "-ac",
            "2",
            "-ar",
            "44100",
            "-c:a",
            "pcm_s16le",
            str(out_path),
        ])
        run_cmd(cmd, "Merge delayed TTS segments into timeline")


def build_tts_timeline_with_google(
    *,
    segments: List[Tuple[float, float, str]],
    workdir: Path,
    api_key: str,
    voice_name: str,
    speed: float,
    chunk_size: int,
) -> Tuple[Path, List[Tuple[float, float, str]]]:
    tts_dir = workdir / "tts"
    tts_dir.mkdir(parents=True, exist_ok=True)

    aligned_segments: List[Tuple[float, float, str]] = []
    delayed_segments: List[Path] = []
    chunk = max(1, chunk_size)
    chunks_with_text = 0
    successful_tts_chunks = 0

    for chunk_start in range(0, len(segments), chunk):
        chunk_segments = segments[chunk_start: chunk_start + chunk]
        if not chunk_segments:
            continue

        first_start = chunk_segments[0][0]
        last_end = chunk_segments[-1][1]
        chunk_slot = max(last_end - first_start, TTS_MIN_SLOT_SECONDS)
        chunk_idx = (chunk_start // chunk) + 1

        fitted_path = tts_dir / f"chunk_{chunk_idx:04d}_fit.wav"
        delayed_path = tts_dir / f"chunk_{chunk_idx:04d}_delay.wav"

        texts = [sanitize_subtitle_text(t) for _, _, t in chunk_segments]
        chunk_text = " ".join([t for t in texts if t]).strip()

        if not chunk_text:
            create_silence_wav(chunk_slot, fitted_path)
            delay_clip(fitted_path, delayed_path, first_start)
            delayed_segments.append(delayed_path)
            aligned_segments.extend(chunk_segments)
            continue

        chunks_with_text += 1

        raw_download = tts_dir / f"chunk_{chunk_idx:04d}.mp3"
        normalized_path = tts_dir / f"chunk_{chunk_idx:04d}_norm.wav"

        try:
            synthesize_google_tts(
                text=chunk_text,
                api_key=api_key,
                voice_name=voice_name,
                speed=speed,
                output_audio=raw_download,
            )
            normalize_tts_clip(raw_download, normalized_path)
            fit_clip_to_slot(normalized_path, fitted_path, chunk_slot)
            successful_tts_chunks += 1
        except Exception as e:
            print(f"[WARN] TTS failed at chunk {chunk_idx}, fallback to silence: {e}")
            create_silence_wav(chunk_slot, fitted_path)

        delay_clip(fitted_path, delayed_path, first_start)
        delayed_segments.append(delayed_path)
        
        aligned_segments.extend(chunk_segments)

    if chunks_with_text > 0 and successful_tts_chunks == 0:
        raise RuntimeError("Google TTS failed for all subtitle chunks. Check GOOGLE_TTS_API_KEY, voice name, or limit.")

    print(f"[INFO] TTS chunks success: {successful_tts_chunks}/{chunks_with_text}")

    total_duration = max((end for _, end, _ in segments), default=1.0)
    timeline = workdir / "tts_timeline.wav"
    merge_tts_segments(delayed_segments, fallback_duration=total_duration, out_path=timeline)
    return timeline, aligned_segments
