# REPORT · voc

**run:** `voc-20261218-094108` · `/workspace/.agent-team/voc-20261218-094108` · โจทย์: สร้าง VoiceOfCustomer (Final Homework แทร็ก B ข้อ 2) ให้ครบ: เว็บ Next.js + PostgreSQL Outbox + Dispatcher + โหมดจำลอง และสคริปต์เทรน Qwen3-4B QLoRA, serving vLLM 2 GPU, วัดคุณภาพ, ยิงโหลดแบบสตรีม, Failover, dashboard ที่ออกไฟล์หลักฐานตรงตามโจทย์

## ตารางบล็อก (แผน vs จริง)

| บล็อก | สกิล | บัญชีแผน | บัญชีจริง | นาทีแผน | นาทีจริง | tokens (ไม่รวม cache read) | ครั้ง | สถานะ | ไฟล์ผล |
|---|---|---|---|---|---|---|---|---|---|
| **B01** | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 2.66 | 1.95 | 25,678 | 1 | ok | ✅ docker-compose.yml |
| B02 | 🖼️ image | cyolo1(ทำ) | gyolo1(ทำ) | 3.38 | 1.10 | 37,782 | 1 | ok | ✅ web/public/logo.png |
| **B03** | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 6.64 | 1.50 | 30,767 | 1 | ok | ✅ web/lib/db.ts |
| B04 | 🔍 review | cyolo1(ทำ), gyolo1(ตรวจ) | cyolo1(ทำ), gyolo1(ตรวจ) | 10.08 | 4.00 | 92,641 | 2 | ok | ✅ web/lib/rules.ts |
| B05 | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 2.66 | 4.07 | 30,058 | 1 | ok | ✅ nginx/nginx.conf |
| **B06** | 🔍 review | cyolo1(ทำ), gyolo1(ตรวจ) | cyolo1(ทำ), gyolo1(ตรวจ) | 10.08 | 26.45 | 442,527 | 4 | ok | ✅ web/lib/dispatcher.ts |
| **B07** | ✨ gyolo | gyolo1(ทำ) | gyolo1(ทำ) | 2.97 | 1.75 | 97,820 | 1 | ok | ✅ web/app/api/submit/route.ts |
| **B08** | ✨ gyolo | gyolo1(ทำ) | gyolo1(ทำ) | 2.97 | 2.22 | 113,796 | 1 | ok | ✅ web/app/results/page.tsx |
| B09 | ✨ gyolo | gyolo1(ทำ) | gyolo1(ทำ) | 2.97 | 1.98 | 86,985 | 1 | ok | ✅ ai/train/train.py |
| B10 | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 6.64 | 6.87 | 78,992 | 1 | ok | ✅ ai/serve/cluster.sh |
| B11 | 🔍 review | gyolo1(ทำ), cyolo1(ตรวจ) | gyolo1(ทำ), cyolo1(ตรวจ) | 16.24 | 27.80 | 1,054,982 | 6 | ok | ✅ ai/loadgen/loadgen.py |
| B12 | ✨ gyolo | gyolo1(ทำ) | gyolo1(ทำ) | 2.97 | 3.00 | 151,480 | 1 | ok | ✅ dashboard/server.py |
| **B13** | ⚙️ cyolo | cyolo1(ทำ) | cyolo1(ทำ) | 6.64 | 3.50 | 63,692 | 1 | ok | ✅ TEST.md |

- tokens รวมของบล็อก **2,307,200** = ผลรวมจาก ledger ของ run (22 การเรียก) **2,307,200** ✅ ตรงกัน
- การเรียกที่ไม่ใช่บล็อก (ตรวจความพร้อม ฯลฯ): 0 ครั้ง · 0 tokens (ไม่นับในตาราง)
- เวลารวม: แผน 35.6 นาที · จริง 40.2 นาที
- บล็อกเสร็จ 13/13

## ภาพ

![Gantt จริง](gantt-actual.png)

![แผน vs จริง](compare.png)

## ความต่างระหว่างแผนกับของจริง

- B02: แผน cyolo1(ทำ) → จริง gyolo1(ทำ)
- (export ส่งเป็นฝั่ง yolo/cyolo ไม่ผูกบัญชี เพื่อให้ failover ของ agent-team ทำงาน → agent-team เลือกบัญชีในฝั่งเองตามโหลด/โควตา ดู references/run.md)

## ตัวปรับเวลา k (calib.json)

`/workspace/plans/calib.json`: {"cyolo": 0.251, "image": 0.1467, "review": 0.7169, "gyolo": 0.179}

k = นาทีจริง ÷ นาทีแผน (ก่อนคูณ k) แยกตามสกิล · `plan` ครั้งถัดไปคูณเวลาแต่ละบล็อกด้วย k ของสกิลนั้น

## จำนวนรอบเขียน–ตรวจ

| บล็อก review | ผู้เขียน | ผู้ตรวจ | รอบ | ผล |
|---|---|---|---|---|
| B04 | cyolo1 | gyolo1 | 1 | APPROVED |
| B06 | cyolo1 | gyolo1 | 2 | รอบ 1: ตัวนับ upstream ถูกเขียนหลัง reset ได้เพราะไม่ตรวจ epoch และจุดอื่นอีก → รอบ 2: APPROVED |
| B11 | gyolo1 | cyolo1 | 3 | รอบ 1: K6 ไม่ตรวจ ID ตาม SEED · K15 ไม่ตรวจช่วงห่างภาพ → รอบ 2: ทุก worker ต้องเริ่มที่ ORDER เดียวกัน · proxy ทดสอบไม่ส่ง SSE ทีละ chunk → รอบ 3: APPROVED |

บล็อกอื่นทำรอบเดียว (ช่อง "ครั้ง" ในตารางคือจำนวนการเรียก AI)

## บล็อกที่คลาดจากแผนมากที่สุด

- **B06 Dispatcher:** แผน 10.08 นาที จริง 26.45 นาที ช้ากว่าแผน 16.37 นาที ซึ่งต่างมากที่สุด
- **สาเหตุ:** แผนใช้ค่า k ของ review (0.448) ที่วัดจาก SiteGate ซึ่ง B06 ผ่านในรอบเดียว แต่รอบนี้ผู้ตรวจส่งกลับ 1 ครั้ง และงานใหญ่กว่าเดิมเพราะต้องแปลง logprobs เป็น `conf_pct` · ผู้เขียนใช้ effort xhigh จึงใช้เวลาต่อรอบมาก
- **ผลต่อทั้งแผน:** B06 อยู่บนสายวิกฤต เวลารวมจึงเกินแผน (35.6 → 40.2 นาที) · k ใหม่ของ review คือ 0.7169
