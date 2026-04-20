import importlib.util
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from .constants import BG_MUSIC_GAIN, VOICE_GAIN
from .io_utils import ensure_tool, find_first, run_cmd
from .subtitle import _format_subtitle_text


def _build_demucs_cmd(audio_wav: Path, demucs_out: Path) -> list[str]:
    if importlib.util.find_spec("demucs") is not None:
        return [
            sys.executable,
            "-m",
            "demucs.separate",
            "--two-stems",
            "vocals",
            "-n",
            "htdemucs",
            "-o",
            str(demucs_out),
            str(audio_wav),
        ]

    demucs_bin = shutil.which("demucs")
    if demucs_bin:
        return [
            demucs_bin,
            "--two-stems",
            "vocals",
            "-n",
            "htdemucs",
            "-o",
            str(demucs_out),
            str(audio_wav),
        ]

    raise RuntimeError(
        "Demucs chưa được cài trong môi trường hiện tại. Cài bằng: pip install demucs. "
        "Nếu muốn bỏ bước tách giọng, bật --skip-demucs."
    )


def run_demucs_separation(audio_wav: Path, demucs_out: Path) -> Path:
    run_cmd(
        _build_demucs_cmd(audio_wav=audio_wav, demucs_out=demucs_out),
        "Remove vocals with Demucs (balanced)",
    )

    found_no_vocals = find_first("**/no_vocals.wav", demucs_out)
    if found_no_vocals is None:
        raise RuntimeError("Demucs finished but no_vocals.wav was not found")

    return found_no_vocals


def mix_audio_tracks(background_audio: Path, tts_audio: Path, output_audio: Path) -> None:
    filter_complex = (
        f"[0:a]volume={BG_MUSIC_GAIN}[bg];"
        f"[1:a]volume={VOICE_GAIN},asplit=2[voice_sc][voice_mix];"
        "[bg][voice_sc]sidechaincompress=threshold=0.04:ratio=8:attack=20:release=250[ducked];"
        "[ducked][voice_mix]amix=inputs=2:weights=1 1:normalize=0[out]"
    )
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(background_audio),
            "-i",
            str(tts_audio),
            "-filter_complex",
            filter_complex,
            "-map",
            "[out]",
            "-ac",
            "2",
            "-ar",
            "44100",
            "-c:a",
            "pcm_s16le",
            str(output_audio),
        ],
        "Mix no-vocals background with TTS voice",
    )


def _escape_drawtext_text(text: str) -> str:
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    escaped = normalized.replace("\\", "\\\\")
    escaped = escaped.replace("'", "\\'")
    escaped = escaped.replace(":", "\\:")
    escaped = escaped.replace("%", "\\%")
    escaped = escaped.replace(",", "\\,")
    escaped = escaped.replace("[", "\\[").replace("]", "\\]")
    return escaped.replace("\n", "\\n")


def _find_montserrat_fontfile() -> Optional[str]:
    candidates = [
        Path("/System/Library/Fonts/Supplemental/Montserrat-Regular.ttf"),
        Path("/Library/Fonts/Montserrat-Regular.ttf"),
        Path.home() / "Library/Fonts/Montserrat-Regular.ttf",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return None


def _build_card_overlay_filter(
    subtitle_segments: list[tuple[float, float, str]],
    *,
    font_size: int = 19,
    bottom_margin: int = 30,
) -> str:
    filters: list[str] = []
    montserrat_fontfile = _find_montserrat_fontfile()
    for start, end, text in subtitle_segments:
        start_s = max(0.0, float(start))
        end_s = max(start_s + 0.08, float(end))
        rendered_text = _format_subtitle_text(text).strip()
        if not rendered_text:
            continue
        safe_text = _escape_drawtext_text(rendered_text)
        enable_expr = f"between(t,{start_s:.3f},{end_s:.3f})"
        if montserrat_fontfile:
            font_expr = f"fontfile='{_escape_drawtext_text(montserrat_fontfile)}':"
        else:
            font_expr = "font='Arial':"
        box_border = max(8, int(font_size * 0.55))
        bottom_y = max(12, bottom_margin - 4)
        filters.append(
            "drawtext="
            f"{font_expr}"
            f"text='{safe_text}':"
            "fontcolor=black:"
            f"fontsize={font_size}:"
            "line_spacing=3:"
            "box=1:"
            "boxcolor=0xFFE600@0.95:"
            f"boxborderw={box_border}:"
            "x=(w-text_w)/2:"
            f"y=h-{bottom_y}-text_h:"
            f"enable='{enable_expr}'"
        )
    return ",".join(filters)


def _probe_video_metadata(video_path: Path) -> dict[str, float]:
    ensure_tool("ffprobe")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=width,height,r_frame_rate,duration:format=duration",
        "-of",
        "json",
        str(video_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {proc.stderr.strip() or proc.stdout.strip()}")
    payload = json.loads(proc.stdout or "{}")
    streams = payload.get("streams") or []
    if not streams:
        raise RuntimeError("ffprobe returned no video stream")
    stream = streams[0]
    width = int(stream.get("width") or 0)
    height = int(stream.get("height") or 0)
    if width <= 0 or height <= 0:
        raise RuntimeError("Invalid video dimensions from ffprobe")
    fps_raw = str(stream.get("r_frame_rate") or "30/1")
    try:
        num, den = fps_raw.split("/")
        fps = float(num) / max(float(den), 1.0)
    except Exception:
        fps = 30.0
    format_duration = float((payload.get("format") or {}).get("duration") or 0.0)
    duration = float(stream.get("duration") or format_duration or 0.0)
    if duration <= 0:
        raise RuntimeError("Invalid video duration from ffprobe")
    duration_frames = max(1, int(math.ceil(duration * fps)))
    return {
        "width": float(width),
        "height": float(height),
        "fps": fps,
        "duration_frames": float(duration_frames),
    }


def _resolve_remotion_bin(remotion_project_dir: Path) -> Path:
    candidates = [
        remotion_project_dir / "node_modules" / ".bin" / "remotion",
        remotion_project_dir / "node_modules" / "@remotion" / "cli" / "dist" / "index.js",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    raise RuntimeError(
        "Remotion CLI not found. Run: cd remotion_subtitles && npm install"
    )


def _render_subtitles_with_remotion(
    *,
    no_vocals_video: Path,
    final_subbed: Path,
    subtitle_segments: list[tuple[float, float, str]],
    remotion_project_dir: Path,
) -> None:
    ensure_tool("node")
    project_dir = remotion_project_dir.expanduser().resolve()
    if not project_dir.exists():
        raise RuntimeError(f"Remotion project dir not found: {project_dir}")

    remotion_bin = _resolve_remotion_bin(project_dir)
    entry_file = project_dir / "src" / "index.ts"
    if not entry_file.exists():
        raise RuntimeError(f"Missing Remotion entry file: {entry_file}")

    metadata = _probe_video_metadata(no_vocals_video)
    normalized_segments = []
    for start, end, text in subtitle_segments:
        rendered = _format_subtitle_text(text).strip()
        if not rendered:
            continue
        start_s = max(0.0, float(start))
        end_s = max(start_s + 0.08, float(end))
        normalized_segments.append(
            {
                "startSec": start_s,
                "endSec": end_s,
                "text": rendered,
            }
        )

    if not normalized_segments:
        raise RuntimeError("No subtitle segments for Remotion render")

    props = {
        "videoPath": no_vocals_video.name,
        "width": int(metadata["width"]),
        "height": int(metadata["height"]),
        "fps": metadata["fps"],
        "durationInFrames": int(metadata["duration_frames"]),
        "segments": normalized_segments,
        "style": {
            "fontFamily": "Montserrat, Arial, sans-serif",
            "fontSize": 52,
            "lineHeight": 1.24,
            "bottomMargin": int(max(42, metadata["height"] * 0.22)),
            "cardBg": "#FFE600",
            "textColor": "#000000",
            "cardOpacity": 1.0,
            "paddingX": 48,
            "paddingY": 18,
            "borderRadius": 24,
        },
    }

    if remotion_bin.name == "index.js":
        remotion_cmd = ["node", str(remotion_bin)]
    else:
        remotion_cmd = [str(remotion_bin)]

    run_cmd(
        remotion_cmd
        + [
            "render",
            str(entry_file),
            "SubtitleBurnComposition",
            str(final_subbed),
            "--public-dir",
            str(no_vocals_video.parent),
            "--props",
            json.dumps(props, ensure_ascii=False),
            "--codec",
            "h264",
            "--audio-codec",
            "aac",
            "--pixel-format",
            "yuv420p",
        ],
        "Burn subtitles with Remotion",
    )


def _mux_soft_subtitles(no_vocals_video: Path, subtitles_final_srt: Path, final_subbed: Path) -> None:
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(no_vocals_video),
            "-i",
            str(subtitles_final_srt),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-map",
            "1:0",
            "-c:v",
            "copy",
            "-c:a",
            "copy",
            "-c:s",
            "mov_text",
            str(final_subbed),
        ],
        "Mux subtitles as soft-sub track (fallback)",
    )


def burn_or_mux_subtitles(
    no_vocals_video: Path,
    subtitles_final_srt: Path,
    final_subbed: Path,
    subtitle_segments: list[tuple[float, float, str]] | None = None,
    *,
    subtitle_renderer: str = "remotion",
    subtitle_fallback: str = "ffmpeg_soft",
    remotion_project_dir: Path | None = None,
) -> str:
    renderer = (subtitle_renderer or "remotion").strip().lower()
    fallback_mode = (subtitle_fallback or "ffmpeg_soft").strip().lower()

    def _try_ffmpeg_hard_sub() -> bool:
        if not subtitle_segments:
            return False
        subtitle_filter = _build_card_overlay_filter(subtitle_segments)
        if not subtitle_filter:
            return False
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(no_vocals_video),
                "-vf",
                subtitle_filter,
                "-c:a",
                "copy",
                str(final_subbed),
            ],
            "Burn subtitles with drawbox/drawtext",
        )
        return True

    if subtitle_segments and renderer == "remotion":
        project_dir = remotion_project_dir or Path("remotion_subtitles")
        try:
            _render_subtitles_with_remotion(
                no_vocals_video=no_vocals_video,
                final_subbed=final_subbed,
                subtitle_segments=subtitle_segments,
                remotion_project_dir=project_dir,
            )
            return "hard"
        except RuntimeError as e:
            print(f"[WARN] Remotion hard-sub failed: {e}")
            if fallback_mode == "soft_only":
                _mux_soft_subtitles(
                    no_vocals_video=no_vocals_video,
                    subtitles_final_srt=subtitles_final_srt,
                    final_subbed=final_subbed,
                )
                return "soft"
            try:
                if _try_ffmpeg_hard_sub():
                    print("[INFO] Fallback to ffmpeg hard-sub succeeded")
                    return "hard"
            except RuntimeError as ffmpeg_error:
                print(f"[WARN] Fallback ffmpeg hard-sub failed: {ffmpeg_error}")

    if subtitle_segments and renderer == "ffmpeg":
        try:
            if _try_ffmpeg_hard_sub():
                return "hard"
        except RuntimeError as e:
            print(f"[WARN] ffmpeg hard-sub failed: {e}")

    _mux_soft_subtitles(no_vocals_video=no_vocals_video, subtitles_final_srt=subtitles_final_srt, final_subbed=final_subbed)
    return "soft"
