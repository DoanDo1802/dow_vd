import shutil
import subprocess

def test():
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        # Try some common mac paths
        paths = ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg"]
        for p in paths:
            import os
            if os.path.exists(p):
                ffmpeg_bin = p
                break
    
    if not ffmpeg_bin:
        print("FFMPEG NOT FOUND")
        return
        
    print(f"USING FFMPEG: {ffmpeg_bin}")
    
    # Try using the subtitle filter on a dummy file
    cmd = [ffmpeg_bin, "-y", "-f", "lavfi", "-i", "color=c=black:s=1280x720:d=1", "-vf", "subtitles=filename=nonexistent.srt", "-f", "null", "-"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    out = res.stderr
    
    if "No such filter" in out:
        print("NO_LIBASS")
    else:
        print("HAS_LIBASS")
        # Find fontconfig errors
        lines = [l for l in out.split("\n") if "font" in l.lower() or "error" in l.lower()]
        for l in lines:
            print("ERROR LINE:", l)

if __name__ == "__main__":
    test()
