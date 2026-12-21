# Design · VoiceOfCustomer

**โจทย์:** แทร็ก B ข้อ 2 · **ป้ายเครื่อง:** `hw-74b-2s9utb` · รหัส FR · BR · NFR อ้างจาก `REQUIREMENTS.md`

## 1. Architecture

```mermaid
flowchart LR
    U["เบราว์เซอร์"] -->|"HTTP 3430"| WEB
    subgraph LOCAL["เครื่องเรา (docker compose)"]
        WEB["web: Next.js + กติกา + Dispatcher"]
        DB[("db: PostgreSQL + Outbox")]
        NGX0["nginx จำลอง 8080"]
        M0["mock-ai-0"]
        M1["mock-ai-1"]
        WEB <--> DB
        NGX0 --> M0
        NGX0 --> M1
    end
    subgraph GPU["เครื่องที่เช่า 1 โหนด 2 GPU"]
        NGX["NGINX least_conn 8080"]
        G0["GPU 0: vLLM"]
        G1["GPU 1: vLLM"]
        ST["ตัวสรุปสถิติจากล็อก"]
        NGX --> G0
        NGX --> G1
        NGX -.->|"access log"| ST
    end
    WEB -->|"AI_MODE=mock"| NGX0
    WEB -->|"AI_MODE=gpu + API key"| NGX
    WEB -.->|"SSH tunnel: ตัวเลข telemetry"| ST
```

| เรื่องที่ตัดสินใจ | เลือก | เหตุผล |
|---|---|---|
| ที่อยู่ของ Dispatcher | ใน process ของ `web` เริ่มจาก `instrumentation.ts` | ใช้กติกาและการต่อฐานข้อมูลชุดเดียวกับเว็บ ไม่ต้องเพิ่ม service |
| ที่คิดกติกา | `web/lib/rules.ts` ไฟล์เดียว | โหมดจำลองกับโหมด GPU ได้ผลตรงกัน (FR-06) |
| คิวงาน | ตาราง `items` ใน PostgreSQL | โจทย์ห้ามใช้โบรกเกอร์ และงานไม่หายเมื่อ restart |
| ทางไป GPU | ผ่าน SSH tunnel มาที่พอร์ตบนเครื่องเรา | HTTP ไม่เข้ารหัส ถ้าส่งตรง key และข้อมูลลูกค้าจะอ่านได้ระหว่างทาง |
| upstream | GPU 0 พอร์ต `8001` · GPU 1 พอร์ต `8002` | ตามตารางในโจทย์กลาง |

## 2. ER

```mermaid
erDiagram
    UNITS ||--o{ USERS : has
    UNITS ||--o{ BATCHES : owns
    USERS ||--o{ SESSIONS : opens
    USERS ||--o{ BATCHES : submits
    BATCHES ||--|{ ITEMS : contains
    ITEMS ||--o{ OVERRIDES : history
    USERS ||--o{ OVERRIDES : writes
    UNITS {
        text code PK
        text name
    }
    USERS {
        int id PK
        text username UK
        text password_hash
        text role
        text unit_code FK
    }
    SESSIONS {
        text token_hash PK
        int user_id FK
        timestamptz expires_at
    }
    BATCHES {
        bigint id PK
        text unit_code FK
        int user_id FK
        boolean urgent
        timestamptz created_at
    }
    ITEMS {
        bigint id PK
        bigint batch_id FK
        int item_no
        text body
        boolean urgent
        text status
        text original_status
        int seq
        int attempts
        jsonb raw
        jsonb answer
        text upstream
        text request_id
        text last_error
        timestamptz created_at
        timestamptz finished_at
    }
    OVERRIDES {
        bigint id PK
        bigint item_id FK
        int user_id FK
        text from_status
        text to_status
        text reason
        timestamptz created_at
    }
    DISPATCHER_STATE {
        int id PK
        boolean paused
        int urgent_streak
        int next_seq
        int epoch
    }
    UPSTREAM_STATS {
        text upstream PK
        int answers
        timestamptz last_answer_at
        boolean last_failed
    }
```

- `items.id` เป็นเลขเรียงตามเวลาที่รับ ใช้เรียงคิวในกลุ่มเดียวกัน (G4)
- index: `(urgent, id) WHERE status = 'QUEUED'` สำหรับหยิบงาน · `(created_at)` สำหรับรายงานรายวัน
- `original_status` เขียนครั้งเดียวเมื่อได้ผลจากโมเดล การแก้ผลเปลี่ยนเฉพาะ `status`
- `DISPATCHER_STATE` มีแถวเดียว · `epoch` เพิ่มทุกครั้งที่ reset เพื่อทิ้งผลของงานที่ค้างอยู่ก่อน reset

## 3. Sequence

```mermaid
sequenceDiagram
    actor S as ผู้ส่งงาน
    participant W as web
    participant DB as PostgreSQL
    participant D as Dispatcher
    participant N as NGINX
    participant G as โมเดล GPU 0 หรือ 1
    actor R as ผู้ตรวจทาน
    S->>W: ส่งชุด
    W->>W: ตรวจ G1 G2 G3
    W->>DB: ล็อก แล้วนับงานปกติที่ค้าง (G6)
    alt เกิน 200
        W-->>S: 429 + Retry-After
    else รับได้
        W->>DB: บันทึกทุกรายการเป็น QUEUED
        W-->>S: 201
    end
    loop จนคิวว่าง
        D->>DB: หยิบรายการถัดไปตาม G4
        loop ไม่เกิน 3 ครั้ง (G5)
            D->>N: POST /v1/chat/completions + API key + X-Attempt
            N->>G: least_conn
            G-->>N: ผลของโมเดล
            N-->>D: ผล + X-Upstream + X-Request-Id
        end
        D->>D: คิดสถานะ R1 ถึง R4 และ G7
        D->>DB: บันทึกผลและสถานะ
    end
    S->>W: เปิดหน้าผล
    R->>W: แก้ผลพร้อมเหตุผล (G8)
    W->>DB: เก็บประวัติและเปลี่ยนสถานะ
```

## 4. State

```mermaid
stateDiagram-v2
    [*] --> QUEUED : รับชุดแล้ว
    QUEUED --> PROCESSING : Dispatcher หยิบ ได้เลข seq
    PROCESSING --> PROCESSING : ไม่สำเร็จ ครั้งที่ 1 หรือ 2
    PROCESSING --> ERROR : ไม่สำเร็จครั้งที่ 3
    PROCESSING --> Decided : ได้ผลของโมเดล
    state Decided {
        [*] --> INVALID : เข้า R4
        [*] --> ALERT : เข้าเงื่อนไข ALERT
        [*] --> WARN : เข้าเงื่อนไข WARN
        [*] --> OK : ไม่เข้ากติกาใด
    }
    Decided --> Decided : ผู้ตรวจทานแก้ผล
    Decided --> [*]
    ERROR --> [*] : ผู้ส่งงานส่งใหม่ได้
```

เมื่อเข้าหลายเงื่อนไข ใช้ `INVALID` > `ALERT` > `WARN` > `OK` (G7)

## 5. API contract: Dispatcher ↔ NGINX

โหมดจำลองและโหมด GPU ใช้สัญญาเดียวกัน

| เรื่อง | ค่า |
|---|---|
| คำขอ | `POST /v1/chat/completions` · 1 คำขอต่อ 1 รายการ |
| Header ที่ส่ง | `Authorization: Bearer <AI_API_KEY>` · `X-Attempt: 1..3` |
| Header ที่ได้ | `X-Request-Id` (32 ตัวอักษรฐาน 16) · `X-Upstream` (หลายที่อยู่คั่นด้วยจุลภาคเมื่อ NGINX ลองอีกฝั่ง) |
| สำเร็จ | HTTP 200 และคำตอบแปลงได้ ภายใน 60 วินาที |
| ไม่สำเร็จ | 400 คำขอผิด · 401 key ผิด · 413 ใหญ่เกิน · 5xx · timeout → ทั้งหมดนับเป็น 1 ครั้งของ G5 |

คำขอเป็นรูปแบบ chat completions ของ vLLM

```json
{
  "model": "voc",
  "messages": [{"role": "system", "content": "<system prompt ชุดเดียวทั้งระบบ>"}, {"role": "user", "content": "<ข้อความ>"}],
  "temperature": 0, "max_tokens": 16, "logprobs": true, "top_logprobs": 1
}
```

- คำตอบของโมเดลคือ `{"label": "neg"}` · `answer` = `{"label": "neg", "conf_pct": 93}`
- `conf` = exp(ผลรวม logprob ของ token ที่ทับช่วงตัวอักษรของค่า `label`) · `conf_pct` = ⌊`conf` × 100⌋
- mock ส่ง logprob = ln((ค่า + 0.5) ÷ 100) และค่า 100 ส่ง 0 เพื่อให้ปัดลงแล้วได้ค่าเดิมพอดี ถ้าส่ง ln(0.80) ตรง ๆ ความคลาดเคลื่อนทศนิยมอาจให้ 79
- โหมดจำลองส่งข้อความพร้อมส่วนนำให้ mock ส่วนการนับ L ตัดส่วนนำออกก่อน · โหมด GPU ถือว่าส่วนนำเป็นข้อความธรรมดา
- Dispatcher เรียกแบบไม่สตรีม ส่วน `loadgen` เรียกแบบ `stream: true` ตาม protocol

### NGINX

```nginx
log_format hw '$request_id|$msec|$upstream_addr|$upstream_response_time|$request_time|$status|$request_method|$uri|hw-74b-2s9utb';
upstream ai {
    least_conn;
    server 127.0.0.1:8001 max_fails=1 fail_timeout=30s;   # GPU 0
    server 127.0.0.1:8002 max_fails=1 fail_timeout=30s;   # GPU 1
}
server {
    listen 8080;
    client_max_body_size 32m;
    add_header X-Request-Id $request_id always;
    add_header X-Upstream   $upstream_addr always;
    location /v1/ {
        include /etc/nginx/ai_key.conf;                   # ตรวจ key · ไฟล์นี้ไม่ commit
        proxy_connect_timeout 2s;
        proxy_read_timeout 60s;
        proxy_next_upstream error timeout non_idempotent;
        proxy_buffering off;
        proxy_pass http://ai;
    }
}
```

- HTTP 500 จากโมเดลไม่อยู่ใน `proxy_next_upstream` จึงกลับมาให้ Dispatcher นับครั้งตาม G5 ทำให้ `fail2` และ `poison` ได้ `data-attempts` = 3 พอดี
- mock ตัดสิน `fail2` จาก `X-Attempt` ไม่จำเอง เพราะแต่ละครั้งอาจไปคนละ mock
- คำขอที่ถูกปฏิเสธก่อนถึงโมเดล (เช่น key ผิด) ไม่มี upstream จึงเขียนแยกที่ `nginx_rejected.log` และ commit ไปด้วย เพื่อให้ `nginx_access.log` มีเฉพาะคำขอที่ส่งถึง upstream ตามที่ K8 ตรวจ
- โหมดจำลองให้ NGINX ค้นชื่อ container ใหม่ขณะรัน เพื่อให้ mock ที่หยุดแล้วเปิดใหม่กลับมารับงานได้

## 6. Outbox และ Dispatcher

### G3 · งานด่วน

ตรวจใน transaction เดียวกับการรับชุด: `urgent` และจำนวน > 5 → 400 ไม่บันทึก · `urgent` เก็บทั้งที่ชุดและทุกรายการ

### G6 · เพดาน 429

```sql
BEGIN;
SELECT pg_advisory_xact_lock(74);
SELECT count(*) FROM items WHERE NOT urgent AND status IN ('QUEUED','PROCESSING');   -- P
-- P + n > 200 → ROLLBACK แล้วตอบ 429 · ไม่เกิน → INSERT ทุกรายการ
COMMIT;
```

- ล็อกทำให้ 2 ชุดที่ส่งพร้อมกันไม่ผ่านเพดานพร้อมกัน และเลข `id` เรียงตามลำดับที่รับจริง
- ชุดด่วนใช้ล็อกเดียวกันแต่ข้ามการตรวจเพดาน

### G4 · ลำดับ 4 : 1

```sql
BEGIN;
SELECT paused, urgent_streak, next_seq FROM dispatcher_state WHERE id = 1 FOR UPDATE;
-- มีด่วนรอ และ (ไม่มีปกติรอ หรือ urgent_streak < 4) → หยิบด่วน · นอกนั้น → หยิบปกติ
SELECT id FROM items WHERE status = 'QUEUED' AND urgent = $1 ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED;
UPDATE items SET status = 'PROCESSING', seq = COALESCE(seq, $2) WHERE id = $3;
UPDATE dispatcher_state SET next_seq = $4, urgent_streak = $5 WHERE id = 1;
COMMIT;
```

- หยิบด่วน → `urgent_streak` + 1 · หยิบปกติ → 0
- แถว `dispatcher_state` ถูกล็อกทุกครั้ง การหยิบจึงเกิดทีละรายการแม้มีหลาย worker ทำให้ `data-seq` ตรงกับลำดับจริง
- มี worker 8 ตัวส่งงานพร้อมกัน: 30 รายการ × 200 ms ÷ 8 ≈ 0.8 วินาที ต่ำกว่าเพดาน 60 วินาที

### G5 · ลองซ้ำ

- worker เพิ่ม `attempts` ในฐานข้อมูล **ก่อน** ส่งทุกครั้ง ถ้า process ดับกลางทางจะไม่มีครั้งที่ 4
- ไม่สำเร็จและ `attempts` < 3 → worker เดิมส่งซ้ำหลังรอ 250 ms ไม่กลับเข้าคิว เลข `seq` ไม่เปลี่ยน
- `attempts` = 3 แล้วยังไม่สำเร็จ → `ERROR` พร้อม `last_error`
- ตอนเริ่มระบบ รายการที่ค้าง `PROCESSING`: `attempts` < 3 → กลับเป็น `QUEUED` โดยเก็บ `seq` เดิม · ครบ 3 → `ERROR`

### Telemetry

- โหมดจำลอง: นับจาก `X-Upstream` ของทุกคำตอบ · หลายที่อยู่ = ตัวสุดท้ายเป็นผู้ตอบ ตัวก่อนหน้าล้มเหลว
- โหมด GPU: ช่วงยิงโหลด คำขอไม่ผ่านเว็บ จึงอ่านตัวเลขจากตัวสรุปสถิติที่อ่าน `nginx_access.log` บนเครื่องที่เช่า ผ่าน SSH tunnel ไม่ผ่าน NGINX เพื่อไม่ให้มีบรรทัดอื่นปนในล็อก
- `down` เมื่อคำขอล่าสุดไป upstream นั้นล้มเหลว หรือไม่มีคำตอบใน 30 วินาทีขณะที่ upstream อื่นมี

## 7. ข้อกำหนดของเว็บเพื่อการตรวจ

### 7.1 การเปิดระบบ

```bash
cd hw/app
cp .env.example .env
docker compose up -d --build
```

- `GET http://127.0.0.1:3430/api/health` ตอบ 200 `{"status":"ok"}` ภายใน 600 วินาที โดยไม่แก้ไฟล์ใด
- `.env.example`: `AI_MODE=mock` · `ENABLE_TEST_API=1` · `TEST_KEY=hw-test-key` · `BUG_MODE=0` · `MOCK_DELAY_MS=200` · `STUDENT_TAG=hw-74b-2s9utb`
- service: `web` · `db` · `nginx` · `mock-ai-0` · `mock-ai-1`
- NGINX จำลองใช้ `least_conn` + Failover และรูปแบบล็อกเดียวกัน เขียนที่ `hw/app/logs/nginx_access.log`
- ชุด 30 รายการได้สถานะสุดท้ายครบภายใน 60 วินาที

### 7.2 บัญชีทดสอบ

รหัสผ่านทุกบัญชี `Hw-test-pass` ใช้เฉพาะโหมดจำลอง · โหมด GPU ตั้งรหัสผ่านใหม่จาก `.env`

| ผู้ใช้ | บทบาท | หน่วยงาน |
|---|---|---|
| `staff1` | ผู้ส่งงาน | `U1` ทีม Facebook |
| `staff2` | ผู้ส่งงาน | `U2` ทีม LINE |
| `reviewer1` | ผู้ตรวจทาน | ทุกหน่วยงาน |
| `admin1` | ผู้ดูแลระบบ | — |

### 7.3 ตัวประมวลผลจำลองและ API ทดสอบ

- mock ใช้ API contract ในหัวข้อ 5 · ใช้เวลา `MOCK_DELAY_MS` ต่อรายการ
- ผลมาจากส่วนนำ `[[<label>:<conf_pct>]]` + ช่องว่าง 1 ตัว · ไม่มีส่วนนำ = `neu` 90 · ส่วนนำไม่นับใน L และเพดาน 500
- `poison` → 500 ทุกครั้ง · `fail2` → 500 ใน 2 ครั้งแรก
- API ทดสอบเปิดเมื่อ `ENABLE_TEST_API=1` และต้องมี `X-Test-Key: hw-test-key` ไม่เช่นนั้นตอบ 404

| API | ผล |
|---|---|
| `POST /api/test/reset` | ล้างรายการ ผล และรายงาน คงบัญชีผู้ใช้ · Dispatcher ทำงาน · `data-seq` เริ่มใหม่ · ล้างตัวนับ upstream |
| `POST /api/test/dispatcher` `{"paused": true}` หรือ `{"paused": false}` | หยุดหรือเปิด Dispatcher |

### 7.4 หน้าเว็บและ data-testid

| หน้า | เส้นทาง | `data-testid` |
|---|---|---|
| เข้าสู่ระบบ | `/login` | `login-username` · `login-password` · `login-submit` · `login-error` |
| ส่งงาน | `/submit` | `submit-text` · `submit-urgent` · `submit-send` · `submit-error` |
| ผล | `/results` | `result-row` · `override-open` (เฉพาะผู้ตรวจทาน) |
| แก้ผล | กล่องโต้ตอบ | `override-status` · `override-reason` · `override-submit` · `override-error` |
| รายงาน | `/report` | `report-date` · `report-row` · `report-export-csv` |
| สถานะระบบ | `/telemetry` | `telemetry-pending` · `upstream-row` |
| ทุกหน้า | — | `build-stamp`: `STUDENT_TAG` · `AI_MODE` · commit แบบสั้น · เวลา UTC ของเซิร์ฟเวอร์ · instance id (โหมด GPU) |

| องค์ประกอบ | แอตทริบิวต์ |
|---|---|
| `result-row` | `data-item` (ลำดับข้อความในชุด เริ่มที่ 1) · `data-unit` · `data-urgent` · `data-status` · `data-original-status` · `data-seq` · `data-attempts` · `data-upstream` · `data-request-id` |
| `report-row` | `data-unit` · `data-ok-rate` · `data-alert` (`red`/`none`) · `data-total` · `data-n-ok` · `data-n-warn` · `data-n-alert` · `data-n-invalid` · `data-n-error` |
| `upstream-row` | `data-upstream` · `data-state` (`up`/`down`) · `data-count` |

- `/results` ไม่แบ่งหน้า รายการใหม่อยู่บน · อัปเดตเองทุก 1 วินาทีขณะมีงานค้าง
- `/report` เปิดมาเป็นวันนี้ตามเวลา Asia/Bangkok · `total` นับรายการที่ได้สถานะสุดท้ายแล้วทุกสถานะ
- การปฏิเสธแสดงใน `submit-error` หรือ `override-error` และไม่บันทึกรายการใด · G6 ตอบ 429 พร้อม `Retry-After` ที่ API ส่งชุดโดยตรง
- ไม่มีสิทธิ์ → กลับ `/login` หรือ 403

| หน้า | ผู้ส่งงาน | ผู้ตรวจทาน | ผู้ดูแลระบบ |
|---|---|---|---|
| `/submit` | ✓ | – | – |
| `/results` | หน่วยงานตัวเอง | ทุกหน่วยงาน + แก้ผล | – |
| `/report` | – | ✓ | – |
| `/telemetry` | – | – | ✓ |

### 7.5 ชุดทดสอบของผู้สอน V1–V17

| รหัส | ต้องผ่าน | รองรับด้วย |
|---|---|---|
| V1 | เปิดระบบ · ล็อกอิน 4 บัญชี · รหัสผิดเข้าไม่ได้ · รายการปกติได้ `OK` | 7.1 · 7.2 |
| V2–V5 | R1 · R2 · R3 · R4 ที่ค่าขอบ | `rules.ts` |
| V6 | ลำดับสถานะ G7 | `rules.ts` |
| V7 | G1 · G2 ที่ค่าขอบ | ตรวจที่ API ส่งชุด |
| V8 | G3: ด่วน 5 รับ · 6 ปฏิเสธ | หัวข้อ 6 G3 |
| V9 | G4: ปกติ 10 + ด่วน 5 + 5 | หัวข้อ 6 G4 |
| V10 | G5: `fail2` · `poison` | หัวข้อ 6 G5 |
| V11 | G6: 200 รับ · 201 → 429 · ด่วนยังรับ | หัวข้อ 6 G6 |
| V12 | G8: สิทธิ์ · เหตุผล 9 · 10 · 11 · สถานะเดิม | ตาราง `OVERRIDES` |
| V13 | G9 · G10 · G11 | คิดอัตราด้วยจำนวนเต็ม: ⌊(2000 × OK + n) ÷ 2n⌋ = อัตรา × 10 |
| V14 | G12 | ตรวจที่เซิร์ฟเวอร์ทุก API |
| V15 | 30 รายการไป 2 upstream | `least_conn` + worker 8 ตัว |
| V16 | หยุด `mock-ai-1` แล้ว 20 รายการไม่ `ERROR` | `proxy_connect_timeout 2s` + `proxy_next_upstream` |
| V17 | `BUG_MODE=1` ผิด ≥ 3 กติกา | `rules.ts` |

## 8. โครงโค้ด

```text
hw/app/
├── docker-compose.yml · .env.example
├── web/         app/ (หน้าและ API) · lib/rules.ts · lib/dispatcher.ts · lib/db.ts · instrumentation.ts
├── nginx/       NGINX โหมดจำลอง
├── mock-ai/     ตัวประมวลผลจำลอง
├── dashboard/   Live Training Dashboard + สคริปต์จับภาพ
├── logs/
└── ai/          train/ · serve/ · eval/ · loadgen/
```
