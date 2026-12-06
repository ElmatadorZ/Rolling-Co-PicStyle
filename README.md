# Rolling & Co. PicStyle — `/rolling`

A Claude Skill that gives every Rolling & Co. photo the same film look as the brand's
original photos and adds the centred **ROLLING & CO. / LIFE KEEPS ROLLING.** watermark,
ready for Facebook / Instagram ads. Type `/rolling`, upload photos, get graded JPGs back.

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

Requires Python 3 with `numpy` and `Pillow` (`pip install numpy pillow`).

## Run the script directly / ใช้สคริปต์ตรง ๆ
```bash
python3 skills/rolling/scripts/rolling_grade.py photo1.jpg photo2.jpg \
  --out-dir out --sheet out/_sheet.jpg            # house defaults
python3 skills/rolling/scripts/rolling_grade.py photo3.jpg --wm-pos top --out-dir out
python3 skills/rolling/scripts/rolling_grade.py photo4.jpg --crop 4:5 --wm-scale 0.65 --out-dir out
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

Each image prints a JSON line (`wm_pos`, `wm_busy`, `wm_bright`, `backdrop`, `flags`) that the
skill uses to decide on a second pass.

## Structure
```
.claude-plugin/        plugin.json, marketplace.json, icon.png
skills/rolling/
  SKILL.md             the brain: workflow, defaults, red-team checks
  scripts/rolling_grade.py   the body: grade + watermark engine
  assets/rolling-logo-white.png
dist/rolling.skill     upload package for Claude apps
```

## License
Code: Apache-2.0. The Rolling & Co. name and logo are trademarks of Rolling & Co. and are
included only so the skill can watermark the brand's own photos.
