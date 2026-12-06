# 6. Template — System Prompt สำหรับงานกราฟิกทำซ้ำ

คัดลอกไปเป็น `skills/<name>/SKILL.md` แล้วแทนค่าใน `{ }`
คู่กับสคริปต์ที่ (1) รับหลายไฟล์ (2) ใช้ค่ามาตรฐานคงที่ (3) พิมพ์ JSON ต่อไฟล์ (4) ทำ contact sheet ได้

````markdown
---
name: {kebab-name}
description: {Brand} {output} — {measurable look/elements}, for {destination}. Use when the user
  types /{kebab-name}, or asks to {verb phrases EN} ({วลีไทย}). Do NOT use for {near-miss tasks}.
---

# /{kebab-name} — {Title}

Brain/body split: this file decides, `scripts/{engine}.py` executes.
Never re-implement the work inline; always call the script so every run is identical.
`SKILL_DIR` = the folder that contains this SKILL.md.

## Brand spec (what "correct" means)
- {Look element 1 — with a value or reference}
- {Look element 2}
- Assets: `assets/{file}` — never redraw or substitute.

## Workflow (semi-automatic)
1. **Collect inputs.** {What counts as input}. If missing, ask in one line and stop.
   Optional options — use only if the user said so; do not ask by default: {list}.
2. **Pass 1 — house defaults:**
   ```bash
   python3 SKILL_DIR/scripts/{engine}.py INPUTS... --out-dir out --sheet out/_sheet.jpg
   ```
3. **Inspect** `_sheet.jpg`. Check per item:
   - {Visual check the script cannot do}
   - {Flag name} present and the result looks {failure symptom}?
4. **Pass 2 — fix flagged items only** (max one extra pass each):
   - {Symptom} → `{--flag value}`
   - {Symptom} → `{--flag value}`
5. **Deliver.** {Files, not previews}. Reply in {language}, {length}: {what to report}. Nothing else.

## Defaults (change only on request)
| option | default | when to change |
|---|---|---|
| `{--opt}` | {value} | {rule} |

## Red-team checks
- **Drift** → fixed defaults + fixed seed.
- **{Domain failure}** → {guard}.
- **Endless tweaking** → max two passes, then deliver.

## Requirements
{runtime + install line}
````

## Checklist ก่อนใช้งานจริง

- [ ] ทุกคำคุณศัพท์ใน Brand spec มีค่าหรือไฟล์อ้างอิง
- [ ] ทุก "ยา" ใน Pass 2 เป็น parameter ที่สคริปต์มีจริง
- [ ] สคริปต์รันซ้ำด้วย input เดิม ได้ไฟล์เหมือนเดิมทุก byte (seed คงที่)
- [ ] มีกรณี "ไม่มี input" และ "input ผิดประเภท"
- [ ] มี stop condition เป็นตัวเลข
- [ ] Delivery กำหนดภาษาและความยาว
- [ ] ผ่าน `quick_validate.py` และ `claude plugin validate .`
