import datetime as dt
import os
import re
import shutil
from pathlib import Path
from typing import Dict, Optional
from urllib.request import Request, urlopen

from .constants import (
    REMOTION_PROJECT_DIR_DEFAULT,
    SOFTSUB_DEFAULT,
    SUBTITLE_FALLBACK_DEFAULT,
    SUBTITLE_RENDERER_DEFAULT,
    TTS_DEFAULT_PROFILE,
    TTS_TRANSCRIBE_MAX_WORDS_BALANCED,
    TTS_TRANSCRIBE_MAX_WORDS_NATURAL,
    TTS_TRANSCRIBE_MAX_WORDS_STRICT_SYNC,
)
from .io_utils import ensure_tool, find_first, run_cmd
from .media import burn_or_mux_subtitles, mix_audio_tracks, run_demucs_separation
from .subtitle import rebalance_subtitle_segments, write_srt
from .transcribe import deepgram_transcribe_to_srt
from .translate import translate_segments_with_llm
from .tts import build_tts_timeline_with_google


def process_video(
    *,
    url: Optional[str] = None,
    input_video_path: Optional[str] = None,
    outdir: Optional[str] = None,
    language: str = "vi",
    deepgram_api_key: Optional[str] = None,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    translate_to_vi: bool = False,
    llm_base_url: Optional[str] = None,
    llm_api_key: Optional[str] = None,
    llm_model: Optional[str] = None,
    keep_temp: bool = False,
    skip_demucs: bool = False,
    use_google_tts: bool = False,
    google_voice_name: str = "vi-VN-Neural2-A",
    tts_speed: float = 1.0,
    tts_chunk_size: Optional[int] = None,
    tts_profile: str = TTS_DEFAULT_PROFILE,
    force_soft_sub: bool = SOFTSUB_DEFAULT,
    subtitle_renderer: str = SUBTITLE_RENDERER_DEFAULT,
    subtitle_fallback: str = SUBTITLE_FALLBACK_DEFAULT,
    remotion_project_dir: str = REMOTION_PROJECT_DIR_DEFAULT,
) -> Dict[str, str]:
    if bool(url) == bool(input_video_path):
        raise RuntimeError("Provide exactly one source: url or input_video_path")

    ensure_tool("ffmpeg")
    if url:
        ensure_tool("yt-dlp")

    api_key = deepgram_api_key or os.getenv("DEEPGRAM_API_KEY")
    if not api_key:
        raise RuntimeError("Missing Deepgram API key. Use --deepgram-api-key or DEEPGRAM_API_KEY env var.")

    resolved_llm_base_url = llm_base_url or os.getenv("LLM_BASE_URL")
    resolved_llm_api_key = llm_api_key or os.getenv("LLM_API_KEY") or os.getenv("LM_API_KEY")
    resolved_llm_model = llm_model or os.getenv("LLM_MODEL")

    if translate_to_vi:
        if not resolved_llm_base_url:
            raise RuntimeError("Missing LLM base URL. Use --llm-base-url or LLM_BASE_URL env var.")
        if not resolved_llm_api_key:
            raise RuntimeError("Missing LLM API key. Use --llm-api-key or LLM_API_KEY env var.")
        if not resolved_llm_model:
            raise RuntimeError("Missing LLM model. Use --llm-model or LLM_MODEL env var.")

    google_tts_api_key = os.getenv("GOOGLE_TTS_API_KEY")
    if use_google_tts and not google_tts_api_key:
        raise RuntimeError("Missing GOOGLE_TTS_API_KEY env var while Google TTS is enabled.")

    profile_name = (tts_profile or TTS_DEFAULT_PROFILE).strip().lower()
    profile_map = {
        "strict_sync": {"chunk_size": 1, "max_words": TTS_TRANSCRIBE_MAX_WORDS_STRICT_SYNC},
        "balanced": {"chunk_size": 2, "max_words": TTS_TRANSCRIBE_MAX_WORDS_BALANCED},
        "natural": {"chunk_size": 3, "max_words": TTS_TRANSCRIBE_MAX_WORDS_NATURAL},
    }
    if profile_name not in profile_map:
        allowed = ", ".join(profile_map.keys())
        raise RuntimeError(f"tts_profile must be one of: {allowed}")

    resolved_tts_chunk_size = tts_chunk_size if tts_chunk_size is not None else profile_map[profile_name]["chunk_size"]
    transcribe_max_words = profile_map[profile_name]["max_words"]

    if use_google_tts and not (0.75 <= tts_speed <= 1.25):
        raise RuntimeError("tts_speed must be between 0.75 and 1.25")
    if use_google_tts and resolved_tts_chunk_size < 1:
        raise RuntimeError("tts_chunk_size must be >= 1")
    if use_google_tts and resolved_tts_chunk_size > 20:
        raise RuntimeError("tts_chunk_size should be <= 20")

    timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = Path(outdir) if outdir else Path("runs") / timestamp
    output_dir.mkdir(parents=True, exist_ok=True)

    workdir = output_dir / "work"
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    input_video: Path

    def resolve_douyin_url(raw_url: str) -> str:
        if "v.douyin.com" not in raw_url:
            return raw_url
        req = Request(
            raw_url,
            headers={
                "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
                "Referer": "https://www.douyin.com/",
            },
        )
        with urlopen(req, timeout=20) as resp:
            final_url = resp.geturl() or raw_url

        match = re.search(r"/video/(\d+)", final_url)
        if not match:
            return final_url
        return f"https://www.douyin.com/video/{match.group(1)}"

    if url:
        resolved_url = resolve_douyin_url(url)
        download_template = str(workdir / "input.%(ext)s")

        base_cmd = ["yt-dlp", "-o", download_template]
        if cookies_file:
            base_cmd.extend(["--cookies", cookies_file])
        elif cookies_from_browser:
            base_cmd.extend(["--cookies-from-browser", cookies_from_browser])

        is_douyin = "douyin.com" in resolved_url or "v.douyin.com" in resolved_url

        download_attempts = []
        if is_douyin:
            common = [
                "--add-header",
                "Referer:https://www.douyin.com/",
                "--add-header",
                "Origin:https://www.douyin.com",
                "--extractor-retries",
                "3",
            ]
            mobile_ua = [
                "--user-agent",
                "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
            ]
            paced = [
                "--sleep-requests",
                "1",
                "--sleep-interval",
                "1",
                "--max-sleep-interval",
                "2",
            ]
            download_attempts = [
                base_cmd + common + [resolved_url],
                base_cmd + common + mobile_ua + [resolved_url],
                base_cmd + common + mobile_ua + paced + [resolved_url],
            ]
        else:
            download_attempts = [base_cmd + [resolved_url]]

        download_error: Optional[RuntimeError] = None
        for idx, cmd in enumerate(download_attempts, start=1):
            try:
                run_cmd(cmd, f"Download video (attempt {idx}/{len(download_attempts)})")
                download_error = None
                break
            except RuntimeError as e:
                download_error = e
                if idx < len(download_attempts):
                    print("[WARN] Download attempt failed, trying next strategy...")

        if download_error is not None:
            msg = str(download_error)
            if "Fresh cookies" in msg or "yt-dlp" in msg:
                raise RuntimeError(
                    "Download failed after multiple strategies. Douyin still rejects current cookies/session. "
                    "Refresh cookies.txt from the same browser session that can open the target video, then retry."
                ) from download_error
            raise download_error

        downloaded = find_first("input.*", workdir)
        if downloaded is None:
            raise RuntimeError("Download finished but input video not found")
        input_video = downloaded
    else:
        src = Path(input_video_path).expanduser().resolve()
        if not src.exists():
            raise RuntimeError(f"Input video not found: {src}")
        input_video = workdir / src.name
        shutil.copy2(src, input_video)

    audio_wav = workdir / "audio.wav"
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_video),
            "-vn",
            "-ac",
            "2",
            "-ar",
            "44100",
            str(audio_wav),
        ],
        "Extract audio track",
    )

    no_vocals: Path = audio_wav
    if not skip_demucs:
        demucs_out = workdir / "demucs_out"
        demucs_out.mkdir(parents=True, exist_ok=True)
        no_vocals = run_demucs_separation(audio_wav=audio_wav, demucs_out=demucs_out)

    transcript_json = output_dir / "deepgram_transcript.json"
    subtitles_srt = output_dir / "subtitles.srt"
    segments = deepgram_transcribe_to_srt(
        audio_wav=audio_wav,
        api_key=api_key,
        language=language,
        transcript_json_path=transcript_json,
        srt_path=subtitles_srt,
        max_words_per_segment=transcribe_max_words,
    )
    segments = rebalance_subtitle_segments(segments)
    write_srt(segments, subtitles_srt)

    tts_segments = segments
    final_subtitle_segments = segments
    subtitles_final_srt = subtitles_srt
    subtitles_vi_srt = output_dir / "subtitles.vi.srt"
    if translate_to_vi:
        print("\n[STEP] Translating subtitles to Vietnamese with local LLM")
        vi_segments = translate_segments_with_llm(
            segments=segments,
            base_url=resolved_llm_base_url,
            api_key=resolved_llm_api_key,
            model=resolved_llm_model,
        )
        vi_segments = rebalance_subtitle_segments(vi_segments)
        write_srt(vi_segments, subtitles_vi_srt)
        subtitles_final_srt = subtitles_vi_srt
        tts_segments = vi_segments
        final_subtitle_segments = vi_segments
        print(f"[INFO] Vietnamese subtitles: {subtitles_vi_srt}")

    render_audio = no_vocals
    tts_timeline_audio: Optional[Path] = None
    mixed_audio: Optional[Path] = None

    if use_google_tts and google_tts_api_key:
        from .tts import build_tts_timeline_with_google
        tts_timeline_audio, aligned_segments = build_tts_timeline_with_google(
            segments=tts_segments,
            workdir=workdir,
            api_key=google_tts_api_key,
            voice_name=google_voice_name,
            speed=tts_speed,
            chunk_size=resolved_tts_chunk_size,
        )
        print(f"[INFO] TTS profile: {profile_name}")
        print(f"[INFO] Google TTS chunk size: {resolved_tts_chunk_size}")
        print(f"[INFO] ASR max words per segment: {transcribe_max_words}")
        
        # Cập nhật lại phụ đề (Vi) bằng các mốc thời gian đã đồng bộ chuẩn với thời lượng âm thanh!
        synced_srt = output_dir / "subtitles.vi.synced.srt"
        write_srt(aligned_segments, synced_srt)
        subtitles_final_srt = synced_srt
        final_subtitle_segments = aligned_segments
        
        mixed_audio = output_dir / "mixed_audio.wav"
        mix_audio_tracks(background_audio=no_vocals, tts_audio=tts_timeline_audio, output_audio=mixed_audio)
        render_audio = mixed_audio

    rendered_video = output_dir / "video_rendered.mp4"
    run_cmd(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(input_video),
            "-i",
            str(render_audio),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-shortest",
            str(rendered_video),
        ],
        "Create video with rendered audio",
    )

    final_subbed = output_dir / "final_subbed.mp4"
    subtitle_mode = "soft" if force_soft_sub else burn_or_mux_subtitles(
        no_vocals_video=rendered_video,
        subtitles_final_srt=subtitles_final_srt,
        final_subbed=final_subbed,
        subtitle_segments=final_subtitle_segments,
        subtitle_renderer=subtitle_renderer,
        subtitle_fallback=subtitle_fallback,
        remotion_project_dir=Path(remotion_project_dir),
    )
    if not force_soft_sub:
        print(f"[INFO] Subtitle renderer mode: {subtitle_mode} (requested={subtitle_renderer})")

    if force_soft_sub:
        run_cmd(
            [
                "ffmpeg",
                "-y",
                "-i",
                str(rendered_video),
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
            "Mux subtitles as soft-sub track",
        )

    if subtitle_mode == "soft":
        print("[INFO] Subtitle output is soft-sub track")

    if not keep_temp:
        shutil.rmtree(workdir, ignore_errors=True)

    result: Dict[str, str] = {
        "outdir": str(output_dir),
        "transcript_json": str(transcript_json),
        "subtitles_srt": str(subtitles_final_srt),
        "no_vocals_video": str(rendered_video),
        "final_video": str(final_subbed),
    }

    if tts_timeline_audio is not None:
        result["tts_timeline_audio"] = str(tts_timeline_audio)
    if mixed_audio is not None:
        result["mixed_audio"] = str(mixed_audio)

    print("\n[DONE]")
    print(f"- Transcript JSON: {result['transcript_json']}")
    print(f"- Subtitles SRT:   {result['subtitles_srt']}")
    print(f"- Rendered video:  {result['no_vocals_video']}")
    print(f"- Final video:     {result['final_video']}")

    return result
