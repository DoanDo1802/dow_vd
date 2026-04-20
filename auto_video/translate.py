import json
import re
from typing import List, Optional, Tuple

import requests

from .constants import CHAT_COMPLETIONS_PATH


def translate_segments_with_llm(
    segments: List[Tuple[float, float, str]],
    base_url: str,
    api_key: str,
    model: str,
    timeout: int = 120,
) -> List[Tuple[float, float, str]]:
    if not segments:
        return segments

    translate_url = base_url.rstrip("/") + CHAT_COMPLETIONS_PATH
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    source_lines = [text for _, _, text in segments]
    expected_count = len(source_lines)
    source_json = json.dumps(source_lines, ensure_ascii=False)

    payload = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": (
                    "Bạn là công cụ dịch subtitle. Dịch theo ngữ cảnh toàn đoạn, nhưng tuyệt đối không được gộp câu, tách câu, bỏ câu, hay thêm câu. "
                    "Bắt buộc trả về DUY NHẤT một JSON array string có đúng số phần tử bằng input và đúng thứ tự từng phần tử. "
                    "Nếu câu khó dịch thì giữ nguyên câu gốc ở đúng vị trí đó. Không thêm giải thích."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"Dịch INPUT_JSON sang tiếng Việt tự nhiên. OUTPUT phải có đúng {expected_count} phần tử, không sai lệch. "
                    "Giữ nguyên mapping 1-1 theo index: output[i] là bản dịch của input[i]. "
                    "Không được merge/split. Chỉ xuất JSON array duy nhất, không markdown.\n\n"
                    f"INPUT_JSON = {source_json}"
                ),
            },
        ],
        "temperature": 0.1,
    }

    response = requests.post(translate_url, headers=headers, json=payload, timeout=timeout)
    if response.status_code >= 300:
        raise RuntimeError(f"LLM translate API error {response.status_code}: {response.text}")

    data = response.json()
    content = str(data.get("choices", [{}])[0].get("message", {}).get("content", "")).strip()

    parsed: Optional[List[str]] = None
    try:
        raw = json.loads(content)
        if isinstance(raw, list) and all(isinstance(x, str) for x in raw):
            parsed = raw
    except Exception:
        pass

    if parsed is None:
        match = re.search(r"\[[\s\S]*\]", content)
        if match:
            try:
                raw = json.loads(match.group(0))
                if isinstance(raw, list) and all(isinstance(x, str) for x in raw):
                    parsed = raw
            except Exception:
                parsed = None

    if parsed is None:
        raise RuntimeError("LLM translation output is not a valid JSON string array")

    expected = len(segments)
    received = len(parsed)
    if received < expected:
        print(f"[WARN] LLM translation output length mismatch: expected {expected}, got {received}. Falling back to original text for missing lines.")
        parsed = parsed + [segments[i][2] for i in range(received, expected)]
    elif received > expected:
        print(f"[WARN] LLM translation output length mismatch: expected {expected}, got {received}. Truncating extra lines.")
        parsed = parsed[:expected]

    translated: List[Tuple[float, float, str]] = []
    for i, (start, end, original_text) in enumerate(segments):
        vi_text = parsed[i]
        text = vi_text.strip() or original_text
        translated.append((start, end, text))

    return translated
