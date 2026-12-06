---
name: rolling
description: Rolling & Co. photo look — film-style colour grade, full-frame Canon RP + Super-Takumar 50mm f/1.4 lens rendering (real depth-of-field bokeh, thorium amber) for phone photos, and the centred ROLLING & CO. watermark, for page ads and posts. Use when the user types /rolling or /Rolling, or asks to grade, apply the Rolling look, make a phone photo look full-frame, or watermark photos for Rolling & Co. (ปรับโทนภาพ Rolling, ใส่ลายน้ำ, ชัดตื้น ชัดลึก, ละลายหลังแบบฟูลเฟรม).
---

# /rolling — Rolling & Co. Film Look + Takumar Lens + Watermark

Brain/body split: this file decides, the scripts execute.
- `scripts/rolling_grade.py` — the only entry point (lens → film grade → watermark).
- `scripts/takumar_lens.py` — lens engine, imported by the grade script. Do not call it separately in normal runs.
Never re-implement any step inline; always call the script so every run is identical.
`SKILL_DIR` = the folder that contains this SKILL.md (the skill's base directory).

## Brand look (what "correct" means)
- **Film:** golden-hour warmth, cream highlights, brown-olive shadows, lifted blacks, soft contrast,
  olive greens, warm halation, fine grain, light vignette.
- **Lens (reference: Canon RP + Asahi Super-Takumar 50mm f/1.4, thoriated glass):**
  - Background and foreground melt by real distance (depth map + thin-lens circle of confusion),
    never a flat blur or a cut-out "portrait mode" edge.
  - Whole subject sharp head-to-toe on one focus plane; ground at the same distance stays sharp too.
  - Round, smooth bokeh with a slightly brighter rim; cat's-eye toward the frame corners.
  - Wide-open glow (spherical aberration), optical vignetting, amber thorium cast.
- **Watermark:** white `ROLLING & CO.` (≈62%) + bold `LIFE KEEPS ROLLING.` (≈95%) centred,
  soft shadow, auto-darkened backdrop on bright areas. Asset: `assets/rolling-logo-white.png`.
- Brand colour #996840. Tagline: "Back to basics — bicycles, coffee & simple living".

## Workflow (semi-automatic)
1. **Collect inputs.** Use every image attached in the conversation. If none, ask in one line and stop.
   Use these only if the user said so (do not ask by default): crop (`1:1`, `4:5`, `16:9`, `9:16`, `3:2`),
   strength, watermark position, no watermark, depth of field
   (ชัดตื้น/ละลาย/shallow → `--dof shallow`; ปานกลาง → `medium`; ชัดลึก/deep → `--dof deep`).
2. **Look at each photo once before running** and set two things per image:
   - **Lens:** `--lens auto` (default) turns it on for phone EXIF and off for real cameras. If the
     photo has no EXIF, decide: everything sharp front-to-back, small-sensor/HDR look → `--lens on`;
     already has optical background blur → leave `auto` (stays off).
   - **Subject distance** `--subject-m` (drives how much things melt), estimated from the picture:

     | scene | `--subject-m` |
     |---|---|
     | detail close-up (handlebar, cup, logo) | 0.6–1 |
     | bike / product filling much of frame | 1.5–3 |
     | person or bike on the road, mid-frame | 4–8 |
     | small figure far down the road | 10–15 |
     | landscape, no subject | use `--lens off` |
3. **Pass 1** (group images that share settings into one call):
   ```bash
   python3 SKILL_DIR/scripts/rolling_grade.py IMG1 IMG2 ... --subject-m 5 \
     --out-dir rolling_out --sheet rolling_out/_sheet.jpg
   ```
   Each image prints a JSON line: `lens, camera, phone, focus, subject_area, max_coc_px, depth,
   wm_*, flags`. First lens run downloads the depth model (~99 MB, GitHub, cached).
4. **Inspect** `_sheet.jpg` with Read (the "semi" step). Check per image:
   - Focus landed on the intended subject? (`focus` = x,y fractions; compare with the picture.)
   - Subject sharp as one piece, no halo or blurred head/wheels at its edge?
   - Blur amount believable for a 50mm on full frame (not a miniature/tilt-shift look)?
   - Watermark over the subject / unreadable? Grade broken (blown sky, far off from siblings)?
5. **Pass 2 — fix only failing images** (max one extra pass each), using these fixes only:
   - Wrong focus or `no_subject_found_check_focus` → `--focus x,y` on the subject's body.
   - Miniature look / too much melt → larger `--subject-m` (or `--melt 1.0`); too little → smaller.
     Close-ups looking down at a nearby surface (road under handlebar, table under cup): `--melt 1.0`,
     because that background is not at infinity.
   - `depth_fallback_check_blur` → depth model unavailable; keep result only if it looks natural,
     else `--lens off`, and tell the user in one line.
   - Subject under logo → `--wm-pos top|bottom|x,y`; busy/weak text → `--wm-pos auto`.
   - Look too heavy → `--strength 0.7`; flat/hazy → `1.2`.
   Re-run only those files with the same `--out-dir` and `--prefix`.
6. **Deliver.** Final JPGs only (not the sheet), via this surface's file tool (SendUserFile /
   present_files; in Claude Code report paths). Reply in Thai, short: how many photos, which got
   the lens and which non-default settings and why (one line each). Nothing else.

## Defaults (house preset — change only on request or by the rules above)
| option | default | note |
|---|---|---|
| `--lens` | auto | auto / on / off |
| `--dof` / `--aperture` | — / 1.4 | shallow 1.4, medium 2.8, deep 8 |
| `--focus` | auto | auto = upright object over the ground, centre-weighted; or `x,y` |
| `--subject-m` | 4.0 | metres to the focused subject |
| `--melt` | 1.5 | compensates depth-model range compression; 1.0 = strict physics |
| `--cat-eye` | 0.35 | corner bokeh squash |
| `--thorium` | 1.0 | amber cast, only when the lens is on |
| `--strength` | 1.0 | film look 0–1.5 |
| `--grain` | 0.030 | |
| `--wm-pos` / `--wm-scale` / `--wm-opacity` | center / 0.55 / 0.62 | scale 0.7 for 9:16, 0.65 for 1:1, 4:5 |
| `--crop` | none | |
| `--target-long` | 3240 | `--no-upscale` keeps size |
| `--prefix` | "Rolling and Co" | `--prefix ""` keeps source names |

## Red-team checks
- **Drift** → fixed defaults + fixed seed; never tweak by hand.
- **Fake "portrait mode" cut-out** → depth-layered rendering + edge-aware depth; check the subject edge.
- **Blurring a real camera photo twice** → `--lens auto` keeps camera files off; don't force `on` without reason.
- **Miniature look** → wrong `--subject-m`; distance controls melt, not a blur slider.
- **Focus on the wrong thing** → verify `focus` on the sheet; the script cannot know intent, you can.
- **Logo unreadable / hides subject** → backdrop + reposition.
- **Endless tweaking** → max two passes, then deliver and offer adjustments in one line.

## Requirements
Python 3, `numpy`, `Pillow`, `opencv-python-headless`, `onnxruntime`
(`pip install numpy pillow opencv-python-headless onnxruntime --break-system-packages`).
Depth model: Depth Anything V2 Small (Apache-2.0), auto-downloaded to `~/.cache/rolling/`;
or set `ROLLING_DEPTH_MODEL=/path/model.onnx`, or put it in `SKILL_DIR/models/`.
Without it the lens falls back to a coarse heuristic depth and flags the image.
