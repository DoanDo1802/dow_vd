#!/usr/bin/env python3
import argparse
import json

from auto_video.channel_recommend import recommend_from_channels, recommend_from_keyword
from auto_video.constants import (
    RECOMMEND_DEFAULT_THRESHOLD,
    RECOMMEND_PER_CHANNEL,
    REMOTION_PROJECT_DIR_DEFAULT,
    SOFTSUB_DEFAULT,
    SUBTITLE_FALLBACK_DEFAULT,
    SUBTITLE_RENDERER_DEFAULT,
    TTS_DEFAULT_PROFILE,
)
from auto_video.pipeline import process_video


def _load_channels_from_file(path: str) -> list[str]:
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read().strip()
    if not raw:
        return []

    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            channels = data.get("channels")
            if isinstance(channels, list):
                return [str(x).strip() for x in channels if str(x).strip()]
        if isinstance(data, list):
            return [str(x).strip() for x in data if str(x).strip()]
    except Exception:
        pass

    return [line.strip() for line in raw.splitlines() if line.strip()]


def _dedupe_channels(channels: list[str]) -> list[str]:
    seen = set()
    ordered: list[str] = []
    for channel in channels:
        value = channel.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def _print_recommend_summary(result: dict) -> None:
    print("\n[DONE]")
    print(f"- Output JSON: {result['output_json']}")
    print(f"- Channels:    {result['stats']['channels_total']}")
    print(f"- Videos:      {result['stats']['videos_total']}")
    print(f"- RCM tagged:  {result['stats']['rcm_total']}")

    for channel in result.get("channels", []):
        channel_name = channel.get("channel_name") or channel.get("channel_url")
        print(f"\n[CHANNEL] {channel_name}")
        for video in channel.get("videos", []):
            tag = "rcm" if video.get("rcm") else ""
            print(f"- [{video.get('score', 0):3}] {video.get('title', '')} {tag}".rstrip())



def main() -> None:
    parser = argparse.ArgumentParser(description="Douyin -> no vocals -> Deepgram transcript -> SRT -> burned-subtitle video")
    source_group = parser.add_mutually_exclusive_group(required=False)
    source_group.add_argument("--url", help="Douyin/video URL to download")
    source_group.add_argument("--input-video", help="Path to local video file")

    parser.add_argument("--channel-url", action="append", default=[], help="YouTube channel URL (repeatable)")
    parser.add_argument("--channels-file", default=None, help="Path to channels file (json/list or plain text lines)")
    parser.add_argument("--keyword", default=None, help="YouTube search keyword for recommendation mode")
    parser.add_argument("--keyword-limit", type=int, default=5, help="Number of videos for keyword mode (default: 5)")
    parser.add_argument("--per-channel-limit", type=int, default=RECOMMEND_PER_CHANNEL, help="Latest videos per channel (default: 3)")
    parser.add_argument("--rcm-threshold", type=int, default=RECOMMEND_DEFAULT_THRESHOLD, help="Score threshold for rcm tag (0..100)")

    parser.add_argument("--outdir", default=None, help="Output directory (default: ./runs/<timestamp>)")
    parser.add_argument("--language", default="vi", help="Deepgram language code (default: vi)")
    parser.add_argument("--cookies-from-browser", default=None, help="Browser profile cookies for yt-dlp (also used by recommendation)")
    parser.add_argument("--cookies-file", default=None, help="Path to cookies.txt for yt-dlp (also used by recommendation)")
    parser.add_argument("--deepgram-api-key", default=None, help="Deepgram API key (or env DEEPGRAM_API_KEY)")
    parser.add_argument("--translate-to-vi", action="store_true", help="Translate subtitle text to Vietnamese using local LLM endpoint")
    parser.add_argument("--llm-base-url", default=None, help="LLM base URL (or env LLM_BASE_URL), e.g. http://localhost:20128/v1")
    parser.add_argument("--llm-api-key", default=None, help="LLM API key (or env LLM_API_KEY)")
    parser.add_argument("--llm-model", default=None, help="LLM model name (or env LLM_MODEL)")
    parser.add_argument("--keep-temp", action="store_true", help="Keep intermediate files")
    parser.add_argument("--skip-demucs", action="store_true", help="Skip vocal removal step")
    parser.add_argument("--use-google-tts", action="store_true", help="Enable Google Cloud TTS voice-over")
    parser.add_argument("--google-voice-name", default="vi-VN-Neural2-A", help="Google TTS Voice Name")
    parser.add_argument("--tts-speed", type=float, default=1.0, help="TTS speed (0.75-1.25)")
    parser.add_argument("--tts-profile", default=TTS_DEFAULT_PROFILE, choices=["strict_sync", "balanced", "natural"], help="TTS timing profile")
    parser.add_argument("--tts-chunk-size", type=int, default=None, help="Number of subtitle segments per TTS request (override profile)")
    parser.add_argument("--force-soft-sub", action="store_true", default=SOFTSUB_DEFAULT, help="Always output soft subtitles")
    parser.add_argument("--subtitle-renderer", default=SUBTITLE_RENDERER_DEFAULT, choices=["remotion", "ffmpeg"], help="Hard-sub renderer backend")
    parser.add_argument("--subtitle-fallback", default=SUBTITLE_FALLBACK_DEFAULT, choices=["ffmpeg_soft", "soft_only"], help="Fallback mode if requested hard-sub renderer fails")
    parser.add_argument("--remotion-project-dir", default=REMOTION_PROJECT_DIR_DEFAULT, help="Path to remotion subtitle project directory")

    args = parser.parse_args()

    channel_urls = _dedupe_channels(args.channel_url + (_load_channels_from_file(args.channels_file) if args.channels_file else []))
    keyword_query = (args.keyword or "").strip()

    if keyword_query and channel_urls:
        raise RuntimeError("Choose one recommendation mode: keyword OR channel list")

    if keyword_query:
        result = recommend_from_keyword(
            keyword=keyword_query,
            outdir=args.outdir,
            keyword_limit=args.keyword_limit,
            rcm_threshold=args.rcm_threshold,
            llm_base_url=args.llm_base_url,
            llm_api_key=args.llm_api_key,
            llm_model=args.llm_model,
            cookies_from_browser=args.cookies_from_browser,
            cookies_file=args.cookies_file,
        )
        _print_recommend_summary(result)
        return

    if channel_urls:
        result = recommend_from_channels(
            channel_urls=channel_urls,
            outdir=args.outdir,
            per_channel_limit=args.per_channel_limit,
            rcm_threshold=args.rcm_threshold,
            llm_base_url=args.llm_base_url,
            llm_api_key=args.llm_api_key,
            llm_model=args.llm_model,
            cookies_from_browser=args.cookies_from_browser,
            cookies_file=args.cookies_file,
        )
        _print_recommend_summary(result)
        return

    if bool(args.url) == bool(args.input_video):
        raise RuntimeError("Provide exactly one source for video mode: --url or --input-video")

    process_video(
        url=args.url,
        input_video_path=args.input_video,
        outdir=args.outdir,
        language=args.language,
        deepgram_api_key=args.deepgram_api_key,
        cookies_from_browser=args.cookies_from_browser,
        cookies_file=args.cookies_file,
        translate_to_vi=args.translate_to_vi,
        llm_base_url=args.llm_base_url,
        llm_api_key=args.llm_api_key,
        llm_model=args.llm_model,
        keep_temp=args.keep_temp,
        skip_demucs=args.skip_demucs,
        use_google_tts=args.use_google_tts,
        google_voice_name=args.google_voice_name,
        tts_speed=args.tts_speed,
        tts_profile=args.tts_profile,
        tts_chunk_size=args.tts_chunk_size,
        force_soft_sub=args.force_soft_sub,
        subtitle_renderer=args.subtitle_renderer,
        subtitle_fallback=args.subtitle_fallback,
        remotion_project_dir=args.remotion_project_dir,
    )


if __name__ == "__main__":
    main()

