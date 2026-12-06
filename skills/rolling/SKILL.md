---
name: rolling
description: Rolling & Co. photo look — film-style colour grade, full-frame Canon RP + Super-Takumar 50mm f/1.4 lens rendering (real depth-of-field bokeh, thorium amber) for phone photos, and the centred ROLLING & CO. watermark, for page ads and posts. Use when the user types /rolling or /Rolling, or asks to grade, apply the Rolling look, make a phone photo look full-frame, or watermark photos for Rolling & Co. (ปรับโทนภาพ Rolling, ใส่ลายน้ำ, ชัดตื้น ชัดลึก, ละลายหลังแบบฟูลเฟรม).
---

# /rolling

The script does all image work; you only decide settings and check one preview.
Never process images any other way. `SKILL_DIR` = folder of this file.

## 1. Decide per image (look once at each upload)
- **lens**: `auto` (EXIF phone → on, camera → off). No EXIF: everything sharp front-to-back /
  phone HDR look → `lens=on`; already has optical blur → keep auto.
- **subject_m** (metres to the subject; sets how much the scene melts):
  close-up detail 0.6–1 · product/bike filling frame 1.5–3 · person on road 4–8 · far figure 10–15 ·
  landscape → `lens=off`. Looking down at a nearby surface (road under bars, table under cup) → `melt=1.0`.
- **focus**: `auto` unless the subject is obvious and off-centre → `focus=x,y` (fractions).
  Close-ups: aim at a solid part (stem body, frame), never a thin cable or mount — auto often picks
  the nearest lever, so set it explicitly.
- **light**: `auto` (default) keeps the photographer's light when it is the subject — night, blue hour,
  sun in frame (golden), bright high-key — and grades everything else to the house look. JSON shows
  `light` only when it is not normal. Override only if the auto pick is visibly wrong.
- **wm_pos**: `center`; `top`/`bottom` if the logo would sit on the subject.
- User words only: ชัดตื้น→`dof=shallow`, ปานกลาง→`medium`, ชัดลึก→`deep`; crop `1:1|4:5|16:9|9:16|3:2`
  (`wm_scale=0.65`, 9:16 → `0.7`).

## 2. One call for the whole batch
```bash
python3 SKILL_DIR/scripts/rolling_grade.py \
  "a.jpg@subject_m=0.8;melt=1.0;wm_pos=top" "b.jpg@subject_m=5" "c.jpg" \
  --out-dir rolling_out --sheet rolling_out/_sheet.jpg
```
Output: one short JSON line per image (`i, out, lens, cache, focus, wm, flags`).
Lens results are cached (keyed on pixels + settings + engine code), so a re-run that changes only
`wm_*`, `strength`, `crop` is ~2 s and byte-identical; changing `focus`/`subject_m` reuses the depth map.
First lens run downloads the depth model once (~99 MB, cached).

## 3. Check `_sheet.jpg` once
Numbered thumbs, red cross = focus point. Fail an image only if: cross is off the subject ·
subject not sharp as one piece · miniature look · logo on subject/unreadable · grade far off its siblings.

## 4. Re-run only failed images, once, in one call (add `n=<number>` to keep each file name)
| symptom / flag | fix |
|---|---|
| cross off subject, `no_subject_found_check_focus` | `focus=x,y` |
| miniature look / too much melt | larger `subject_m` or `melt=1.0` |
| too little melt | smaller `subject_m` |
| `depth_fallback_check_blur` | keep if natural, else `lens=off`; tell user in one line |
| logo on subject / `busy_watermark_area` | `wm_pos=top`/`bottom`/`auto` |
| look too heavy / flat | `strength=0.7` / `1.2` |
| night/sunset/blue sky lost its light | `light=night` / `golden` / `blue` |
| logo backdrop dims the sun | move logo away from the sun (`wm_pos=x,y`, smaller `wm_scale`) |
| `no_exif_decide_lens` | already decided in step 1 — ignore |

## 5. Deliver
Final JPGs only (SendUserFile / present_files; Claude Code: paths). Reply in Thai, short:
count, which got lens / non-default settings and why (one line each). Nothing else.

## Fixed (do not change unless asked)
strength 1.0 · grain 0.030 · melt 1.5 · cat_eye 0.35 · thorium 1.0 · wm_opacity 0.62 · wm_scale 0.55 ·
target_long 3240 · prefix "Rolling and Co". Max two passes, then deliver and offer tweaks in one line.

## Requirements
`pip install numpy pillow opencv-python-headless onnxruntime --break-system-packages`.
Depth: Depth Anything V2 Small (Apache-2.0) → `~/.cache/rolling/`, or `ROLLING_DEPTH_MODEL=path`, or
`SKILL_DIR/models/`. Without it the lens uses a coarse fallback and flags the image.
