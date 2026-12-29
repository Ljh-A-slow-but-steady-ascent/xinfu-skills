"""Check final media size, duration, decoding and optional SRT timing. Requires FFmpeg."""
import argparse
import json
import math
import re
import subprocess
from pathlib import Path


def timestamp(text):
    match = re.fullmatch(r"(\d+):([0-5]\d):([0-5]\d)[,.](\d{3})", text)
    if not match:
        raise ValueError(f"字幕时间格式有误 {text}")
    hours, minutes, seconds, ms = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + ms


def check_srt(path, duration, bilingual):
    contents = path.read_text(encoding="utf-8-sig").strip()
    blocks = re.split(r"\n\s*\n", contents)
    last = 0
    for index, block in enumerate(blocks, 1):
        lines = block.splitlines()
        if len(lines) < 3 or lines[0].strip() != str(index):
            raise ValueError(f"字幕 {index} 编号或正文缺失")
        start, end = (timestamp(s.strip()) for s in lines[1].split("-->"))
        if start < last or end <= start or end > duration:
            raise ValueError(f"字幕 {index} 时间重叠、倒置或超过片长")
        body = re.sub(r"<[^>]*>", "", " ".join(lines[2:]))
        if not body.strip():
            raise ValueError(f"字幕 {index} 无正文")
        if bilingual and not (re.search(r"[\u3400-\u9fff]", body) and re.search(r"[A-Za-z]", body)):
            raise ValueError(f"字幕 {index} 缺少中文或英文")
        last = end
    return len(blocks)


def check_video(args):
    size = args.video.stat().st_size
    if args.max_mb is not None and size > args.max_mb * 1_000_000:
        raise ValueError(f"文件大小 {size} 字节，超出上限")
    command = [args.ffmpeg, "-nostdin", "-v", "error", "-xerror", "-progress", "pipe:1",
               "-i", str(args.video.resolve()), "-map", "0:v:0", "-map", "0:a?", "-f", "null", "-"]
    proc = subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True)
    stats = dict(line.split("=", 1) for line in proc.stdout.splitlines() if "=" in line)
    frames = int(stats.get("frame", "0"))
    duration_us = int(stats.get("out_time_us", "0"))
    if frames < 1 or duration_us < 1 or stats.get("progress") != "end":
        raise ValueError("未完整解码")
    if args.max_seconds is not None and duration_us > args.max_seconds * 1_000_000:
        raise ValueError(f"解码时长 {duration_us / 1_000_000:.3f} 秒，超出上限")
    result = {"bytes": size, "decoded_seconds": duration_us / 1_000_000, "frames": frames}
    if args.srt:
        result["srt_cues"] = check_srt(args.srt, math.ceil(duration_us / 1000), args.bilingual)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--max-mb", type=float)
    parser.add_argument("--max-seconds", type=float)
    parser.add_argument("--srt", type=Path)
    parser.add_argument("--bilingual", action="store_true")
    args = parser.parse_args()
    if args.bilingual and not args.srt:
        parser.error("--bilingual 需要 --srt")
    for limit in (args.max_mb, args.max_seconds):
        if limit is not None and (not math.isfinite(limit) or limit <= 0):
            parser.error("上限必须为有限正数")
    try:
        print(json.dumps(check_video(args), ensure_ascii=False))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
