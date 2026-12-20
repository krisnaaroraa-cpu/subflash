# subflash

**Burn word-by-word animated captions onto any video from a plain `.srt`, in one command, with ffmpeg only.**

The word timing is estimated from the subtitle's line timing, not from word-level transcriber data, so it lands close to the voice rather than frame-exact.

![subflash demo](assets/demo.gif)

No account. No API key. No upload. No watermark. Your footage never leaves your machine.

```bash
subflash talk.mp4 talk.srt -o talk-captioned.mp4 --preset pop
```

## What it does

Caption tools usually want a monthly subscription and a copy of your raw footage. subflash takes the subtitle file you already have and burns styled captions onto the video, with the active word lighting up as it is spoken.

- **6 presets** - pop, karaoke, bounce, box, minimal, neon
- **No model download** - word timing is estimated from your line timing, so it runs in seconds
- **Auto wrap** - long lines are split into readable 1-2 line chunks instead of running off the frame
- **Readability check** - `--check` flags captions that are too fast, too long or overlapping before you render
- **Writes the `.ass`** - `--ass-only` gives you the styled subtitle file if you would rather finish in Premiere, Resolve or Final Cut

## Install

Needs Python 3.8+ and ffmpeg.

```bash
# ffmpeg
brew install ffmpeg                 # macOS
sudo apt install ffmpeg             # Debian / Ubuntu
winget install Gyan.FFmpeg          # Windows

# subflash
pipx install git+https://github.com/krisnaaroraa-cpu/subflash.git
```

No install wanted? Run it straight from the repo:

```bash
git clone https://github.com/krisnaaroraa-cpu/subflash.git
python3 subflash/subflash.py talk.mp4 talk.srt -o out.mp4
```

## Presets

![presets](assets/presets.png)

| Preset | Look |
| --- | --- |
| `pop` | bold uppercase, the active word turns yellow and pops |
| `karaoke` | classic karaoke fill, words light up as they are spoken |
| `bounce` | active word jumps up in size, then settles |
| `box` | white text on a solid black box, no per-word effect |
| `minimal` | clean sentence case, soft shadow, colour shift only |
| `neon` | glowing cyan highlight on a soft shadow |

```bash
subflash talk.mp4 talk.srt --list-presets
```

## Options

| Flag | Default | What it does |
| --- | --- | --- |
| `-o, --out` | `<video>-<preset>.mp4` | output file |
| `-p, --preset` | `pop` | caption style |
| `--font` | `Arial` | font family (must be installed on your machine) |
| `--size` | 8% of video height | font size in px |
| `--max-chars` | `24` | max characters per line |
| `--max-lines` | `2` | max lines on screen at once |
| `--position` | `bottom` | `bottom`, `center` or `top` |
| `--margin` | 10% of height | distance from the edge in px |
| `--crf` | `20` | x264 quality, lower is better |
| `--speed` | `medium` | x264 speed preset |
| `--ass-only PATH` | - | also write the `.ass` file |
| `--preview PATH` | - | render one PNG frame instead of a whole video |
| `--check` | - | report readability problems and exit |

Examples:

```bash
# a vertical short, bigger text, tighter wrap
subflash clip.mp4 clip.srt -o clip-captioned.mp4 --preset karaoke --size 84 --max-chars 18

# just look at one frame before committing to a render
subflash clip.mp4 clip.srt --preview frame.png --preset neon

# check the captions first
subflash clip.mp4 clip.srt --check
```

## How the word timing works

An `.srt` only tells you when a whole line is on screen, not when each word is spoken. subflash spreads the cue's duration across its words by word length, so the highlight lands close to the voice. It is an estimate, and it is honest about that: for frame-exact highlighting you need word-level timings from your transcriber, which this does not read yet.

## Readability check

```
$ subflash talk.mp4 talk.srt --check
5 cues checked
0:00:02.40  17.5 chars/s (over 17.0)  'Plain srt in, animated captions out'
```

Over 17 characters a second, or more than 42 characters on a line, and viewers stop reading. `--check` catches it before you render.

## What it does not do

- **It does not transcribe.** There is no speech recognition in here. Bring your own `.srt` or `.vtt`.
- **It does not know exact word timing.** It estimates it from line timing, so a highlight can drift on fast or uneven speech.
- **It does not reframe.** No automatic 9:16 crop, no subject tracking. Crop first, then caption.
- **It does not do speaker colours or animations per character.** Six whole-line presets, that is it.
- **It does not keep captions editable in the output.** They are burned into the pixels; keep the original if you might re-edit.
- **It needs libass.** The default ffmpeg builds from Homebrew, apt and winget all include it; some minimal builds do not.
- **It needs the font.** `--font` must be installed on your machine, otherwise ffmpeg substitutes one.

## Made by

Raaghav Arora, video editor and 3D artist in Kanpur, India.
Portfolio: [krisnaaroraa-cpu.github.io](https://krisnaaroraa-cpu.github.io/) - GitHub: [krisnaaroraa-cpu](https://github.com/krisnaaroraa-cpu).

Demo footage: Big Buck Bunny, (c) Blender Foundation, CC BY 3.0.

MIT licence.
