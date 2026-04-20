import re
from pathlib import Path
from typing import List, Tuple

TERMINAL_PUNCT = (".", "!", "?", "…")
FRAGMENT_END_PUNCT = (",", ";", ":", "-")
MAX_READABLE_CAPTION_CHARS = 85
MAX_READABLE_CAPTION_SECONDS = 6.0
MIN_SPLIT_SEGMENT_SECONDS = 0.8
LEADING_CONNECTORS = {
    "và",
    "nhưng",
    "hoặc",
    "nên",
    "nếu",
    "thì",
    "để",
    "rằng",
    "khi",
    "vì",
    "bởi",
    "mà",
    "với",
    "trong",
    "trên",
    "dưới",
    "của",
}
TRAILING_CONNECTORS = {
    "và",
    "nhưng",
    "hoặc",
    "nên",
    "nếu",
    "thì",
    "để",
    "rằng",
    "với",
    "một",
    "những",
}


def format_srt_ts(seconds: float) -> str:
    if seconds < 0:
        seconds = 0
    ms = int(round(seconds * 1000))
    h = ms // 3_600_000
    ms %= 3_600_000
    m = ms // 60_000
    ms %= 60_000
    s = ms // 1000
    ms %= 1000
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _last_token(line: str) -> str:
    parts = [p for p in re.split(r"\s+", line.strip()) if p]
    if not parts:
        return ""
    return re.sub(r"[^\wÀ-ỹđĐ]+$", "", parts[-1]).lower()


def _first_token(line: str) -> str:
    parts = [p for p in re.split(r"\s+", line.strip()) if p]
    if not parts:
        return ""
    return re.sub(r"^[^\wÀ-ỹđĐ]+", "", parts[0]).lower()


def _looks_fragment(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return True

    if stripped.endswith(TERMINAL_PUNCT):
        return False

    if stripped.endswith(FRAGMENT_END_PUNCT):
        return True

    last_word = _last_token(stripped)
    if last_word in TRAILING_CONNECTORS:
        return True

    return True


def _starts_connector(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    first_word = _first_token(stripped)
    return first_word in LEADING_CONNECTORS


def _format_subtitle_text(text: str, max_chars_per_line: int = 28) -> str:
    _ = max_chars_per_line
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    return cleaned or "..."


def _find_cut_position(text: str) -> int:
    candidates: List[int] = []
    for idx, ch in enumerate(text):
        if ch in TERMINAL_PUNCT or ch in (",", ";", ":"):
            pos = idx + 1
            if 0 < pos < len(text):
                candidates.append(pos)
    if not candidates:
        return -1

    target = len(text) * 0.5
    return min(candidates, key=lambda p: abs(p - target))


def _split_overlong_segment_once(
    segment: Tuple[float, float, str],
) -> List[Tuple[float, float, str]]:
    start, end, text = segment
    clean = re.sub(r"\s+", " ", (text or "").strip())
    duration = max(0.0, float(end) - float(start))

    too_long = len(clean) > MAX_READABLE_CAPTION_CHARS or duration > MAX_READABLE_CAPTION_SECONDS
    if not clean or not too_long:
        return [(start, end, clean)]

    cut = _find_cut_position(clean)
    if cut <= 0 or cut >= len(clean):
        return [(start, end, clean)]

    left = clean[:cut].strip()
    right = clean[cut:].strip()
    if not left or not right:
        return [(start, end, clean)]

    total_chars = max(1, len(left) + len(right))
    split_ratio = len(left) / total_chars
    split_time = float(start) + duration * split_ratio

    min_split = float(start) + MIN_SPLIT_SEGMENT_SECONDS
    max_split = float(end) - MIN_SPLIT_SEGMENT_SECONDS
    if max_split <= min_split:
        return [(start, end, clean)]
    split_time = min(max(split_time, min_split), max_split)

    return [
        (float(start), split_time, left),
        (split_time, float(end), right),
    ]


def _split_overlong_segment(
    segment: Tuple[float, float, str],
) -> List[Tuple[float, float, str]]:
    chunks = [segment]
    changed = True

    while changed:
        changed = False
        next_chunks: List[Tuple[float, float, str]] = []
        for chunk in chunks:
            split = _split_overlong_segment_once(chunk)
            if len(split) > 1:
                changed = True
            next_chunks.extend(split)
        chunks = next_chunks

    return chunks


def rebalance_subtitle_segments(
    segments: List[Tuple[float, float, str]],
    *,
    max_chars_per_line: int = 28,
) -> List[Tuple[float, float, str]]:
    _ = max_chars_per_line
    if not segments:
        return segments

    merged: List[Tuple[float, float, str]] = []
    i = 0

    while i < len(segments):
        start, end, text = segments[i]
        combined = re.sub(r"\s+", " ", (text or "").strip())
        j = i

        while j + 1 < len(segments):
            _, next_end, next_text = segments[j + 1]
            next_clean = re.sub(r"\s+", " ", (next_text or "").strip())
            if not next_clean:
                j += 1
                continue

            if not combined:
                combined = next_clean
                end = next_end
                j += 1
                continue

            should_merge = False
            if _looks_fragment(combined):
                should_merge = True
            elif _starts_connector(next_clean):
                should_merge = True
            elif len(combined.split()) <= 2 and not combined.endswith(TERMINAL_PUNCT):
                should_merge = True

            if should_merge:
                combined = f"{combined} {next_clean}".strip()
                end = next_end
                j += 1
                continue

            break

        merged.append((start, end, combined or text))
        i = j + 1

    rebalanced: List[Tuple[float, float, str]] = []
    for segment in merged:
        rebalanced.extend(_split_overlong_segment(segment))

    return rebalanced


def write_srt(segments: List[Tuple[float, float, str]], srt_path: Path) -> None:
    lines: List[str] = []
    for i, (start, end, text) in enumerate(segments, start=1):
        lines.append(str(i))
        lines.append(f"{format_srt_ts(start)} --> {format_srt_ts(end)}")
        lines.append(_format_subtitle_text(text))
        lines.append("")
    srt_path.write_text("\n".join(lines), encoding="utf-8")


def escape_subtitle_path_for_ffmpeg(path: Path) -> str:
    p = str(path)
    p = p.replace("\\", "\\\\").replace(":", "\\:").replace(" ", "\\ ").replace("'", "\\'")
    return p
