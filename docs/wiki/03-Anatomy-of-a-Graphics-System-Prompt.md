# 3. กายวิภาคของ System Prompt งานกราฟิก

System Prompt ที่ทำให้ AI ทำงานซ้ำได้เองต้องมี **8 ส่วน** แต่ละส่วนปิดช่องว่างที่ AI จะเติมเองหนึ่งช่อง

| # | ส่วน | ปิดช่องว่าง | ถ้าขาด AI จะ… |
|---|---|---|---|
| 1 | Trigger (frontmatter) | เมื่อไรต้องใช้ | ไม่ถูกเรียก หรือถูกเรียกผิดงาน |
| 2 | Role split | ใครทำอะไร | ทำเองแทนการเรียกโค้ด |
| 3 | Spec ที่วัดได้ | "ถูกต้อง" คืออะไร | ตีความรสนิยมเอง |
| 4 | Input contract | รับอะไร ขาดแล้วทำอย่างไร | ถามเยอะเกิน หรือเดา |
| 5 | Workflow + gates | ลำดับ และจุดตรวจ | ข้ามขั้นตรวจ |
| 6 | Decision rules | อาการ → การแก้ | แก้มั่ว เพิ่ม filter ใหม่ |
| 7 | Stop condition | เมื่อไรพอ | แก้วนไม่จบ |
| 8 | Delivery contract | ส่งอะไร พูดอะไร | อธิบายยาว ส่งไฟล์ผิด |

---

## 1. Trigger
อธิบายในหน้า [5](05-Writing-the-Trigger)

## 2. Role split — บอกตั้งแต่บรรทัดแรก
```markdown
Brain/body split: this file decides, `scripts/rolling_grade.py` executes.
Never re-implement the grade inline; always call the script so every run is identical.
```

## 3. Spec ที่วัดได้ — เปลี่ยนคำคุณศัพท์เป็นตัวเลข
คำว่า "สไตล์ฟิล์ม อบอุ่น" ไม่พอ AI แต่ละรอบจะเข้าใจต่างกัน ต้องแตกเป็นองค์ประกอบ:

```markdown
- Golden-hour warmth, cream highlights, brown-olive shadows, slightly lifted (faded) blacks.
- Watermark: wordmark ≈62% opacity + tagline bold ≈95%, centred, soft shadow.
- Brand colour reference: #996840
```
กฎ: **ทุกคำคุณศัพท์ต้องมีตัวเลขหรือไฟล์อ้างอิงรองรับ** อย่างน้อยหนึ่งอย่าง
(ตัวเลขจริงอยู่ในโค้ด — Prompt อธิบายเจตนา, โค้ดถือค่า)

## 4. Input contract — ถามให้น้อยที่สุด
```markdown
Use every image attached. If none yet, reply in one line asking the user to upload, then stop.
Optional options (only use if they said so; do not ask by default): crop, strength, ...
```
งานอัตโนมัติที่ดี **ไม่ถามสิ่งที่มีค่ามาตรฐานอยู่แล้ว** ถามเฉพาะเมื่อขาด input จริง

## 5. Workflow + gates — ลำดับตายตัว มีจุดตรวจชัด
```markdown
1. Collect inputs
2. Pass 1 — run with house defaults
3. Inspect the contact sheet   ← gate
4. Pass 2 — fix only flagged images
5. Deliver
```
Gate ต้องระบุว่า **ดูอะไร** ไม่ใช่แค่ "ตรวจสอบคุณภาพ":
```markdown
- Watermark covers the main subject (rider, bike, face, product)?
- flags contains busy_watermark_area / bright_watermark_area and the text looks weak?
```

## 6. Decision rules — ตารางอาการ → ยา
```markdown
- Subject under logo      → --wm-pos top
- Busy / weak text        → --wm-pos auto
- Too heavy on warm photo → --strength 0.7
```
จุดสำคัญ: **ยาทุกตัวคือ parameter ที่มีอยู่แล้ว** ไม่มีข้อไหนให้ AI คิดวิธีใหม่
ถ้าปัญหาใหม่ไม่มีในตาราง = สัญญาณว่าต้องอัปเดตระบบ ไม่ใช่ให้ AI แก้เฉพาะหน้า

## 7. Stop condition
```markdown
At most two passes; then deliver and offer adjustments in one line.
```
ไม่มีบรรทัดนี้ AI ที่ "อยากทำให้ดี" จะวนแก้จนผู้ใช้รอเป็นสิบนาที

## 8. Delivery contract
```markdown
Give the final JPGs (not the sheet). Reply in Thai, short: how many photos,
which ones got a non-default setting and why (one line each). Nothing else.
```
ระบุ **ภาษา, ความยาว, สิ่งที่ห้ามส่ง** — ผู้ใช้ที่ทำงานซ้ำทุกวันไม่ต้องการคำอธิบายซ้ำทุกวัน

---

## ตารางค่ามาตรฐาน (House preset)
ทุก System Prompt งานกราฟิกควรมีตาราง default ที่บอกทั้ง **ค่า** และ **เมื่อไรควรเปลี่ยน**
พร้อมคำกำกับ "change only on request" — นี่คือสิ่งที่ทำให้ชุดภาพเดือนต่อเดือนเหมือนกัน
