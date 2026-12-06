# Rolling & Co. PicStyle — `/rolling`

A Claude Skill that gives every Rolling & Co. photo the same film look as the brand's
original photos and adds the centred **ROLLING & CO. / LIFE KEEPS ROLLING.** watermark,
ready for Facebook / Instagram ads. Type `/rolling`, upload photos, get graded JPGs back.

Phone photos can also be rendered as if shot on a **full-frame Canon RP + Asahi Super-Takumar
50mm f/1.4**: real depth-of-field fall-off from a depth map, round bokeh with cat's-eye corners,
wide-open glow and the amber cast of thoriated glass.

Skill ที่ปรับโทนภาพให้เป็นสไตล์ฟิล์มแบบภาพต้นฉบับของ Rolling & Co. และใส่ลายน้ำกลางภาพอัตโนมัติ
ทุกชุดได้โทนเดียวกัน พิมพ์ `/rolling` แล้วอัปโหลดรูป

> Back to basics — bicycles, coffee & simple living. · Kamphaeng Phet, Thailand

## What it does / ทำอะไร
- **Film grade:** golden-hour warmth, cream highlights, brown-olive shadows, lifted blacks,
  soft contrast, olive greens, warm halation, fine grain, light vignette.
- **Watermark:** white wordmark (~62%) + bold tagline (~95%), soft shadow, auto-darkened
  backdrop when the area behind the logo is bright.
- **Semi-automatic:** pass 1 uses fixed house defaults; Claude then reviews a contact sheet and
  re-runs only images where the logo covers the subject or is hard to read (max one extra pass).
- **Full-frame lens emulation** (`--lens auto`: on for phone EXIF, off for camera files):
  Depth Anything V2 depth → edge-aware refine → subject kept sharp head-to-toe →
  thin-lens circle of confusion (`--subject-m`, `--dof shallow|medium|deep`) →
  layered disc bokeh with highlight energy, bright rim, cat's-eye → spherical-aberration glow,
  vignetting, thorium amber.
- Upscales small photos to 3240 px long edge; optional crops `1:1`, `4:5`, `16:9`, `9:16`, `3:2`.

## Install / ติดตั้ง

### Claude (claude.ai, desktop, mobile)
1. Download [`dist/rolling.skill`](dist/rolling.skill) (a zip of the `rolling/` folder).
2. In Claude, open Settings → Skills and upload the file
   (rename it to `rolling.zip` if the upload picker only accepts `.zip`).
   Code execution / file creation must be enabled, since the skill runs Python.
3. In a chat: type `/rolling` and attach photos.

### Claude Code — as a plugin
```bash
/plugin marketplace add ElmatadorZ/Rolling-Co-PicStyle
/plugin install rolling-co-picstyle@rolling-co
```
Plugin skills are namespaced: run it as `/rolling-co-picstyle:rolling`.
Want plain `/rolling`? Use the personal-skill install below.

### Claude Code — as a personal skill
```bash
git clone https://github.com/ElmatadorZ/Rolling-Co-PicStyle
cp -r Rolling-Co-PicStyle/skills/rolling ~/.claude/skills/rolling
```

Requires Python 3 with `numpy`, `Pillow`, `opencv-python-headless`, `onnxruntime`:
```bash
pip install numpy pillow opencv-python-headless onnxruntime
```
The depth model ([Depth Anything V2 Small](https://github.com/DepthAnything/Depth-Anything-V2),
Apache-2.0, ONNX export by [fabio-sim](https://github.com/fabio-sim/Depth-Anything-ONNX), ~99 MB)
downloads on first lens run to `~/.cache/rolling/` and is checksum-verified. Offline: set
`ROLLING_DEPTH_MODEL=/path/model.onnx` or place it in `skills/rolling/models/`. Without it the lens
falls back to a coarse heuristic depth and flags the image.

## Run the script directly / ใช้สคริปต์ตรง ๆ
```bash
python3 skills/rolling/scripts/rolling_grade.py photo1.jpg photo2.jpg \
  --out-dir out --sheet out/_sheet.jpg            # house defaults
python3 skills/rolling/scripts/rolling_grade.py photo3.jpg --wm-pos top --out-dir out
python3 skills/rolling/scripts/rolling_grade.py photo4.jpg --crop 4:5 --wm-scale 0.65 --out-dir out
# whole batch in one call, per-image settings after "@"
python3 skills/rolling/scripts/rolling_grade.py "bars.jpg@lens=on;subject_m=0.8;melt=1.0;wm_pos=top" \
  "rider.jpg@lens=on;subject_m=5" "camera_file.jpg" --out-dir out --sheet out/_sheet.jpg
# phone photo -> full-frame Takumar look, rider ~5 m away
python3 skills/rolling/scripts/rolling_grade.py phone.jpg --lens on --subject-m 5 --out-dir out
python3 skills/rolling/scripts/rolling_grade.py phone.jpg --lens on --dof deep --out-dir out
python3 skills/rolling/scripts/rolling_grade.py phone.jpg --lens on --focus 0.48,0.68 --out-dir out
```

| option | default | meaning |
|---|---|---|
| `--strength` | 1.0 | film look 0–1.5 |
| `--grain` | 0.030 | grain amount |
| `--wm-pos` | center | center / top / bottom / auto / none / `x,y` |
| `--wm-scale` | 0.55 | logo width ÷ image width |
| `--wm-opacity` | 0.62 | wordmark opacity (tagline is always boosted) |
| `--crop` | none | 1:1, 4:5, 16:9, 9:16, 3:2 |
| `--target-long` / `--no-upscale` | 3240 | output long edge |
| `--prefix` | `Rolling and Co` | output file names; `""` keeps source names |
| `--lens` | auto | auto / on / off |
| `--dof` / `--aperture` | – / 1.4 | shallow f/1.4, medium f/2.8, deep f/8 |
| `--focus` | auto | auto or `x,y` fractions on the subject |
| `--subject-m` | 4.0 | metres to subject (controls how much the scene melts) |
| `--melt` | 1.5 | blur calibration (1.0 = strict thin-lens) |
| `--cat-eye` / `--thorium` | 0.35 / 1.0 | corner bokeh squash / amber cast |

Each image prints one short JSON line (`i, out, lens, focus, wm, flags`; `--verbose` for everything).
Lens results are cached in `~/.cache/rolling/` (or `ROLLING_CACHE`): a re-run that only changes the
watermark, grade or crop takes ~2 s instead of ~7 s and is byte-identical to recomputing; changing
focus or subject distance reuses the depth map. Keys include a hash of the engine code, so editing the
code invalidates old entries. `--no-cache` disables it.

The contact sheet numbers each image and marks the focus point with a red cross, so one look is
enough to review a batch. Re-run a single image with `--index N-1` to keep its file name.

## Version
Current: **v1.5.0** — history, benchmarks and dead ends in
[docs/wiki/10-Version-History.md](docs/wiki/10-Version-History.md).

## Structure
```
.claude-plugin/        plugin.json, marketplace.json, icon.png
skills/rolling/
  SKILL.md             the brain: workflow, defaults, red-team checks
  scripts/rolling_grade.py   the body: lens -> grade -> watermark (entry point)
  scripts/takumar_lens.py    full-frame / Super-Takumar 50mm f/1.4 lens engine
  assets/rolling-logo-white.png
dist/rolling.skill     upload package for Claude apps
```

## License
Code: Apache-2.0. Depth model: Depth Anything V2 Small, Apache-2.0 (downloaded, not bundled). The Rolling & Co. name and logo are trademarks of Rolling & Co. and are
included only so the skill can watermark the brand's own photos.
