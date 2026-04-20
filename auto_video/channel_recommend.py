import datetime as dt
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .constants import CHAT_COMPLETIONS_PATH, RECOMMEND_DEFAULT_THRESHOLD, RECOMMEND_LLM_TEMPERATURE, RECOMMEND_PER_CHANNEL
from .io_utils import ensure_tool


def _dedupe_preserve_order(items: List[str]) -> List[str]:
    seen = set()
    ordered: List[str] = []
    for item in items:
        value = item.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def _build_yt_dlp_base_cmd(*, cookies_from_browser: Optional[str], cookies_file: Optional[str]) -> List[str]:
    cmd = [
        "yt-dlp",
        "--extractor-retries",
        "2",
        "--socket-timeout",
        "20",
        "--user-agent",
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "--add-header",
        "Accept-Language:en-US,en;q=0.9",
    ]
    if cookies_file:
        cmd.extend(["--cookies", cookies_file])
    elif cookies_from_browser:
        cmd.extend(["--cookies-from-browser", cookies_from_browser])
    return cmd


def _run_json_command(cmd: List[str], desc: str) -> Dict[str, Any]:
    print(f"\n[STEP] {desc}")
    print("[CMD]", " ".join(cmd))

    process = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if process.returncode != 0:
        tail = process.stderr.strip()[-2500:]
        if "Sign in to confirm you\u2019re not a bot" in tail or "Sign in to confirm you're not a bot" in tail:
            raise RuntimeError(
                "YouTube đang yêu cầu xác thực bot-check. Hãy thêm cookies cho recommendation bằng cookies file hoặc cookies-from-browser.\n"
                "Ví dụ CLI: --cookies-from-browser chrome:Default hoặc --cookies-file /path/cookies.txt"
            )
        raise RuntimeError(f"Command failed ({process.returncode}): {' '.join(cmd)}\n{tail}")

    output = process.stdout.strip()
    if not output:
        raise RuntimeError(f"Command produced empty output: {' '.join(cmd)}")

    try:
        return json.loads(output)
    except Exception as exc:
        preview = output[:1000]
        raise RuntimeError(f"Invalid JSON output from command: {' '.join(cmd)}\n{preview}") from exc


def _normalize_video_item(channel_url: str, channel_name: Optional[str], entry: Dict[str, Any], shorts_only: bool = False) -> Optional[Dict[str, Any]]:
    video_id = str(entry.get("id") or "").strip()
    raw_video_url = str(entry.get("url") or "").strip()

    if raw_video_url.startswith("http://") or raw_video_url.startswith("https://"):
        video_url = raw_video_url
    elif raw_video_url.startswith("/"):
        video_url = f"https://www.youtube.com{raw_video_url}"
    elif video_id:
        video_url = f"https://www.youtube.com/watch?v={video_id}"
    elif raw_video_url:
        video_url = f"https://www.youtube.com/watch?v={raw_video_url}"
    else:
        return None

    if shorts_only:
        if "/shorts/" not in video_url:
            if channel_url.rstrip("/").endswith("/shorts") and video_id:
                video_url = f"https://www.youtube.com/shorts/{video_id}"
            else:
                return None

    return {
        "channel_url": channel_url,
        "channel_name": str(entry.get("channel") or entry.get("uploader") or channel_name or channel_url),
        "video_id": video_id or raw_video_url,
        "video_url": video_url,
        "title": str(entry.get("title") or "").strip(),
        "description": str(entry.get("description") or "").strip(),
        "duration_sec": entry.get("duration"),
        "view_count": entry.get("view_count"),
        "upload_date": entry.get("upload_date"),
    }


def fetch_latest_videos(
    channel_url: str,
    limit: int = RECOMMEND_PER_CHANNEL,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    shorts_only: bool = False,
) -> List[Dict[str, Any]]:
    if shorts_only:
        if "/videos" in channel_url:
            channel_url = channel_url.replace("/videos", "/shorts")
        elif "/streams" in channel_url:
            channel_url = channel_url.replace("/streams", "/shorts")
        elif not channel_url.endswith("/shorts"):
            channel_url = channel_url.rstrip("/") + "/shorts"

    cmd = _build_yt_dlp_base_cmd(cookies_from_browser=cookies_from_browser, cookies_file=cookies_file)
    cmd.extend([
        "--dump-single-json",
        "--flat-playlist",
        "--playlist-end",
        str(limit),
        channel_url,
    ])

    data = _run_json_command(cmd, f"Fetch latest {limit} videos for channel")
    channel_name = str(data.get("channel") or data.get("uploader") or "").strip() or channel_url
    entries = data.get("entries")
    if not isinstance(entries, list):
        return []

    videos: List[Dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        normalized = _normalize_video_item(channel_url=channel_url, channel_name=channel_name, entry=entry, shorts_only=shorts_only)
        if normalized is not None:
            videos.append(normalized)
    return videos[:limit]


def fetch_latest_for_channels(
    channel_urls: List[str],
    limit: int = RECOMMEND_PER_CHANNEL,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    shorts_only: bool = False,
) -> Dict[str, Any]:
    unique_channels = _dedupe_preserve_order(channel_urls)
    if not unique_channels:
        raise RuntimeError("Channel list is empty")

    videos_by_channel: Dict[str, List[Dict[str, Any]]] = {}
    all_videos: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []

    for channel_url in unique_channels:
        try:
            videos = fetch_latest_videos(
                channel_url=channel_url,
                limit=limit,
                cookies_from_browser=cookies_from_browser,
                cookies_file=cookies_file,
                shorts_only=shorts_only,
            )
            videos_by_channel[channel_url] = videos
            all_videos.extend(videos)
        except Exception as exc:
            videos_by_channel[channel_url] = []
            errors.append({"channel_url": channel_url, "error": str(exc)})

    return {
        "channel_urls": unique_channels,
        "videos_by_channel": videos_by_channel,
        "all_videos": all_videos,
        "errors": errors,
    }


def _extract_json_object(content: str) -> Dict[str, Any]:
    try:
        raw = json.loads(content)
        if isinstance(raw, dict):
            return raw
    except Exception:
        pass

    match = re.search(r"\{[\s\S]*\}", content)
    if match:
        raw = json.loads(match.group(0))
        if isinstance(raw, dict):
            return raw

    raise RuntimeError("LLM scoring output is not a valid JSON object")


def score_videos_with_llm(
    videos: List[Dict[str, Any]],
    base_url: str,
    api_key: str,
    model: str,
    timeout: int = 120,
) -> Dict[str, Dict[str, Any]]:
    if not videos:
        return {}

    deduped_videos: List[Dict[str, Any]] = []
    seen_video_ids = set()
    for video in videos:
        video_id = str(video.get("video_id") or "").strip()
        if not video_id or video_id in seen_video_ids:
            continue
        seen_video_ids.add(video_id)
        deduped_videos.append(video)

    if not deduped_videos:
        raise RuntimeError("No valid videos for scoring")

    scoring_url = base_url.rstrip("/") + CHAT_COMPLETIONS_PATH
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    compact_videos = [
        {
            "video_id": video["video_id"],
            "channel_name": video.get("channel_name"),
            "title": video.get("title"),
            "description": video.get("description"),
            "upload_date": video.get("upload_date"),
            "view_count": video.get("view_count"),
            "duration_sec": video.get("duration_sec"),
        }
        for video in deduped_videos
    ]

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Bạn là công cụ đánh giá mức độ hấp dẫn video YouTube. "
                    "Bạn phải trả về DUY NHẤT một JSON object hợp lệ theo schema: "
                    "{\"items\":[{\"video_id\":\"...\",\"score\":0,\"reason\":\"...\"}]}. "
                    "Không markdown, không giải thích thêm. "
                    "score là số nguyên 0..100; reason ngắn gọn <= 120 ký tự."
                ),
            },
            {
                "role": "user",
                "content": (
                    "Đánh giá video nào đáng xem hơn theo tiêu chí tổng hợp: "
                    "độ mới, tính hữu ích, độ rõ chủ đề từ tiêu đề/mô tả, và tín hiệu quan tâm (view_count nếu có). "
                    f"Bắt buộc trả đúng {len(compact_videos)} item, mỗi item ứng với đúng video_id trong INPUT_JSON.\n\n"
                    f"INPUT_JSON = {json.dumps(compact_videos, ensure_ascii=False)}"
                ),
            },
        ],
        "temperature": RECOMMEND_LLM_TEMPERATURE,
    }

    response = requests.post(scoring_url, headers=headers, json=payload, timeout=timeout)
    if response.status_code >= 300:
        raise RuntimeError(f"LLM scoring API error {response.status_code}: {response.text}")

    data = response.json()
    content = str(data.get("choices", [{}])[0].get("message", {}).get("content", "")).strip()
    parsed = _extract_json_object(content)

    items = parsed.get("items")
    if not isinstance(items, list):
        raise RuntimeError("LLM scoring output missing 'items' list")

    valid_video_ids = {video["video_id"] for video in deduped_videos}
    scores: Dict[str, Dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        video_id = str(item.get("video_id") or "").strip()
        if not video_id or video_id not in valid_video_ids:
            continue
        score_raw = item.get("score")
        if isinstance(score_raw, bool):
            continue
        try:
            score = int(score_raw)
        except Exception:
            continue
        if score < 0 or score > 100:
            continue
        scores[video_id] = {
            "score": score,
            "reason": str(item.get("reason") or "").strip(),
        }

    if len(scores) != len(deduped_videos):
        missing = len(deduped_videos) - len(scores)
        raise RuntimeError(f"LLM scoring output invalid or incomplete: missing {missing} items")

    return scores


def apply_rcm_tag(videos: List[Dict[str, Any]], scores: Dict[str, Dict[str, Any]], threshold: int) -> List[Dict[str, Any]]:
    tagged: List[Dict[str, Any]] = []
    for video in videos:
        score_item = scores.get(video["video_id"], {"score": 0, "reason": ""})
        score_value = int(score_item["score"])
        tagged.append(
            {
                **video,
                "score": score_value,
                "reason": score_item.get("reason", ""),
                "rcm": score_value >= threshold,
            }
        )
    return tagged


def fetch_videos_by_keyword(
    keyword: str,
    limit: int = 5,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    shorts_only: bool = False,
) -> List[Dict[str, Any]]:
    query = keyword.strip()
    if not query:
        raise RuntimeError("Keyword is empty")
    if limit < 1:
        raise RuntimeError("keyword_limit must be >= 1")

    query_for_search = query

    search_limit = limit * 10 if shorts_only else limit

    cmd = _build_yt_dlp_base_cmd(cookies_from_browser=cookies_from_browser, cookies_file=cookies_file)
    cmd.extend([
        "--dump-single-json",
        "--flat-playlist",
    ])

    if shorts_only:
        import urllib.parse
        query_encoded = urllib.parse.quote(query)
        # EgIYAQ%253D%253D is the YouTube filter for "Under 4 minutes"
        query_target = f"https://www.youtube.com/results?search_query={query_encoded}&sp=EgIYAQ%253D%253D"
        cmd.extend(["--playlist-end", str(search_limit), query_target])
    else:
        cmd.extend([f"ytsearch{search_limit}:{query}"])

    data = _run_json_command(cmd, f"Search top {search_limit} videos by keyword")
    entries = data.get("entries")
    if not isinstance(entries, list):
        return []

    channel_url = f"ytsearch:{query}"
    videos: List[Dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
            
        normalized = _normalize_video_item(channel_url=channel_url, channel_name=f"Keyword: {query}", entry=entry, shorts_only=shorts_only)
        if normalized is not None:
            videos.append(normalized)
            if len(videos) >= limit * 3:
                break

    deduped: List[Dict[str, Any]] = []
    seen_video_ids = set()
    for video in videos:
        video_id = str(video.get("video_id") or "").strip()
        if not video_id or video_id in seen_video_ids:
            continue
        seen_video_ids.add(video_id)
        deduped.append(video)

    return deduped[:limit]


def recommend_from_keyword(
    *,
    keyword: str,
    outdir: Optional[str] = None,
    keyword_limit: int = 5,
    rcm_threshold: int = RECOMMEND_DEFAULT_THRESHOLD,
    llm_base_url: Optional[str] = None,
    llm_api_key: Optional[str] = None,
    llm_model: Optional[str] = None,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    shorts_only: bool = False,
) -> Dict[str, Any]:
    ensure_tool("yt-dlp")

    query = keyword.strip()
    if not query:
        raise RuntimeError("keyword is required")
    if keyword_limit < 1:
        raise RuntimeError("keyword_limit must be >= 1")
    if rcm_threshold < 0 or rcm_threshold > 100:
        raise RuntimeError("rcm_threshold must be in range 0..100")

    resolved_llm_base_url = llm_base_url or os.getenv("LLM_BASE_URL")
    resolved_llm_api_key = llm_api_key or os.getenv("LLM_API_KEY") or os.getenv("LM_API_KEY")
    resolved_llm_model = llm_model or os.getenv("LLM_MODEL")

    if not resolved_llm_base_url:
        raise RuntimeError("Missing LLM base URL. Use --llm-base-url or LLM_BASE_URL env var.")
    if not resolved_llm_api_key:
        raise RuntimeError("Missing LLM API key. Use --llm-api-key or LLM_API_KEY env var.")
    if not resolved_llm_model:
        raise RuntimeError("Missing LLM model. Use --llm-model or LLM_MODEL env var.")

    timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = Path(outdir) if outdir else Path("runs") / timestamp
    output_dir.mkdir(parents=True, exist_ok=True)

    videos = fetch_videos_by_keyword(
        keyword=query,
        limit=keyword_limit,
        cookies_from_browser=cookies_from_browser,
        cookies_file=cookies_file,
        shorts_only=shorts_only,
    )
    if not videos:
        raise RuntimeError("No videos found for keyword")

    scores = score_videos_with_llm(
        videos=videos,
        base_url=resolved_llm_base_url,
        api_key=resolved_llm_api_key,
        model=resolved_llm_model,
    )
    tagged_videos = apply_rcm_tag(videos, scores=scores, threshold=rcm_threshold)

    payload: Dict[str, Any] = {
        "generated_at": dt.datetime.utcnow().isoformat() + "Z",
        "keyword": query,
        "keyword_limit": keyword_limit,
        "rcm_threshold": rcm_threshold,
        "channels": [
            {
                "channel_url": f"ytsearch:{query}",
                "channel_name": f"Keyword: {query}",
                "videos": tagged_videos,
            }
        ],
        "stats": {
            "channels_total": 1,
            "videos_total": len(tagged_videos),
            "rcm_total": sum(1 for v in tagged_videos if v["rcm"]),
        },
        "errors": [],
    }

    output_json = output_dir / "keyword_recommendations.json"
    output_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "outdir": str(output_dir),
        "output_json": str(output_json),
        **payload,
    }


def recommend_from_channels(
    *,
    channel_urls: List[str],
    outdir: Optional[str] = None,
    per_channel_limit: int = RECOMMEND_PER_CHANNEL,
    rcm_threshold: int = RECOMMEND_DEFAULT_THRESHOLD,
    llm_base_url: Optional[str] = None,
    llm_api_key: Optional[str] = None,
    llm_model: Optional[str] = None,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    shorts_only: bool = False,
) -> Dict[str, Any]:
    ensure_tool("yt-dlp")

    if per_channel_limit < 1:
        raise RuntimeError("per_channel_limit must be >= 1")
    if rcm_threshold < 0 or rcm_threshold > 100:
        raise RuntimeError("rcm_threshold must be in range 0..100")

    resolved_llm_base_url = llm_base_url or os.getenv("LLM_BASE_URL")
    resolved_llm_api_key = llm_api_key or os.getenv("LLM_API_KEY") or os.getenv("LM_API_KEY")
    resolved_llm_model = llm_model or os.getenv("LLM_MODEL")

    if not resolved_llm_base_url:
        raise RuntimeError("Missing LLM base URL. Use --llm-base-url or LLM_BASE_URL env var.")
    if not resolved_llm_api_key:
        raise RuntimeError("Missing LLM API key. Use --llm-api-key or LLM_API_KEY env var.")
    if not resolved_llm_model:
        raise RuntimeError("Missing LLM model. Use --llm-model or LLM_MODEL env var.")

    timestamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = Path(outdir) if outdir else Path("runs") / timestamp
    output_dir.mkdir(parents=True, exist_ok=True)

    fetched = fetch_latest_for_channels(
        channel_urls=channel_urls,
        limit=per_channel_limit,
        cookies_from_browser=cookies_from_browser,
        cookies_file=cookies_file,
        shorts_only=shorts_only,
    )
    all_videos = fetched["all_videos"]
    if not all_videos:
        raise RuntimeError("No videos found from provided channels")

    scores = score_videos_with_llm(
        videos=all_videos,
        base_url=resolved_llm_base_url,
        api_key=resolved_llm_api_key,
        model=resolved_llm_model,
    )
    tagged_videos = apply_rcm_tag(all_videos, scores=scores, threshold=rcm_threshold)

    tagged_by_channel: Dict[str, List[Dict[str, Any]]] = {ch: [] for ch in fetched["channel_urls"]}
    for video in tagged_videos:
        tagged_by_channel[video["channel_url"]].append(video)

    channels_payload: List[Dict[str, Any]] = []
    for channel_url in fetched["channel_urls"]:
        channel_videos = tagged_by_channel.get(channel_url, [])
        channel_name = channel_videos[0].get("channel_name") if channel_videos else channel_url
        channels_payload.append(
            {
                "channel_url": channel_url,
                "channel_name": channel_name,
                "videos": channel_videos,
            }
        )

    payload: Dict[str, Any] = {
        "generated_at": dt.datetime.utcnow().isoformat() + "Z",
        "per_channel_limit": per_channel_limit,
        "rcm_threshold": rcm_threshold,
        "channels": channels_payload,
        "stats": {
            "channels_total": len(fetched["channel_urls"]),
            "videos_total": len(tagged_videos),
            "rcm_total": sum(1 for v in tagged_videos if v["rcm"]),
        },
        "errors": fetched["errors"],
    }

    output_json = output_dir / "channel_recommendations.json"
    output_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "outdir": str(output_dir),
        "output_json": str(output_json),
        **payload,
    }
