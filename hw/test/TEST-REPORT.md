# Test Report · VoiceOfCustomer (แทร็ก B ข้อ 2)

ป้ายเครื่อง `hw-74b-2s9utb` · รันตาม [TEST-PLAN.md](TEST-PLAN.md) (73 TC หลังตรวจไขว้) · เว็บโหมดจำลอง `BUG_MODE=0` จาก commit `1f37345` (build stamp บนหน้าเว็บ) · เริ่ม 2026-12-21 11:19:56Z · ใช้เวลา 7.7 นาที · Playwright 1.66.1 · 1 worker

- ผลดิบ: [evidence/runs/run-bug0.json](evidence/runs/run-bug0.json) (Playwright JSON) · [run-bug0.txt](evidence/runs/run-bug0.txt) (ผลแบบ list) · ขนาด GIF: [gif-sizes.txt](evidence/runs/gif-sizes.txt)
- สคริปต์: [e2e/](e2e/) (`specs/01-rules` · `02-common` · `03-system`) · รันซ้ำ: `cd hw/test/e2e && npm i && npx playwright test && bash to-gif.sh`
- GIF: `hw/evidence/gif/TC-*.gif` 73 ไฟล์ รวม 32.9 MB · ใหญ่สุด 2.40 MB (TC-SYS-3) · ยาวสุด 19.0 วินาที (TC-SYS-4 อัดจาก 58.2 วินาทีด้วยความเร็ว ×3.07 · TC-SYS-2 จาก 31.1 วินาที ×1.64) · ข้ออื่นความเร็วจริง

## 1. สรุป

| | จำนวน |
|---|---:|
| Test Case ในแผน | 73 |
| รันแล้ว | 73 |
| ผ่าน | **73** |
| ไม่ผ่าน | 0 |
| P1 ผ่าน | 57 / 57 |

## 2. เทียบ Exit Criteria

| # | เกณฑ์ | ผล | ผ่าน |
|---|---|---|---|
| EC-1 | รัน 73 จาก 73 | 73 จาก 73 | ✅ |
| EC-2 | ผ่าน ≥ 95% และ P1 ผ่าน 100% | 100% · P1 57/57 | ✅ |
| EC-3 | ข้อบกพร่องรุนแรงสูงที่เปิดอยู่ = 0 | 0 (ไม่พบเว็บผิด) | ✅ |
| EC-4 | `BUG_MODE=1` จับได้ ≥ 3 จาก 3 | 3 จาก 3 · ดู [BUG-HUNT.md](BUG-HUNT.md) | ✅ |
| EC-5 | GIF 73 ไฟล์ · ≤ 3 MB · ≤ 20 วินาที | 73 ไฟล์ · สูงสุด 2.40 MB · 19.0 วินาที | ✅ |

## 3. ข้อที่ไม่ผ่านระหว่างทาง และการจัดสาเหตุ

รอบที่นับผลผ่านทุกข้อ · ก่อนหน้านั้นมีข้อไม่ผ่าน 2 ครั้ง ทั้งสองเป็น **สคริปต์ผิด** ไม่มี **เว็บผิด** หรือ **แผนผิด**

| ครั้ง | TC | อาการ | สาเหตุ | ประเภท | การแก้ |
|---|---|---|---|---|---|
| 1 | (สำรวจ CH-1 ข้อ 3) | `admin1` เรียก `POST /api/submit` ได้ `201` แทน 403 | สคริปต์สำรวจเปลี่ยนบัญชีโดยไม่ออกจากระบบ หน้า `/login` จึงพาไป `/submit` ด้วย session ของ `staff1` | สคริปต์ผิด | สำรวจรอบใหม่โดยเรียก `/api/logout` ก่อน ได้ `403` ([EXPLORATION.md](EXPLORATION.md)) · `login()` ใน e2e ล้าง cookie ทุกครั้ง |
| 2 | TC-SYS-5 (รอบลอง) | `Expected pattern: …T…Z` · `Received: "hw-74b-2s9utb\|mock\|1f37345\|2026-12-21 11:17:39 UTC"` | สคริปต์คาดเวลาแบบ ISO `…Z` อย่างเดียว เว็บแสดง `YYYY-MM-DD HH:MM:SS UTC` ซึ่งยังเป็นเวลา UTC ตาม FR-13 | สคริปต์ผิด | regex รับทั้ง `T…Z` และ ` … UTC` · รอบนับผลผ่าน |

## 4. ผลรายข้อ

| TC | ชื่อ | ผล | วินาที | GIF | หมายเหตุ |
|---|---|---|---:|---|---|
| `TC-R1-1` | "[[neg:79]] ส่งช้า" → WARN | ผ่าน | 5.0 | [TC-R1-1.gif](../evidence/gif/TC-R1-1.gif) |  |
| `TC-R1-2` | "[[neg:80]] ส่งช้า" → ALERT | ผ่าน | 5.0 | [TC-R1-2.gif](../evidence/gif/TC-R1-2.gif) |  |
| `TC-R1-3` | "[[neg:81]] ส่งช้า" → ALERT | ผ่าน | 5.0 | [TC-R1-3.gif](../evidence/gif/TC-R1-3.gif) |  |
| `TC-R2-1` | "[[q:10]] มีสีดำไหม" → WARN | ผ่าน | 5.0 | [TC-R2-1.gif](../evidence/gif/TC-R2-1.gif) |  |
| `TC-R2-2` | "[[q:99]] มีสีดำไหม" → WARN | ผ่าน | 5.0 | [TC-R2-2.gif](../evidence/gif/TC-R2-2.gif) |  |
| `TC-R3-1` | "[[pos:49]] ใช้ได้" → WARN | ผ่าน | 5.0 | [TC-R3-1.gif](../evidence/gif/TC-R3-1.gif) |  |
| `TC-R3-2` | "[[pos:50]] ใช้ได้" → OK | ผ่าน | 5.0 | [TC-R3-2.gif](../evidence/gif/TC-R3-2.gif) |  |
| `TC-R3-3` | "[[pos:51]] ใช้ได้" → OK | ผ่าน | 5.0 | [TC-R3-3.gif](../evidence/gif/TC-R3-3.gif) |  |
| `TC-R3-4` | "[[neu:49]] ใช้ได้" → WARN | ผ่าน | 5.0 | [TC-R3-4.gif](../evidence/gif/TC-R3-4.gif) |  |
| `TC-R3-5` | "[[neu:50]] ใช้ได้" → OK | ผ่าน | 5.0 | [TC-R3-5.gif](../evidence/gif/TC-R3-5.gif) |  |
| `TC-R3-6` | "[[neu:51]] ใช้ได้" → OK | ผ่าน | 4.9 | [TC-R3-6.gif](../evidence/gif/TC-R3-6.gif) |  |
| `TC-R4-1` | "ดี" → INVALID | ผ่าน | 5.0 | [TC-R4-1.gif](../evidence/gif/TC-R4-1.gif) |  |
| `TC-R4-2` | "ดีๆ" → OK | ผ่าน | 5.0 | [TC-R4-2.gif](../evidence/gif/TC-R4-2.gif) |  |
| `TC-R4-3` | "ดีนะ" → OK | ผ่าน | 5.0 | [TC-R4-3.gif](../evidence/gif/TC-R4-3.gif) |  |
| `TC-R4-4` | "[[xx:90]] ส่งช้า" → INVALID | ผ่าน | 5.0 | [TC-R4-4.gif](../evidence/gif/TC-R4-4.gif) |  |
| `TC-PRI-1` | "[[neg:95]] แย" → INVALID | ผ่าน | 5.0 | [TC-PRI-1.gif](../evidence/gif/TC-PRI-1.gif) |  |
| `TC-MOCK-1` | "สินค้าถึงแล้ว" → OK | ผ่าน | 5.0 | [TC-MOCK-1.gif](../evidence/gif/TC-MOCK-1.gif) |  |
| `TC-PRI-2` | "[[pos:30]] ดี" → INVALID | ผ่าน | 5.0 | [TC-PRI-2.gif](../evidence/gif/TC-PRI-2.gif) |  |
| `TC-G1-1` | empty text → rejected, 0 rows | ผ่าน | 3.9 | [TC-G1-1.gif](../evidence/gif/TC-G1-1.gif) |  |
| `TC-G1-2` | 1 then 2 lines → accepted, 3 rows | ผ่าน | 5.0 | [TC-G1-2.gif](../evidence/gif/TC-G1-2.gif) |  |
| `TC-G1-3` | 29 then 30 lines → accepted, 59 rows | ผ่าน | 6.1 | [TC-G1-3.gif](../evidence/gif/TC-G1-3.gif) |  |
| `TC-G1-4` | 31 lines → rejected, 0 rows | ผ่าน | 3.9 | [TC-G1-4.gif](../evidence/gif/TC-G1-4.gif) |  |
| `TC-G2-1` | ก × 499 → accepted | ผ่าน | 5.0 | [TC-G2-1.gif](../evidence/gif/TC-G2-1.gif) |  |
| `TC-G2-2` | ก × 500 → accepted | ผ่าน | 5.0 | [TC-G2-2.gif](../evidence/gif/TC-G2-2.gif) |  |
| `TC-G2-5` | [[pos:90]] + ก × 500 → accepted | ผ่าน | 5.0 | [TC-G2-5.gif](../evidence/gif/TC-G2-5.gif) |  |
| `TC-G2-3` | ก × 501 + 1 normal line → whole batch rejected | ผ่าน | 3.9 | [TC-G2-3.gif](../evidence/gif/TC-G2-3.gif) |  |
| `TC-G2-4` | text · blank line · text → whole batch rejected | ผ่าน | 3.9 | [TC-G2-4.gif](../evidence/gif/TC-G2-4.gif) |  |
| `TC-G2-6` | "ก" (1) and "กก" (2) → accepted, both INVALID | ผ่าน | 5.0 | [TC-G2-6.gif](../evidence/gif/TC-G2-6.gif) |  |
| `TC-G3-1` | urgent 4 → accepted, data-urgent=true | ผ่าน | 5.0 | [TC-G3-1.gif](../evidence/gif/TC-G3-1.gif) |  |
| `TC-G3-2` | urgent 5 → accepted, data-urgent=true | ผ่าน | 5.0 | [TC-G3-2.gif](../evidence/gif/TC-G3-2.gif) |  |
| `TC-G3-3` | urgent 6 → rejected, 0 rows | ผ่าน | 4.0 | [TC-G3-3.gif](../evidence/gif/TC-G3-3.gif) |  |
| `TC-G4-1` | normal 10 + urgent 5+5 while paused → UUUUNUUUUNUUNNNNNNNN | ผ่าน | 5.2 | [TC-G4-1.gif](../evidence/gif/TC-G4-1.gif) |  |
| `TC-G4-2` | urgent 5+5 only while paused → seq 1-10 urgent in received order | ผ่าน | 5.1 | [TC-G4-2.gif](../evidence/gif/TC-G4-2.gif) |  |
| `TC-G5-1` | "[[pos:90]] ทดสอบ fail2" → OK after 3 attempts | ผ่าน | 6.0 | [TC-G5-1.gif](../evidence/gif/TC-G5-1.gif) |  |
| `TC-G5-2` | "ทดสอบ poison" + 2 normal → ERROR/3, others OK | ผ่าน | 6.0 | [TC-G5-2.gif](../evidence/gif/TC-G5-2.gif) |  |
| `TC-G6-1` | paused, 199 normal queued → all accepted | ผ่าน | 4.4 | [TC-G6-1.gif](../evidence/gif/TC-G6-1.gif) |  |
| `TC-G6-2` | 199 queued + 1 → accepted (200) | ผ่าน | 4.5 | [TC-G6-2.gif](../evidence/gif/TC-G6-2.gif) |  |
| `TC-G6-3` | 200 queued + 1 → 429 Retry-After 60 | ผ่าน | 4.5 | [TC-G6-3.gif](../evidence/gif/TC-G6-3.gif) |  |
| `TC-G6-4` | 200 queued + 9 → 429 Retry-After 120 | ผ่าน | 4.5 | [TC-G6-4.gif](../evidence/gif/TC-G6-4.gif) |  |
| `TC-G6-5` | 200 queued + urgent 5 → accepted (urgent not counted) | ผ่าน | 4.5 | [TC-G6-5.gif](../evidence/gif/TC-G6-5.gif) |  |
| `TC-G8-1` | reason 9 chars → rejected, status unchanged | ผ่าน | 5.2 | [TC-G8-1.gif](../evidence/gif/TC-G8-1.gif) |  |
| `TC-G8-2` | reason 10 chars → accepted | ผ่าน | 5.2 | [TC-G8-2.gif](../evidence/gif/TC-G8-2.gif) |  |
| `TC-G8-3` | reason 11 chars, then override again → original kept, 2 history rows | ผ่าน | 6.6 | [TC-G8-3.gif](../evidence/gif/TC-G8-3.gif) |  |
| `TC-G8-4` | 9 chars + 5 trailing spaces → rejected | ผ่าน | 5.2 | [TC-G8-4.gif](../evidence/gif/TC-G8-4.gif) |  |
| `TC-G8-5` | staff1 override API → 403, no override button | ผ่าน | 6.2 | [TC-G8-5.gif](../evidence/gif/TC-G8-5.gif) |  |
| `TC-G9-1` | INVALID 2 → NA | ผ่าน | 5.1 | [TC-G9-1.gif](../evidence/gif/TC-G9-1.gif) |  |
| `TC-G9-2` | OK 3 + WARN 2 + INVALID 3 → 60.0 | ผ่าน | 5.1 | [TC-G9-2.gif](../evidence/gif/TC-G9-2.gif) |  |
| `TC-G9-4` | OK 1 + WARN 15 → 6.3 | ผ่าน | 5.1 | [TC-G9-4.gif](../evidence/gif/TC-G9-4.gif) |  |
| `TC-G9-6` | OK 1 + WARN 8 → 11.1 (round down) | ผ่าน | 5.1 | [TC-G9-6.gif](../evidence/gif/TC-G9-6.gif) |  |
| `TC-G9-7` | OK 1 + WARN 23 → 4.2 (round up) | ผ่าน | 5.1 | [TC-G9-7.gif](../evidence/gif/TC-G9-7.gif) |  |
| `TC-G10-1` | OK 82 + WARN 55 → 59.9 red | ผ่าน | 8.6 | [TC-G10-1.gif](../evidence/gif/TC-G10-1.gif) |  |
| `TC-G10-2` | OK 3 + WARN 2 → 60.0 none | ผ่าน | 5.1 | [TC-G10-2.gif](../evidence/gif/TC-G10-2.gif) |  |
| `TC-G10-3` | OK 83 + WARN 55 → 60.1 none | ผ่าน | 8.5 | [TC-G10-3.gif](../evidence/gif/TC-G10-3.gif) |  |
| `TC-G9-3` | OK 3 + WARN 2, override 1 OK → ALERT → 40.0 red | ผ่าน | 5.2 | [TC-G9-3.gif](../evidence/gif/TC-G9-3.gif) |  |
| `TC-G9-5` | staff1 OK 2 · staff2 WARN 1 → units not mixed | ผ่าน | 6.3 | [TC-G9-5.gif](../evidence/gif/TC-G9-5.gif) |  |
| `TC-G11-1` | CSV header and numbers match report-row | ผ่าน | 6.3 | [TC-G11-1.gif](../evidence/gif/TC-G11-1.gif) |  |
| `TC-G12-1` | staff2 does not see U1 items | ผ่าน | 5.1 | [TC-G12-1.gif](../evidence/gif/TC-G12-1.gif) |  |
| `TC-G12-2` | admin1 submit and override APIs → 403 | ผ่าน | 6.2 | [TC-G12-2.gif](../evidence/gif/TC-G12-2.gif) |  |
| `TC-G12-3` | staff1 opens /telemetry → /login or 403 | ผ่าน | 3.9 | [TC-G12-3.gif](../evidence/gif/TC-G12-3.gif) |  |
| `TC-G12-4` | landing page per role | ผ่าน | 4.1 | [TC-G12-4.gif](../evidence/gif/TC-G12-4.gif) |  |
| `TC-AUTH-1` | wrong password → stays on /login with error | ผ่าน | 3.9 | [TC-AUTH-1.gif](../evidence/gif/TC-AUTH-1.gif) |  |
| `TC-AUTH-2` | logout → /results sends back to /login | ผ่าน | 3.9 | [TC-AUTH-2.gif](../evidence/gif/TC-AUTH-2.gif) |  |
| `TC-SYS-1` | 30 items final within 60 s on 2 upstreams | ผ่าน | 6.3 | [TC-SYS-1.gif](../evidence/gif/TC-SYS-1.gif) |  |
| `TC-SYS-2` | stop mock-ai-1, wait 10 s, 20 items → no ERROR | ผ่าน | 30.1 | [TC-SYS-2.gif](../evidence/gif/TC-SYS-2.gif) |  |
| `TC-SYS-3` | 300 items → one page, newest first | ผ่าน | 15.7 | [TC-SYS-3.gif](../evidence/gif/TC-SYS-3.gif) |  |
| `TC-SYS-4` | stopped mock-ai-1 shows down, other up, pending back to 0 | ผ่าน | 57.1 | [TC-SYS-4.gif](../evidence/gif/TC-SYS-4.gif) |  |
| `TC-SYS-5` | /api/health ok and build-stamp on every page | ผ่าน | 5.3 | [TC-SYS-5.gif](../evidence/gif/TC-SYS-5.gif) |  |
| `TC-SYS-6` | test API without X-Test-Key → refused, data kept | ผ่าน | 5.1 | [TC-SYS-6.gif](../evidence/gif/TC-SYS-6.gif) |  |
| `TC-SYS-7` | NGINX without key / wrong key → 401, not forwarded | ผ่าน | 5.1 | [TC-SYS-7.gif](../evidence/gif/TC-SYS-7.gif) |  |
| `TC-SYS-8` | items survive restart of web and db | ผ่าน | 5.5 | [TC-SYS-8.gif](../evidence/gif/TC-SYS-8.gif) |  |
| `TC-FLT-1` | actionable tab → ALERT then WARN | ผ่าน | 5.0 | [TC-FLT-1.gif](../evidence/gif/TC-FLT-1.gif) |  |
| `TC-MODEL-1` | adapter hash and 200 hidden predictions per model | ผ่าน | 4.9 | [TC-MODEL-1.gif](../evidence/gif/TC-MODEL-1.gif) |  |
| `TC-SYS-9` | dispatcher API without / with wrong X-Test-Key → refused, dispatcher keeps running | ผ่าน | 6.2 | [TC-SYS-9.gif](../evidence/gif/TC-SYS-9.gif) |  |
