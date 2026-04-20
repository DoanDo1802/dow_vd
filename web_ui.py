#!/usr/bin/env python3
import os
from dotenv import load_dotenv
from flask import Flask, render_template, request

from auto_video.channel_recommend import recommend_from_channels, recommend_from_keyword
from auto_video.constants import RECOMMEND_DEFAULT_THRESHOLD, RECOMMEND_PER_CHANNEL, TTS_DEFAULT_PROFILE

load_dotenv() # Load variables from .env

from auto_video_cli import process_video


app = Flask(__name__)


@app.get("/")
def index():
    defaults = {
        "url": "",
        "language": "zh",
        "cookies_from_browser": "",
        "cookies_file": "",
        "translate_to_vi": True,
        "use_google_tts": True,
        "google_voice_name": "vi-VN-Neural2-A",
        "tts_speed": "1.0",
        "tts_profile": TTS_DEFAULT_PROFILE,
        "tts_chunk_size": "",
        "outdir": "",
        "recommend_mode": "channel",
        "channel_urls": "",
        "keyword_query": "",
        "keyword_limit": "5",
        "per_channel_limit": str(RECOMMEND_PER_CHANNEL),
        "rcm_threshold": str(RECOMMEND_DEFAULT_THRESHOLD),
        "shorts_only": False,
    }
    return render_template("index.html", form=defaults, result=None, recommend_result=None, error=None, recommend_error=None)


def _parse_channel_urls(raw_text: str) -> list[str]:
    seen = set()
    ordered: list[str] = []
    for line in raw_text.splitlines():
        value = line.strip()
        if not value or value in seen:
            continue
        seen.add(value)
        ordered.append(value)
    return ordered


def _require_llm_env() -> None:
    if not os.getenv("LLM_BASE_URL"):
        raise RuntimeError("Thiếu LLM_BASE_URL trong môi trường")
    if not (os.getenv("LLM_API_KEY") or os.getenv("LM_API_KEY")):
        raise RuntimeError("Thiếu LLM_API_KEY trong môi trường")
    if not os.getenv("LLM_MODEL"):
        raise RuntimeError("Thiếu LLM_MODEL trong môi trường")


def _build_form_from_request() -> dict:
    return {
        "url": request.form.get("url", "").strip(),
        "language": request.form.get("language", "zh").strip() or "zh",
        "cookies_from_browser": request.form.get("cookies_from_browser", "").strip(),
        "cookies_file": request.form.get("cookies_file", "").strip(),
        "translate_to_vi": request.form.get("translate_to_vi") is not None,
        "skip_demucs": request.form.get("skip_demucs") is not None,
        "use_google_tts": request.form.get("use_google_tts") is not None,
        "google_voice_name": request.form.get("google_voice_name", "vi-VN-Neural2-A").strip() or "vi-VN-Neural2-A",
        "tts_speed": request.form.get("tts_speed", "1.0").strip() or "1.0",
        "tts_profile": request.form.get("tts_profile", TTS_DEFAULT_PROFILE).strip() or TTS_DEFAULT_PROFILE,
        "tts_chunk_size": request.form.get("tts_chunk_size", "").strip(),
        "outdir": request.form.get("outdir", "").strip(),
        "recommend_mode": request.form.get("recommend_mode", "channel").strip() or "channel",
        "channel_urls": request.form.get("channel_urls", "").strip(),
        "keyword_query": request.form.get("keyword_query", "").strip(),
        "keyword_limit": request.form.get("keyword_limit", "5").strip() or "5",
        "per_channel_limit": request.form.get("per_channel_limit", str(RECOMMEND_PER_CHANNEL)).strip() or str(RECOMMEND_PER_CHANNEL),
        "rcm_threshold": request.form.get("rcm_threshold", str(RECOMMEND_DEFAULT_THRESHOLD)).strip() or str(RECOMMEND_DEFAULT_THRESHOLD),
        "shorts_only": request.form.get("shorts_only") is not None,
    }


def _render_page(*, form: dict, result=None, recommend_result=None, error=None, recommend_error=None):
    return render_template(
        "index.html",
        form=form,
        result=result,
        recommend_result=recommend_result,
        error=error,
        recommend_error=recommend_error,
    )


def _run_video_flow(form: dict):
    if not form["url"]:
        raise RuntimeError("Vui lòng nhập URL video")

    if form["translate_to_vi"]:
        _require_llm_env()

    if not os.getenv("DEEPGRAM_API_KEY"):
        raise RuntimeError("Thiếu DEEPGRAM_API_KEY trong môi trường")

    if form["use_google_tts"] and not os.getenv("GOOGLE_TTS_API_KEY"):
        raise RuntimeError("Thiếu GOOGLE_TTS_API_KEY trong môi trường")

    chunk_size_value = int(form["tts_chunk_size"]) if form["tts_chunk_size"] else None

    return process_video(
        url=form["url"],
        outdir=form["outdir"] or None,
        language=form["language"],
        cookies_from_browser=form["cookies_from_browser"] or None,
        cookies_file=form["cookies_file"] or None,
        translate_to_vi=form["translate_to_vi"],
        skip_demucs=form["skip_demucs"],
        use_google_tts=form["use_google_tts"],
        google_voice_name=form["google_voice_name"],
        tts_speed=float(form["tts_speed"]),
        tts_profile=form["tts_profile"],
        tts_chunk_size=chunk_size_value,
        force_soft_sub=False,
    )


def _run_recommend_flow(form: dict):
    channels = _parse_channel_urls(form["channel_urls"])
    if not channels:
        raise RuntimeError("Vui lòng nhập danh sách kênh YouTube, mỗi dòng một kênh")

    _require_llm_env()

    per_channel_limit = int(form["per_channel_limit"])
    rcm_threshold = int(form["rcm_threshold"])

    return recommend_from_channels(
        channel_urls=channels,
        outdir=form["outdir"] or None,
        per_channel_limit=per_channel_limit,
        rcm_threshold=rcm_threshold,
        shorts_only=form["shorts_only"],
        cookies_from_browser=form["cookies_from_browser"] or None,
        cookies_file=form["cookies_file"] or None,
    )


def _friendly_recommend_error(message: str) -> str:
    if "bot-check" in message or "YouTube đang yêu cầu xác thực bot-check" in message:
        return (
            "YouTube đang chặn request ẩn danh. Hãy nhập Cookies browser hoặc Cookies file ở tab Video Pipeline rồi chạy lại RCM. "
            "Ví dụ cookies browser: chrome:Default"
        )
    return message


def _run_recommend_keyword_flow(form: dict):
    keyword_query = form["keyword_query"].strip()
    if not keyword_query:
        raise RuntimeError("Vui lòng nhập từ khóa tìm YouTube")

    _require_llm_env()

    keyword_limit = int(form["keyword_limit"])
    rcm_threshold = int(form["rcm_threshold"])

    return recommend_from_keyword(
        keyword=keyword_query,
        outdir=form["outdir"] or None,
        keyword_limit=keyword_limit,
        rcm_threshold=rcm_threshold,
        shorts_only=form["shorts_only"],
        cookies_from_browser=form["cookies_from_browser"] or None,
        cookies_file=form["cookies_file"] or None,
    )


def _run_recommend_by_mode(form: dict):
    mode = form.get("recommend_mode", "channel")
    if mode == "keyword":
        return _run_recommend_keyword_flow(form)
    return _run_recommend_flow(form)


@app.post("/run")
def run_pipeline():
    form = _build_form_from_request()

    try:
        result = _run_video_flow(form)
        return _render_page(form=form, result=result)
    except Exception as exc:
        return _render_page(form=form, error=str(exc))


@app.post("/recommend")
def run_recommendation():
    form = _build_form_from_request()

    try:
        recommend_result = _run_recommend_by_mode(form)
        return _render_page(form=form, recommend_result=recommend_result)
    except Exception as exc:
        return _render_page(form=form, recommend_error=_friendly_recommend_error(str(exc)))


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=7860, debug=True)


