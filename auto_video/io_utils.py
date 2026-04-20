import shutil
import subprocess
from pathlib import Path
from typing import List, Optional

import requests


def run_cmd(cmd: List[str], desc: str) -> None:
    if cmd and cmd[0] in ("ffmpeg", "ffprobe"):
        bundled_exe = Path(__file__).resolve().parent.parent / "bin_ffmpeg" / cmd[0]
        if bundled_exe.exists():
            cmd[0] = str(bundled_exe)

    print(f"\n[STEP] {desc}")
    print("[CMD]", " ".join(cmd))

    process = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )

    output_lines: List[str] = []
    if process.stdout:
        for line in process.stdout:
            output_lines.append(line)
            print(line, end="", flush=True)

    process.wait()

    if process.returncode != 0:
        tail = "".join(output_lines[-30:]).strip()
        raise RuntimeError(
            f"Command failed ({process.returncode}): {' '.join(cmd)}\n{tail}"
        )


def ensure_tool(tool: str) -> None:
    if tool in ("ffmpeg", "ffprobe"):
        bundled_exe = Path(__file__).resolve().parent.parent / "bin_ffmpeg" / tool
        if bundled_exe.exists():
            return
    if shutil.which(tool) is None:
        raise RuntimeError(f"Missing required tool: {tool}")


def find_first(pattern: str, root: Path) -> Optional[Path]:
    matches = sorted(root.glob(pattern))
    return matches[0] if matches else None


def download_file(url: str, output_path: Path) -> None:
    with requests.get(url, stream=True, timeout=120) as r:
        if r.status_code >= 300:
            raise RuntimeError(f"Download failed {r.status_code}: {r.text[:300]}")
        with output_path.open("wb") as f:
            for chunk in r.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    f.write(chunk)
