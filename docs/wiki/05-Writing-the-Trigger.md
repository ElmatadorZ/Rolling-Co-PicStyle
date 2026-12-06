# 5. เขียน Trigger ให้ AI เรียกใช้เอง

ส่วนที่ AI เห็น **ตลอดเวลา** มีแค่ frontmatter (`name` + `description`) — เนื้อหาที่เหลือจะถูกโหลดเมื่อถูกเรียกเท่านั้น
ดังนั้น description คือสิ่งเดียวที่ตัดสินว่า "บริบทนี้ใช่งานของ Skill นี้ไหม"

```yaml
---
name: rolling
description: Rolling & Co. photo look — film-style colour grade matching the brand's original
  photos plus the centred ROLLING & CO. watermark, for page ads and posts. Use when the user
  types /rolling or /Rolling, or asks to grade, apply the Rolling look, or watermark photos for
  Rolling & Co. (ปรับโทนภาพ Rolling, ใส่ลายน้ำ Rolling & Co.).
---
```

## โครง description ที่ใช้ได้ผล

```
[แบรนด์/ขอบเขต] — [ผลลัพธ์ที่จับต้องได้], for [ปลายทางงาน].
Use when [คำสั่งตรง] or [ภาษาธรรมชาติ EN] (ภาษาธรรมชาติ TH).
```

| องค์ประกอบ | เหตุผล |
|---|---|
| ชื่อแบรนด์ในประโยคแรก | กันไม่ให้ถูกเรียกกับภาพของแบรนด์อื่น |
| ผลลัพธ์เป็นรูปธรรม | AI จับคู่จากสิ่งที่ผู้ใช้ "อยากได้" ไม่ใช่ชื่อเทคนิค |
| ปลายทาง (ads, posts) | บอกบริบทการใช้งาน ช่วยตัดสินเรื่องขนาด/ครอป |
| คำสั่งตรง `/rolling` | การเรียกแบบแน่นอน |
| วลีภาษาไทย | ผู้ใช้จริงพิมพ์ไทย — ถ้าไม่มี การเรียกอัตโนมัติจะพลาด |

## กฎตามมาตรฐาน SKILL.md

- `name`: ตัวพิมพ์เล็ก, ตัวเลข, ขีดกลาง เท่านั้น → `/rolling` (ไม่ใช่ `/Rolling`)
- ชื่อโฟลเดอร์ต้องตรงกับ `name`
- description ห้ามมี `<` `>` และยาวไม่เกิน 1024 ตัวอักษร
- ตรวจด้วย `quick_validate.py` ของ skill-creator และ `claude plugin validate .` ก่อน push ทุกครั้ง

## เมื่อติดตั้งเป็น plugin
Claude Code ใส่ namespace ให้ skill ใน plugin → เรียกเป็น `/rolling-co-picstyle:rolling`
การเรียกอัตโนมัติจาก description ยังทำงานเหมือนเดิม — เขียน description ให้ดีจึงสำคัญกว่าชื่อคำสั่ง

## ระวังการเรียกเกิน
Skill ที่ทำงานกับไฟล์ไม่ควรถูกเรียกจากคำถามทั่วไป เช่น "ภาพนี้สวยไหม"
ถ้าพบว่าถูกเรียกเกิน ให้เติมขอบเขต เช่น `Do NOT use for general photo critique.`
