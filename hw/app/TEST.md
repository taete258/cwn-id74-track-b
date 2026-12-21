# Test and integration record

วันที่ตรวจ: 2026-12-18

## ผลคำสั่ง

รันจาก `web/`:

| คำสั่ง | ผลจริง |
|---|---|
| `npm ci` | ผ่าน; ติดตั้ง 50 packages และ npm รายงาน 3 vulnerabilities (1 moderate, 2 high) |
| `npx tsc --noEmit` | ผ่าน (exit code 0) |
| `npm test` | ผ่าน 14/14 tests |
| `npm run build` | ผ่าน; Next.js 15.5.31 สร้าง production build สำเร็จ |

ชุดทดสอบอื่น:

| โฟลเดอร์ | คำสั่ง | ผลจริง |
|---|---|---|
| `mock-ai/` | `npm test` | ผ่าน 1/1 test |
| `ai/eval/` | `python3 -m unittest discover -s . -p 'test_*.py' -v` | ผ่าน 9/9 tests |
| `ai/loadgen/` | `python3 -m unittest discover -s . -p 'test_*.py' -v` | ผ่าน 8/8 tests |
| `ai/serve/` | `python3 -m unittest discover -s . -p 'test_*.py' -v` | ผ่าน 4/4 tests |
| `ai/train/` | `python3 -m unittest discover -s . -p 'test_*.py' -v` | ผ่าน 7/7 tests |

จาก app root รัน `docker compose config --quiet` และผ่านการตรวจ config แบบ static

## ตรวจจุดเชื่อมต่อ

- `docker-compose.yml` และ `.env.example` ใช้ `AI_MODE`, `AI_BASE_URL`, `AI_API_KEY`, `AI_MODEL`, `SYSTEM_PROMPT_FILE`, `STUDENT_TAG` และ `DISPATCHER_WORKERS` ให้ตรงกัน; ค่า model คือ `voc`.
- Web เปิด host port `3430` ไป container port `3000`; NGINX จำลองและ NGINX serving ใช้ `8080`; upstream คือ `8001` และ `8002`.
- Prompt กลางอยู่ที่ `prompt/system.txt`; Compose mount ไฟล์นี้เป็น `/app/prompt/system.txt`, ตรงกับ `SYSTEM_PROMPT_FILE`. Web, evaluation, training และ loadgen อ่านไฟล์ prompt ร่วมกัน.
- ป้ายใน config คือ `hw-74b-NONCE6`. ไม่มีการเพิ่ม API key จริง.

## ยังไม่ได้ทดสอบ

- ไม่ได้เปิด Compose stack, PostgreSQL, เว็บกับฐานข้อมูลจริง, NGINX จริง หรือ vLLM บน GPU จริงในเครื่องนี้. `docker compose config --quiet` ตรวจเฉพาะความถูกต้องของ config ไม่ได้เริ่ม services.
- ยังไม่ได้ทดสอบการทำงานของระบบแบบ end-to-end กับ PostgreSQL จริง หรือ failover ระหว่าง vLLM สอง GPU จริง; integration tests ของ AI ใช้ fake vLLM.
- `npm ci` แจ้งช่องโหว่ใน dependency 3 รายการ (1 moderate, 2 high); ยังไม่ได้รัน `npm audit fix`.

ผลตามเกณฑ์ของบล็อก: คำสั่ง `npm ci`, typecheck, web tests, production build และ tests ของ mock-ai/ai ผ่านทั้งหมด. การตรวจ runtime กับ PostgreSQL และ Docker Compose ต้องทำต่อบนเครื่องจริง.
