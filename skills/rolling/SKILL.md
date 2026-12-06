---
name: rolling
description: Rolling & Co. photo look — film-style colour grade matching the brand's original photos plus the centred ROLLING & CO. watermark, for page ads and posts. Use when the user types /rolling or /Rolling, or asks to grade, apply the Rolling look, or watermark photos for Rolling & Co. (ปรับโทนภาพ Rolling, ใส่ลายน้ำ Rolling & Co.).
---

# /rolling — Rolling & Co. Film Look + Watermark

Brain/body split: this file decides, `scripts/rolling_grade.py` executes.
Never re-implement the grade inline; always call the script so every run is identical.

## Brand look (what "correct" means)
- Golden-hour warmth, cream highlights, brown-olive shadows, slightly lifted (faded) blacks.
- Soft film contrast, gentle saturation, olive-leaning greens, warm halation around bright spots.
- Fine film grain, light vignette that pulls the eye to the road / rider.
- Watermark: white `ROLLING & CO.` (≈62% opacity) + `LIFE KEEPS ROLLING.` (bold, ≈95%) centred,
  soft shadow, auto-darkened backdrop on bright areas. Logo asset: `assets/rolling-logo-white.png`.
- Brand colour reference: #996840 (brown). Tagline: "Back to basics — bicycles, coffee & simple living".

`SKILL_DIR` = the folder that contains this SKILL.md (the skill's base directory).

## Workflow (semi-automatic)
1. **Collect inputs.** Use every image attached in the conversation (uploads folder). If none yet,
   reply in one line asking the user to upload photos, then stop.
   Optional user options (only use if they said so; do not ask by default):
   crop (`1:1`, `4:5`, `16:9`, `9:16`, `3:2`), strength, watermark position, no watermark.
2. **Pass 1 — run with house defaults** (same settings every time = repeatable look):
   ```bash
   python3 SKILL_DIR/scripts/rolling_grade.py IMG1 IMG2 ... \
     --out-dir rolling_out --sheet rolling_out/_sheet.jpg
   ```
   Each image prints a JSON line: `wm_pos, wm_busy, wm_bright, backdrop, flags`.
3. **Inspect** `_sheet.jpg` with Read (look at it — this is the "semi" step). Check per image:
   - Watermark covers the main subject (rider, bike, face, product)?
   - `flags` contains `busy_watermark_area` / `bright_watermark_area` and the text looks weak?
   - Grade broken: sky blown to white, skin badly off, image far darker/brighter than siblings?
4. **Pass 2 — fix only the flagged images** (max one extra pass per image):
   - Subject under logo → `--wm-pos top` (or `bottom`, or `x,y` fractions e.g. `0.5,0.25`).
   - Busy / weak text → `--wm-pos auto` (picks the calmest of centre/top/bottom).
   - Too heavy look on an already warm/dark photo → `--strength 0.7`; flat/hazy photo → `1.2`.
   Re-run the script for just those files with the same `--out-dir` and the same `--prefix`
   (rename to keep numbering if needed). Keep everything else at defaults.
5. **Deliver.** Give the user the final JPGs (not the sheet) with whatever file-delivery tool
   this surface has (e.g. SendUserFile / present_files; in Claude Code, report the output paths). Reply in Thai, short:
   how many photos, which ones got a non-default setting and why (one line each). Nothing else.

## Defaults (house preset — change only on request)
| option | default | note |
|---|---|---|
| `--strength` | 1.0 | 0–1.5 overall film look |
| `--grain` | 0.030 | film grain amount |
| `--wm-pos` | center | center / top / bottom / auto / none / x,y |
| `--wm-scale` | 0.55 | logo width ÷ image width (use 0.7 for 9:16, 0.65 for 1:1/4:5) |
| `--wm-opacity` | 0.62 | wordmark only; tagline is always boosted |
| `--crop` | none | centre crop before grading |
| `--target-long` | 3240 | upscales smaller photos; `--no-upscale` to keep size |
| `--prefix` | "Rolling and Co" | output `Rolling and Co 01.jpg …`; `--prefix ""` keeps source names |

## Red-team checks (failure modes this skill guards against)
- **Drift between batches** → fixed defaults + fixed `--seed`; never tweak the grade by hand.
- **Logo unreadable on sky / sun** → adaptive backdrop + bold tagline; verify on the sheet.
- **Logo hides the product/rider** → pass 2 repositioning; the script cannot see subjects, you can.
- **Over-processing a good photo** → lower `--strength` instead of adding new filters.
- **Endless tweaking** → at most two passes; then deliver and offer adjustments in one line.
- **Wrong asset** → only use `assets/rolling-logo-white.png`; never redraw the logo.

## Requirements
Python 3 with `numpy` and `Pillow` (`pip install numpy pillow --break-system-packages` if missing).
