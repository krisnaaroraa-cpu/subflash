#!/usr/bin/env python3
"""
subflash - burn animated, word-by-word captions onto any video from a plain .srt

No account, no API key, no upload. Just ffmpeg.

    subflash video.mp4 subs.srt -o out.mp4 --preset pop

Licence: MIT (c) Raaghav Arora
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

__version__ = "1.0.0"

# ---------------------------------------------------------------- presets

# colour format in ASS is &HAABBGGRR (AA = alpha, 00 = opaque)
WHITE = "&H00FFFFFF&"
YELLOW = "&H0000FFFF&"
CYAN = "&H00FFFF00&"
BLACK = "&H00000000&"

PRESETS = {
    "pop": {
        "help": "bold uppercase, the active word turns yellow and pops",
        "style": dict(primary=WHITE, outline=BLACK, bold=-1, border=1, outline_w=1.0,
                      shadow=0, upper=True),
        "word": "pop",
    },
    "karaoke": {
        "help": "classic karaoke fill: words light up as they are spoken",
        "style": dict(primary=YELLOW, secondary=WHITE, outline=BLACK, bold=-1, border=1,
                      outline_w=1.0, shadow=0, upper=False),
        "word": "karaoke",
    },
    "bounce": {
        "help": "active word jumps up in size, then settles",
        "style": dict(primary=WHITE, outline=BLACK, bold=-1, border=1, outline_w=1.0,
                      shadow=0, upper=True),
        "word": "bounce",
    },
    "box": {
        "help": "white text on a solid black box, no per-word effect",
        "style": dict(primary=WHITE, outline=BLACK, back="&H00000000&", bold=-1, border=3,
                      outline_w=1.0, shadow=0, upper=False),
        "word": "none",
    },
    "minimal": {
        "help": "clean sentence case, soft shadow, colour shift only",
        "style": dict(primary=WHITE, outline=BLACK, bold=0, border=1, outline_w=0.4,
                      shadow=1.2, upper=False),
        "word": "soft",
    },
    "neon": {
        "help": "glowing cyan highlight on a soft shadow",
        "style": dict(primary=WHITE, outline="&H00FF6A00&", bold=-1, border=1,
                      outline_w=1.0, shadow=1.5, blur=2.0, upper=True),
        "word": "neon",
    },
}

ALIGN = {"bottom": 2, "center": 5, "top": 8}

# ---------------------------------------------------------------- parsing

TIME_RE = re.compile(r"(\d+):(\d{2}):(\d{2})[,.](\d{1,3})")


def _to_seconds(h, m, s, frac):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(frac.ljust(3, "0")) / 1000.0


class Cue:
    __slots__ = ("start", "end", "text")

    def __init__(self, start, end, text):
        self.start, self.end, self.text = start, end, text

    def __repr__(self):
        return f"Cue({self.start:.2f},{self.end:.2f},{self.text!r})"


def _blocks(raw):
    for block in re.split(r"\n\s*\n", raw.replace("\r\n", "\n").replace("\r", "\n")):
        if block.strip():
            yield block.strip().split("\n")


def parse_srt(raw):
    cues = []
    for lines in _blocks(raw):
        idx = None
        for i, line in enumerate(lines):
            if "-->" in line:
                idx = i
                break
        if idx is None:
            continue
        left, _, right = lines[idx].partition("-->")
        a, b = TIME_RE.search(left), TIME_RE.search(right)
        if not a or not b:
            continue
        text = " ".join(l.strip() for l in lines[idx + 1:])
        text = re.sub(r"<[^>]+>", "", text)          # strip html tags
        text = re.sub(r"\{\\[^}]*\}", "", text)      # strip ass overrides
        text = text.strip()
        if text:
            cues.append(Cue(_to_seconds(*a.groups()), _to_seconds(*b.groups()), text))
    return cues


def parse_vtt(raw):
    raw = re.sub(r"^WEBVTT.*?(\n\s*\n|\Z)", "", raw, flags=re.S | re.M)
    return parse_srt(raw)


def load_captions(path):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        raw = fh.read()
    if path.lower().endswith(".vtt") or raw.lstrip().startswith("WEBVTT"):
        cues = parse_vtt(raw)
    else:
        cues = parse_srt(raw)
    if not cues:
        sys.exit(f"subflash: no cues found in {path}")
    cues.sort(key=lambda c: c.start)
    return cues


# ---------------------------------------------------------------- layout

def split_words(text):
    return [w for w in re.split(r"\s+", text.strip()) if w]


def word_times(words, start, end):
    """Spread a cue's duration over its words, weighted by word length.

    SRT gives line-level timing only. This estimates per-word timing so the
    highlight follows the voice closely. Pass word-level captions (an .ass or
    a word-timed srt) if you need frame-exact highlighting.
    """
    span = max(end - start, 0.2)
    weights = [len(w) + 1 for w in words]
    total = float(sum(weights))
    out, t = [], start
    for w, wt in zip(words, weights):
        d = span * wt / total
        out.append([w, t, t + d])
        t += d
    out[-1][2] = end
    return out


def wrap_words(timed_words, max_chars):
    lines, cur = [], []
    for wt in timed_words:
        candidate = " ".join([c[0] for c in cur] + [wt[0]])
        if cur and len(candidate) > max_chars:
            lines.append(cur)
            cur = [wt]
        else:
            cur.append(wt)
    if cur:
        lines.append(cur)
    return lines


def chunk_lines(lines, max_lines):
    """Group wrapped lines into on-screen chunks of at most max_lines lines."""
    return [lines[i:i + max_lines] for i in range(0, len(lines), max_lines)]


# ---------------------------------------------------------------- ass build

def ass_time(t):
    t = max(t, 0)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def esc(text):
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def word_tags(kind, s, e, dur):
    """s/e are milliseconds relative to the event start."""
    s, e = int(max(s, 0)), int(max(e, 1))
    pop_in, pop_out = min(s + 70, e), max(e - 70, s + 1)
    if kind == "pop":
        return (f"{{\\t({s},{s + 1},\\1c{YELLOW})"
                f"\\t({e},{e + 1},\\1c{WHITE})"
                f"\\t({s},{pop_in},\\fscx114\\fscy114)"
                f"\\t({pop_out},{e},\\fscx100\\fscy100)}}")
    if kind == "bounce":
        return (f"{{\\t({s},{s + 1},\\1c{YELLOW})"
                f"\\t({e},{e + 1},\\1c{WHITE})"
                f"\\t({s},{min(s + 90, e)},\\fscx126\\fscy126)"
                f"\\t({min(s + 90, e)},{min(s + 220, e)},\\fscx100\\fscy100)}}")
    if kind == "soft":
        return (f"{{\\t({s},{s + 1},\\1c{YELLOW})"
                f"\\t({e},{e + 1},\\1c{WHITE})}}")
    if kind == "neon":
        return (f"{{\\t({s},{s + 1},\\1c{CYAN})"
                f"\\t({e},{e + 1},\\1c{WHITE})"
                f"\\t({s},{pop_in},\\fscx108\\fscy108)"
                f"\\t({pop_out},{e},\\fscx100\\fscy100)}}")
    return ""


def build_ass(cues, preset_name, width, height, font, font_size, max_chars,
              max_lines, position, margin_v):
    p = PRESETS[preset_name]
    st = p["style"]
    align = ALIGN[position]
    if st.get("border", 1) == 3:            # opaque box: "outline" is the padding
        outline_w = max(6.0, round(font_size * 0.16 * st.get("outline_w", 1.0), 1))
    else:
        outline_w = max(1.0, round(font_size * 0.085 * st.get("outline_w", 1.0), 1))

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
        "MarginL, MarginR, MarginV, Encoding",
    ]
    style = (
        f"Style: Subflash,{font},{font_size},{st.get('primary', WHITE)},"
        f"{st.get('secondary', WHITE)},{st.get('outline', BLACK)},"
        f"{st.get('back', '&H80000000&')},{st.get('bold', -1)},0,0,0,100,100,0,0,"
        f"{st.get('border', 1)},{outline_w},{st.get('shadow', 0)},"
        f"{align},60,60,{margin_v},1"
    )
    events = ["", "[Events]",
              "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]

    kind = p["word"]
    for cue in cues:
        words = split_words(cue.text)
        if not words:
            continue
        timed = word_times(words, cue.start, cue.end)
        lines = wrap_words(timed, max_chars)
        for chunk in chunk_lines(lines, max_lines):
            flat = [w for line in chunk for w in line]
            if not flat:
                continue
            c_start, c_end = flat[0][1], flat[-1][2]
            if c_end - c_start < 0.08:
                c_end = c_start + 0.08
            rendered = []
            for line in chunk:
                parts = []
                for w, ws, we in line:
                    text = w.upper() if st.get("upper") else w
                    if kind == "karaoke":
                        cs = max(1, int(round((we - ws) * 100)))
                        parts.append(f"{{\\k{cs}}}{esc(text)}")
                    elif kind == "none":
                        parts.append(esc(text))
                    else:
                        parts.append(word_tags(kind, (ws - c_start) * 1000,
                                               (we - c_start) * 1000, we - ws) + esc(text))
                rendered.append(" ".join(parts))
            body = "\\N".join(rendered)
            events.append(
                f"Dialogue: 0,{ass_time(c_start)},{ass_time(c_end)},Subflash,,0,0,0,,{body}"
            )
    return "\n".join(header + [style] + events) + "\n"


# ---------------------------------------------------------------- ffmpeg

def need(binary):
    if shutil.which(binary) is None:
        sys.exit(f"subflash: {binary} not found. Install ffmpeg first "
                 f"(macOS: brew install ffmpeg, Debian/Ubuntu: sudo apt install ffmpeg).")


def probe(path):
    need("ffprobe")
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height,duration", "-of", "json", path],
        capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"subflash: ffprobe could not read {path}\n{out.stderr.strip()}")
    streams = json.loads(out.stdout or "{}").get("streams") or []
    if not streams:
        sys.exit(f"subflash: no video stream in {path}")
    s = streams[0]
    return int(s["width"]), int(s["height"]), float(s.get("duration") or 0)


def burn(video, ass_path, out_path, crf, speed, preview_at=None):
    need("ffmpeg")
    tmpdir = os.path.dirname(ass_path)
    base = os.path.basename(ass_path)
    vf = f"ass={base}"
    if preview_at is not None:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", os.path.abspath(video),
               "-ss", f"{preview_at:.3f}", "-vf", vf, "-frames:v", "1", out_path]
        subprocess.run(cmd, cwd=tmpdir, check=True)
        return
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", os.path.abspath(video), "-vf", vf,
           "-c:v", "libx264", "-preset", speed, "-crf", str(crf),
           "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", out_path]
    subprocess.run(cmd, cwd=tmpdir, check=True)


# ---------------------------------------------------------------- qa

def qa(cues, max_cps, max_line_chars):
    problems = []
    for cue in cues:
        dur = max(cue.end - cue.start, 0.001)
        cps = len(cue.text) / dur
        if cps > max_cps:
            problems.append(f"{ass_time(cue.start)}  {cps:4.1f} chars/s (over {max_cps})  "
                            f"{cue.text[:48]!r}")
        for line in cue.text.split("\n"):
            if len(line) > max_line_chars:
                problems.append(f"{ass_time(cue.start)}  {len(line)} chars on one line  "
                                f"{line[:48]!r}")
        if dur > 7:
            problems.append(f"{ass_time(cue.start)}  {dur:.1f}s on screen (over 7s)")
    for a, b in zip(cues, cues[1:]):
        if b.start < a.end - 0.001:
            problems.append(f"{ass_time(b.start)}  overlaps the previous cue")
    return problems


# ---------------------------------------------------------------- cli

def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="subflash",
        description="Burn animated, word-by-word captions onto a video from a plain .srt/.vtt. "
                    "ffmpeg only, nothing uploaded.")
    ap.add_argument("video", nargs="?", help="input video")
    ap.add_argument("captions", nargs="?", help="input .srt or .vtt")
    ap.add_argument("-o", "--out", help="output video (default: <video>-<preset>.mp4)")
    ap.add_argument("-p", "--preset", default="pop", choices=sorted(PRESETS),
                    help="caption style (default: pop)")
    ap.add_argument("--font", default="Arial", help="font family (default: Arial)")
    ap.add_argument("--size", type=int, help="font size in px (default: 7.2%% of video height)")
    ap.add_argument("--max-chars", type=int, default=24, help="max characters per line (default 24)")
    ap.add_argument("--max-lines", type=int, default=2, help="max lines on screen at once (default 2)")
    ap.add_argument("--position", default="bottom", choices=sorted(ALIGN),
                    help="where captions sit (default: bottom)")
    ap.add_argument("--margin", type=int, help="bottom/top margin in px (default: 10%% of height)")
    ap.add_argument("--crf", type=int, default=20, help="x264 quality, lower is better (default 20)")
    ap.add_argument("--speed", default="medium", help="x264 speed preset (default: medium)")
    ap.add_argument("--ass-only", metavar="PATH", help="also write the .ass file here")
    ap.add_argument("--preview", metavar="PATH", help="write a single PNG frame instead of a video")
    ap.add_argument("--check", action="store_true", help="report readability problems and exit")
    ap.add_argument("--list-presets", action="store_true", help="show presets and exit")
    ap.add_argument("--version", action="version", version=f"subflash {__version__}")
    args = ap.parse_args(argv)

    if args.list_presets:
        for name in sorted(PRESETS):
            print(f"  {name:9s} {PRESETS[name]['help']}")
        return 0

    if not args.video or not args.captions:
        ap.error("a video and a .srt/.vtt are required (or use --list-presets)")

    cues = load_captions(args.captions)

    if args.check:
        problems = qa(cues, 17.0, 42)
        print(f"{len(cues)} cues checked")
        if problems:
            print("\n".join(problems))
            return 1
        print("no readability problems found")
        return 0

    width, height, duration = probe(args.video)
    font_size = args.size or max(18, int(round(height * 0.08)))
    margin_v = args.margin if args.margin is not None else int(round(height * 0.10))

    ass = build_ass(cues, args.preset, width, height, args.font, font_size,
                    args.max_chars, args.max_lines, args.position, margin_v)

    tmpdir = tempfile.mkdtemp(prefix="subflash-")
    ass_path = os.path.join(tmpdir, "captions.ass")
    with open(ass_path, "w", encoding="utf-8") as fh:
        fh.write(ass)
    if args.ass_only:
        with open(args.ass_only, "w", encoding="utf-8") as fh:
            fh.write(ass)

    if args.preview:
        mid = cues[len(cues) // 2]
        burn(args.video, ass_path, os.path.abspath(args.preview), args.crf,
             args.speed, preview_at=(mid.start + mid.end) / 2)
        print(os.path.abspath(args.preview))
        return 0

    out = args.out or f"{os.path.splitext(args.video)[0]}-{args.preset}.mp4"
    burn(args.video, ass_path, os.path.abspath(out), args.crf, args.speed)
    print(os.path.abspath(out))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as exc:
        sys.exit(f"subflash: ffmpeg failed ({exc})")
    except KeyboardInterrupt:
        sys.exit(130)
