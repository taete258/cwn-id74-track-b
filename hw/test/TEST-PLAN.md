# Test Plan · VoiceOfCustomer (แทร็ก B ข้อ 2)

ป้ายเครื่อง `hw-74b-2s9utb` · ผู้เขียน: Claude Code (Anthropic · Claude Opus) บนเครื่องของเจ้าของงาน · ผู้ตรวจไขว้: ดู [PLAN-REVIEW.md](PLAN-REVIEW.md) · ข้อมูลทดสอบ: [docs/TEST-DATA.md](../docs/TEST-DATA.md) · Charter และผลสำรวจ: [CHARTERS.md](CHARTERS.md) · [EXPLORATION.md](EXPLORATION.md)

## 1. ขอบเขต

| อยู่ในขอบเขต | นอกขอบเขต (มีหลักฐานที่อื่น) |
|---|---|
| เว็บโหมดจำลองทุกหน้าและทุก API · กติกา R1–R4 · G1–G12 · Dispatcher · NGINX `least_conn` + Failover ของโหมดจำลอง · API ทดสอบ · ไฟล์ผลของโมเดล (`model-card.json` · `predictions.jsonl`) | ความเร็วและ Failover บน GPU จริง → [SERVING.md](../results/serving/SERVING.md) · คุณภาพบนชุดลับ → [COMPARE.md](../results/train/COMPARE.md) |

## 2. สภาพแวดล้อม

- `cd hw/app && cp .env.example .env && docker compose up -d --build` · `AI_MODE=mock` · `ENABLE_TEST_API=1` · `BUG_MODE=0` (ล่าบั๊กใช้ `BUG_MODE=1`) · `MOCK_DELAY_MS=200`
- Playwright `@playwright/test` · Chromium · 1 worker เรียงลำดับ (TC ใช้ฐานข้อมูลร่วมกัน) · `video: on` → แปลงเป็น `evidence/gif/TC-*.gif` (≤ 3 MB · ≤ 20 วินาที)
- ทุก TC เริ่มด้วย `POST /api/test/reset` และตรวจว่าตอบ `{"ok":true}`
- ข้อความทดสอบพิมพ์ลง `submit-text` 1 บรรทัดต่อ 1 รายการ · `data-item` = ลำดับบรรทัดในชุด เริ่มที่ 1 · ส่วนนำ `[[label:conf]] ` ไม่นับใน L และเพดาน 500

## 3. ระดับความสำคัญ

- **P1** = กติกาที่ชุดตรวจของผู้สอนวัด (R1–R4 · G1–G8 · G12) และ FR ที่ทำให้ระบบใช้ไม่ได้
- **P2** = รายงาน · CSV · telemetry · การกรอง · ไฟล์ผลของโมเดล

## 4. Test Case

ข้อมูลของแต่ละข้ออยู่ใน [TEST-DATA.md](../docs/TEST-DATA.md) ตามรหัสเดียวกัน · "ส่ง" = `staff1` ส่งผ่านหน้า `/submit` แล้วรอจนทุกแถวได้สถานะสุดท้าย · รายการเติมจำนวน: `OK` = `[[pos:90]] ใช้ได้` · `WARN` = `[[q:90]] มีสีดำไหม` · `ALERT` = `[[neg:90]] ส่งช้า` · `INVALID` = `ดี`

### 4.1 กติกาเฉพาะข้อ R1–R4 · G7 · รูปแบบจำลอง (ขั้นต่ำของโจทย์หัวข้อ 9 = 17 ข้อแรก)

| TC | FR / BR | ขั้นตอน | ผลที่คาด | P |
|---|---|---|---|---|
| TC-R1-1 | FR-06 · R1 | ส่ง `[[neg:79]] ส่งช้า` | `WARN` | P1 |
| TC-R1-2 | FR-06 · R1 | ส่ง `[[neg:80]] ส่งช้า` | `ALERT` | P1 |
| TC-R1-3 | FR-06 · R1 | ส่ง `[[neg:81]] ส่งช้า` | `ALERT` | P1 |
| TC-R2-1 | FR-06 · R2 | ส่ง `[[q:10]] มีสีดำไหม` | `WARN` | P1 |
| TC-R2-2 | FR-06 · R2 | ส่ง `[[q:99]] มีสีดำไหม` | `WARN` | P1 |
| TC-R3-1 | FR-06 · R3 | ส่ง `[[pos:49]] ใช้ได้` | `WARN` | P1 |
| TC-R3-2 | FR-06 · R3 | ส่ง `[[pos:50]] ใช้ได้` | `OK` | P1 |
| TC-R3-3 | FR-06 · R3 | ส่ง `[[pos:51]] ใช้ได้` | `OK` | P1 |
| TC-R3-4 | FR-06 · R3 | ส่ง `[[neu:49]] ใช้ได้` | `WARN` | P1 |
| TC-R3-5 | FR-06 · R3 | ส่ง `[[neu:50]] ใช้ได้` | `OK` | P1 |
| TC-R3-6 | FR-06 · R3 | ส่ง `[[neu:51]] ใช้ได้` | `OK` | P1 |
| TC-R4-1 | FR-06 · R4 | ส่ง `ดี` (L = 2) | `INVALID` | P1 |
| TC-R4-2 | FR-06 · R4 | ส่ง `ดีๆ` (L = 3) | `OK` | P1 |
| TC-R4-3 | FR-06 · R4 | ส่ง `ดีนะ` (L = 4) | `OK` | P1 |
| TC-R4-4 | FR-06 · R4 | ส่ง `[[xx:90]] ส่งช้า` | `INVALID` | P1 |
| TC-PRI-1 | FR-06 · G7 | ส่ง `[[neg:95]] แย` (L = 2) | `INVALID` | P1 |
| TC-MOCK-1 | FR-14 | ส่ง `สินค้าถึงแล้ว` (ไม่มีส่วนนำ) | `OK` (`neu` 90) | P1 |
| TC-PRI-2 | FR-06 · G7 | ส่ง `[[pos:30]] ดี` (R3 `WARN` + R4 L = 1) | `INVALID` | P1 |

### 4.2 กติกากลาง G1–G12

| TC | FR / BR | ขั้นตอน | ผลที่คาด | P |
|---|---|---|---|---|
| TC-G1-1 | FR-03 · G1 | กดส่งโดยช่องข้อความว่าง | `submit-error` มีข้อความ · 0 แถว | P1 |
| TC-G1-2 | FR-02 · G1 | ส่ง 1 บรรทัด แล้วส่ง 2 บรรทัด | รับ · 3 แถว | P1 |
| TC-G1-3 | FR-02 · G1 | ส่ง 29 แล้ว 30 บรรทัด | รับ · 59 แถว | P1 |
| TC-G1-4 | FR-03 · G1 | ส่ง 31 บรรทัด | `submit-error` · 0 แถว | P1 |
| TC-G2-1 | FR-02 · G2 | `ก` × 499 | รับ · 1 แถว | P1 |
| TC-G2-2 | FR-02 · G2 | `ก` × 500 | รับ · 1 แถว | P1 |
| TC-G2-3 | FR-03 · G2 | `ก` × 501 + ข้อความปกติ 1 บรรทัด | `submit-error` · 0 แถว | P1 |
| TC-G2-4 | FR-03 · G2 | ข้อความ · บรรทัดว่าง · ข้อความ | `submit-error` · 0 แถว | P1 |
| TC-G2-5 | FR-02 · G2 | `[[pos:90]] ` + `ก` × 500 | รับ (ส่วนนำไม่นับ) · `OK` | P1 |
| TC-G2-6 | FR-02 · G2 · R4 | `ก` (1) · `กก` (2) | รับ · ทั้งคู่ `INVALID` | P1 |
| TC-G3-1 | FR-02 · G3 | ติ๊กด่วน 4 บรรทัด | รับ · `data-urgent="true"` 4 แถว | P1 |
| TC-G3-2 | FR-02 · G3 | ติ๊กด่วน 5 บรรทัด | รับ · `data-urgent="true"` 5 แถว | P1 |
| TC-G3-3 | FR-03 · G3 | ติ๊กด่วน 6 บรรทัด | `submit-error` · 0 แถว | P1 |
| TC-G4-1 | FR-05 · G4 | หยุด → ปกติ 10 → ด่วน 5 + 5 (ข้อความไม่ซ้ำกันทุกบรรทัด) → ตรวจว่าเข้าคิวครบ 20 แถว `QUEUED` → เปิด | `data-seq` เรียงเป็น `UUUUNUUUUNUUNNNNNNNN` · ด่วนติดกัน 3 แล้วรายการถัดไปยังเป็นด่วน (seq 4 และ 9) · ด่วนติดกัน 4 แล้วถัดไปเป็นปกติ (seq 5 และ 10) · ด่วนทุกตัว seq < ปกติตัวที่ 3 · ภายในกลุ่มด่วนและกลุ่มปกติ `data-seq` เรียงตามลำดับที่รับ (id ของรายการ) (PR-1) | P1 |
| TC-G4-2 | FR-05 · G4 | หยุด → ด่วน 5 + 5 (ไม่มีปกติ) → เปิด | `data-seq` 1–10 เป็นด่วนทั้งหมด เรียงตามเวลาที่รับ | P1 |
| TC-G5-1 | FR-05 · G5 | ส่ง `[[pos:90]] ทดสอบ fail2` | `OK` · `data-attempts="3"` | P1 |
| TC-G5-2 | FR-05 · G5 | ส่ง `[[pos:90]] ทดสอบ poison` + ข้อความปกติ 2 | `poison` = `ERROR` `data-attempts="3"` · อีก 2 แถว `OK` | P1 |
| TC-G6-1 | FR-04 · G6 | หยุด → ส่งปกติ 30 × 6 + 19 = 199 | รับครบ 199 | P1 |
| TC-G6-2 | FR-04 · G6 | ต่อจาก 199 ส่งเพิ่ม 1 | รับ · รวม 200 | P1 |
| TC-G6-3 | FR-04 · G6 | ต่อจาก 200 ส่งเพิ่ม 1 | HTTP 429 · `Retry-After: 60` · `submit-error` · ยังคง 200 แถว | P1 |
| TC-G6-4 | FR-04 · G6 | ค้าง 200 → ส่งปกติ 9 | HTTP 429 · `Retry-After: 120` (⌈9 ÷ 8⌉ × 60) | P1 |
| TC-G6-5 | FR-04 · G6 | ค้าง 200 → ติ๊กด่วน 5 | รับ · 205 แถว | P1 |
| TC-G8-1 | FR-08 · G8 | `reviewer1` แก้ด้วยเหตุผล `ตรวจแล้วผ` (9) | `override-error` · สถานะไม่เปลี่ยน | P1 |
| TC-G8-2 | FR-08 · G8 | เหตุผล `ตรวจแล้วผิ` (10) | รับ · `data-status` ใหม่ | P1 |
| TC-G8-3 | FR-08 · G8 | เหตุผล `ตรวจแล้วผิด` (11) แล้วแก้ซ้ำอีกครั้ง | รับ · `data-original-status` = สถานะจากโมเดล · ประวัติการแก้มี 2 แถว (สถานะก่อนแก้ · ผู้แก้ `reviewer1` · เวลา) ไม่ถูกเขียนทับ | P1 |
| TC-G8-4 | FR-08 · G8 | 9 ตัวอักษร + ช่องว่างท้าย 5 | `override-error` (ตัดช่องว่างก่อนนับ) | P1 |
| TC-G8-5 | FR-12 · G8 | `staff1` เรียก API แก้ผล | 403 · ไม่เห็นปุ่ม `override-open` | P1 |
| TC-G9-1 | FR-09 · G9 | `INVALID` 2 รายการ | `data-ok-rate="NA"` · `data-alert="none"` · `data-total="2"` | P2 |
| TC-G9-2 | FR-09 · G9 | OK 3 + WARN 2 + INVALID 3 | อัตรา `60.0` เท่ากับไม่มี INVALID · `data-n-invalid="3"` | P2 |
| TC-G9-3 | FR-08 · FR-09 · G9 | OK 3 + WARN 2 แล้วแก้ OK 1 เป็น `ALERT` | อัตรา `40.0` · `red` | P2 |
| TC-G9-4 | FR-09 · G9 | OK 1 + WARN 15 | `6.3` (ปัดครึ่งขึ้นจาก 6.25) | P2 |
| TC-G9-5 | FR-09 · G9 · G12 | `staff1` ส่ง OK 2 · `staff2` ส่ง WARN 1 | `report-row` U1 = `100.0` total 2 · U2 = `0.0` total 1 · ไม่ปนกัน | P2 |
| TC-G9-6 | FR-09 · G9 | OK 1 + WARN 8 (11.11…) (PR-2) | `11.1` (เศษต่ำกว่าครึ่ง ปัดลง) · `red` | P2 |
| TC-G9-7 | FR-09 · G9 | OK 1 + WARN 23 (4.166…) (PR-2) | `4.2` (เศษสูงกว่าครึ่ง ปัดขึ้น) · `red` | P2 |
| TC-G10-1 | FR-09 · G10 | OK 82 + WARN 55 | `59.9` · `red` | P2 |
| TC-G10-2 | FR-09 · G10 | OK 3 + WARN 2 | `60.0` · `none` | P2 |
| TC-G10-3 | FR-09 · G10 | OK 83 + WARN 55 | `60.1` · `none` | P2 |
| TC-G11-1 | FR-10 · G11 | ส่ง OK 2 + WARN 1 + INVALID 1 แล้วกด `report-export-csv` | หัวตาราง `date,unit,total,ok,warn,alert,invalid,error,ok_rate` · ตัวเลขทุกช่องตรง `report-row` | P2 |
| TC-G12-1 | FR-12 · G12 | `staff1` ส่ง 2 รายการ → `staff2` เปิด `/results` | `staff2` ไม่เห็นแถว `data-unit="U1"` | P1 |
| TC-G12-2 | FR-12 · G12 | `admin1` เรียก API ส่งงานและแก้ผล | 403 ทั้งสอง | P1 |
| TC-G12-3 | FR-12 · G12 | `staff1` เปิด `/telemetry` | กลับ `/login` หรือ 403 | P1 |
| TC-G12-4 | FR-01 · FR-12 | เข้าสู่ระบบทั้ง 4 บัญชี | หน้าแรกตรงบทบาท (ผู้ส่งงาน → `/submit` · ผู้ตรวจทาน → `/results` · ผู้ดูแล → `/telemetry`) | P1 |

### 4.3 ระบบ · FR ที่เหลือ

| TC | FR / BR | ขั้นตอน | ผลที่คาด | P |
|---|---|---|---|---|
| TC-AUTH-1 | FR-01 · NFR-05 | `staff1` รหัสผ่าน `wrong` | อยู่ที่ `/login` · `login-error` มีข้อความ | P1 |
| TC-AUTH-2 | FR-01 | `staff1` เข้าสู่ระบบ → ออกจากระบบ → เปิด `/results` | กลับ `/login` | P1 |
| TC-SYS-1 | FR-05 · FR-11 · FR-15 | ส่ง 30 รายการ | สถานะสุดท้ายครบใน 60 วินาที · `upstream-row` 2 แถว `data-count` > 0 · `logs/nginx_access.log` มี upstream 2 ค่า | P1 |
| TC-SYS-2 | FR-15 · NFR-03 | `docker compose stop mock-ai-1` → รอ 10 วินาที → ส่ง 20 | ไม่มี `ERROR` ครบ 20 (เปิด `mock-ai-1` กลับหลังจบ) | P1 |
| TC-SYS-3 | FR-07 | ส่งรวม 300 รายการ (10 ชุด รอคิวว่างก่อนชุดถัดไปตาม G6) | `/results` มี 300 แถวในหน้าเดียว รายการใหม่อยู่บน | P2 |
| TC-SYS-4 | FR-11 | หยุด `mock-ai-1` แล้วส่งงานต่อเนื่อง 35 วินาที | แถว upstream ของ `mock-ai-1` เป็น `data-state="down"` · อีกแถว `up` · `telemetry-pending` กลับเป็น 0 | P2 |
| TC-SYS-5 | FR-13 | `GET /api/health` และดูท้ายหน้า 4 หน้า | `{"status":"ok"}` · `build-stamp` มี `hw-74b-2s9utb` · `mock` · commit 7 ตัว · เวลา UTC | P1 |
| TC-SYS-6 | FR-14 | เรียก `POST /api/test/reset` ไม่มี `X-Test-Key` | ไม่ใช่ 200 และข้อมูลไม่ถูกล้าง | P1 |
| TC-SYS-7 | FR-15 · NFR-05 | จาก container `web` เรียก NGINX `/v1/` ไม่มี key และ key ผิด | 401 ทั้งสอง · ไม่มีบรรทัดใหม่ใน `nginx_access.log` | P1 |
| TC-SYS-8 | NFR-06 | ส่ง 3 รายการ → `docker compose restart web db` | หลังเปิดกลับ `/results` ยังมี 3 แถว สถานะเดิม | P2 |
| TC-SYS-9 | FR-14 | หยุด Dispatcher ด้วย API ที่ไม่มี `X-Test-Key` และที่ key ผิด แล้วส่ง 1 รายการ (PR-3) | ไม่ใช่ 200 ทั้งสอง · Dispatcher ยังทำงาน รายการได้สถานะสุดท้าย | P1 |
| TC-FLT-1 | FR-17 | ส่ง OK 1 · WARN 1 · ALERT 1 · INVALID 1 แล้วเลือกแท็บ "ต้องจัดการ" | เหลือ 2 แถว · `ALERT` อยู่บน `WARN` | P2 |
| TC-MODEL-1 | FR-16 · NFR-02 · NFR-07 | อ่าน `results/train/model-card.json` และ `results/quality/predictions.jsonl` · `baseline_predictions.jsonl` | `adapter.tar.gz` มี sha256 64 ตัวอักษร · ไฟล์ผลทั้งสองมี 200 รายการ และ `id` ชุดเดียวกัน | P2 |

รวม **73** Test Case (P1 = 57 · P2 = 16) · 3 ข้อที่มีวงเล็บ `PR-…` เพิ่มจากการตรวจไขว้ และ TC-G4-1 ปรับผลที่คาดตาม PR-1

## 5. Traceability

| FR / BR | Test Case |
|---|---|
| FR-01 | TC-AUTH-1 · TC-AUTH-2 · TC-G12-4 |
| FR-02 | TC-G1-2 · TC-G1-3 · TC-G2-1 · TC-G2-2 · TC-G2-5 · TC-G2-6 · TC-G3-1 · TC-G3-2 |
| FR-03 | TC-G1-1 · TC-G1-4 · TC-G2-3 · TC-G2-4 · TC-G3-3 |
| FR-04 | TC-G6-1 … TC-G6-5 |
| FR-05 | TC-G4-1 · TC-G4-2 · TC-G5-1 · TC-G5-2 · TC-SYS-1 |
| FR-06 | TC-R1-1 … TC-R4-4 · TC-PRI-1 · TC-PRI-2 |
| FR-07 | TC-SYS-3 |
| FR-08 | TC-G8-1 … TC-G8-4 · TC-G9-3 |
| FR-09 | TC-G9-1 … TC-G9-7 · TC-G10-1 … TC-G10-3 |
| FR-10 | TC-G11-1 |
| FR-11 | TC-SYS-1 · TC-SYS-4 |
| FR-12 | TC-G8-5 · TC-G12-1 … TC-G12-4 |
| FR-13 | TC-SYS-5 |
| FR-14 | TC-MOCK-1 · TC-SYS-6 · TC-SYS-9 |
| FR-15 | TC-SYS-1 · TC-SYS-2 · TC-SYS-7 (+ GPU: SERVING.md) |
| FR-16 | TC-MODEL-1 (+ COMPARE.md) |
| FR-17 | TC-FLT-1 |
| R1 | TC-R1-1 · TC-R1-2 · TC-R1-3 |
| R2 | TC-R2-1 · TC-R2-2 |
| R3 | TC-R3-1 … TC-R3-6 |
| R4 | TC-R4-1 … TC-R4-4 · TC-G2-6 |
| G1 | TC-G1-1 … TC-G1-4 |
| G2 | TC-G2-1 … TC-G2-6 |
| G3 | TC-G3-1 · TC-G3-2 · TC-G3-3 |
| G4 | TC-G4-1 · TC-G4-2 |
| G5 | TC-G5-1 · TC-G5-2 |
| G6 | TC-G6-1 … TC-G6-5 |
| G7 | TC-PRI-1 · TC-PRI-2 |
| G8 | TC-G8-1 … TC-G8-5 |
| G9 | TC-G9-1 … TC-G9-7 |
| G10 | TC-G10-1 · TC-G10-2 · TC-G10-3 |
| G11 | TC-G11-1 |
| G12 | TC-G12-1 … TC-G12-4 · TC-G9-5 |
| NFR-05 · NFR-06 | TC-AUTH-1 · TC-SYS-7 · TC-SYS-8 |

## 6. Entry และ Exit Criteria

**Entry:** `GET /api/health` ตอบ 200 ภายใน 600 วินาที · `POST /api/test/reset` ตอบ `{"ok":true}`

**Exit (ส่งมอบได้เมื่อครบทุกข้อ):**

| # | เงื่อนไข | เกณฑ์ |
|---|---|---|
| EC-1 | รัน Test Case ครบ | 73 จาก 73 (100%) |
| EC-2 | อัตราผ่านรวม | ≥ 95% และ P1 ผ่าน 100% |
| EC-3 | ข้อบกพร่องรุนแรงสูงที่ยังเปิด | 0 |
| EC-4 | ชุดทดสอบจับบั๊กของ `BUG_MODE=1` | ≥ 3 จาก 3 กติกา |
| EC-5 | GIF ของทุก TC | 73 ไฟล์ · ไฟล์ละ ≤ 3 MB และ ≤ 20 วินาที |

## 7. ความเสี่ยง

| ความเสี่ยง | ผล | การลด |
|---|---|---|
| TC ใช้ฐานข้อมูลร่วมกัน | ผลของข้อก่อนปนข้อหลัง | 1 worker · `reset` ทุกข้อ · ตรวจคำตอบ `reset` |
| รอผลด้วยเวลาคงที่ | ผ่านบ้างไม่ผ่านบ้าง | รอจนทุกแถวเป็นสถานะสุดท้าย (timeout 60 วินาที) |
| `data-item` เป็นลำดับบรรทัด ไม่ใช่ข้อความ | ชุดหลายชุดมีเลข item ซ้ำกัน | จับคู่แถวด้วย `data-item` ภายในชุดเดียว หรือส่งทีละชุดแล้วรอ |
| ลำดับ `data-seq` ของ G4 ขึ้นกับว่าทั้ง 3 ชุดเข้าคิวครบก่อนเปิด Dispatcher (PR-5) | ลำดับแปรผัน | หยุด Dispatcher ก่อนส่ง · ตรวจว่ามี 20 แถว `QUEUED` และ `data-seq` ว่างทุกแถวก่อนเปิด · จับคู่แถวกับ id จาก `/api/results` |
| TC-SYS-2/4 หยุด `mock-ai-1` | ข้อถัดไปมี upstream เดียว | `docker compose start mock-ai-1` ใน `finally` และรอ 5 วินาที |
| รายงานรายวันขึ้นกับวันที่ Asia/Bangkok | รันข้ามเที่ยงคืนแล้วตัวเลขแยกวัน | ไม่รันช่วง 23:55–00:05 เวลาไทย |
