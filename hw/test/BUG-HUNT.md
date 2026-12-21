# Bug Hunt · VoiceOfCustomer (`BUG_MODE=1`)

รันชุดทดสอบเดียวกับ [TEST-REPORT.md](TEST-REPORT.md) (73 TC · ไม่แก้สคริปต์) กับเว็บที่ตั้ง `BUG_MODE=1` · 2026-12-21 · ใช้ [e2e/bughunt.sh](e2e/bughunt.sh) ซึ่งตั้งค่า รัน แล้วคืน `BUG_MODE=0`

- ลำดับ: รันและสรุปข้อที่ไม่ผ่านจากผลรันก่อน (หัวข้อ 1–2) **แล้วจึงเปิด** `docs/BUGS-SECRET.md` เพื่อเทียบ (หัวข้อ 3)
- ความโปร่งใส: `BUGS-SECRET.md` ถูกเขียนไว้ตั้งแต่ขั้นสร้างเว็บ (commit `0e84362`) โดย AI ตัวเดียวกับที่เขียนชุดทดสอบนี้ · ชุดทดสอบออกแบบจากกติกา R1–R4 และ G1–G12 ในโจทย์ ([TEST-PLAN.md](TEST-PLAN.md) ทำก่อนการรันนี้ และผ่านการตรวจไขว้จาก Codex แล้ว)
- หลักฐาน: [evidence/bughunt/](evidence/bughunt/) · `bug-mode.txt` (ค่าในคอนเทนเนอร์ตอนรัน = `BUG_MODE=1`) · `run-bug1.json` · `run-bug1.txt` · GIF ของข้อที่ไม่ผ่าน 4 ไฟล์ใน `gif/` (`gif-sizes.txt`)

## 1. ผลรวม

| | จำนวน |
|---|---:|
| รัน | 73 |
| ผ่าน | 69 |
| **ไม่ผ่าน** | **4** |

## 2. ข้อที่ไม่ผ่าน (สรุปจากผลรันก่อนเปิด BUGS-SECRET)

| TC | ชื่อ | ผล | วินาที | GIF | หมายเหตุ |
|---|---|---|---:|---|---|
| `TC-R1-2` | "[[neg:80]] ส่งช้า" → ALERT | **ไม่ผ่าน** | 5.0 | [TC-R1-2.gif](evidence/bughunt/gif/TC-R1-2.gif) | Error: [2mexpect([22m[31mreceived[39m[2m).[22mtoBe[2m([22m[32mexpected[39m[2m) // Object.is equality[22m |
| `TC-R3-2` | "[[pos:50]] ใช้ได้" → OK | **ไม่ผ่าน** | 5.0 | [TC-R3-2.gif](evidence/bughunt/gif/TC-R3-2.gif) | Error: [2mexpect([22m[31mreceived[39m[2m).[22mtoBe[2m([22m[32mexpected[39m[2m) // Object.is equality[22m |
| `TC-R3-5` | "[[neu:50]] ใช้ได้" → OK | **ไม่ผ่าน** | 5.0 | [TC-R3-5.gif](evidence/bughunt/gif/TC-R3-5.gif) | Error: [2mexpect([22m[31mreceived[39m[2m).[22mtoBe[2m([22m[32mexpected[39m[2m) // Object.is equality[22m |
| `TC-R4-2` | "ดีๆ" → OK | **ไม่ผ่าน** | 5.0 | [TC-R4-2.gif](evidence/bughunt/gif/TC-R4-2.gif) | Error: [2mexpect([22m[31mreceived[39m[2m).[22mtoBe[2m([22m[32mexpected[39m[2m) // Object.is equality[22m |

| กลุ่ม | TC | อาการ | กติกาที่น่าจะผิด |
|---|---|---|---|
| A | TC-R1-2 | `[[neg:80]]` ได้ `WARN` ต้อง `ALERT` · `neg:81` ยังได้ `ALERT` (TC-R1-3 ผ่าน) | R1 ขอบ `conf_pct ≥ 80` ถูกเลื่อนเป็น 81 |
| B | TC-R3-2 · TC-R3-5 | `[[pos:50]]` และ `[[neu:50]]` ได้ `WARN` ต้อง `OK` · ค่า 49 และ 51 ถูก | R3 ขอบ `conf_pct < 50` ถูกเลื่อนเป็น `< 51` |
| C | TC-R4-2 | `ดีๆ` (3 ตัวอักษร) ได้ `INVALID` ต้อง `OK` · `ดี` (2) ถูก · `ดีนะ` (4) ถูก | R4 ขอบความยาว `L < 3` ถูกเลื่อนเป็น `< 4` |

ทั้ง 4 ข้อเป็น **เว็บผิด** (ผลที่คาดตรงกับกติกาในโจทย์ · ข้อเดียวกันผ่านเมื่อ `BUG_MODE=0`) · G1–G12 และ TC ระบบผ่านทั้งหมด

## 3. เทียบกับ BUGS-SECRET.md (เปิดหลังสรุปหัวข้อ 2)

| บั๊กใน BUGS-SECRET | กติกา | TC ที่ควรจับได้ | จับได้ด้วย | ตรงกับกลุ่ม |
|---|---|---|---|---|
| BUG-01 | R1 (`≥ 80` → `≥ 81`) | TC-R1-2 | TC-R1-2 | A ✅ |
| BUG-02 | R3 (`< 50` → `< 51`) | TC-R3-2 · TC-R3-5 | TC-R3-2 · TC-R3-5 | B ✅ |
| BUG-03 | R4 (`L < 3` → `L < 4`) | TC-R4-2 | TC-R4-2 | C ✅ |

**จับได้ 3 จาก 3** · ไม่มีข้อไม่ผ่านที่อยู่นอก BUGS-SECRET (ไม่มี false positive) · หลังรัน `bughunt.sh` คืนเว็บเป็น `BUG_MODE=0` แล้ว
