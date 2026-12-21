# Live Training Dashboard & Evidence Capture (`dashboard/`)

ระบบแสดงผลและจับภาพหลักฐานสดสำหรับ **VoiceOfCustomer** (ป้ายเครื่อง `hw-74b-2s9utb`) ตาม `HW-README.md` ขั้นที่ 4, 6 และ 7

## ไฟล์ในโฟลเดอร์นี้

| ไฟล์ | หน้าที่ |
|---|---|
| `agent.py` | รันบนเครื่องที่เช่า (หรือโหมดทดสอบ) คืน JSON: `nvidia-smi`, ท้าย `train-log.csv` / `val-log.csv`, จำนวนบรรทัด/error/ต่อ upstream ของ `predictions`, `PHASE` และ `sha` ของ `~/evidence` |
| `server.py` | เว็บเซิร์ฟเวอร์ Python stdlib ให้บริการ `index.html`, `/api/state`, `/api/vast-shot` (ไม่โหลดทรัพยากรจากอินเทอร์เน็ต) |
| `index.html` | หน้า Dashboard ขนาด 1280×720 แสดง 4 ช่อง (Vast.ai Instances, `nvidia-smi`, กราฟ loss + `macro_f1`, ความคืบหน้า eval) และมุมจอ (นาฬิกา UTC, `nonce`, `sha`, `PHASE`) |
| `vast_shot.mjs` | จับภาพหน้า Vast.ai Instances ด้วย storage state นอก repo พร้อมฉีด CSS/JS เบลออีเมล ยอดเงิน และ API key (ไม่พบตำแหน่งเบลอ = ไม่บันทึกภาพและ error) |
| `capture.mjs` | จับภาพหน้า Dashboard ทุก 20 วินาทีแบบไม่สะสมความคลาดเคลื่อน เป็น JPEG quality ≤ 70 กว้าง 1280 px ≤ 150 KB เฉพาะช่วง `train` / `eval` และส่งขึ้นเครื่องที่เช่าด้วย `scp` ผ่านไฟล์ชั่วคราวแล้ว `mv` |
| `make_video.sh` | รวมภาพ `frames/train_%04d.jpg` และ `frames/eval_%04d.jpg` เป็น `train.mp4` และ `eval.mp4` (1 fps, 1280×720, H.264, ≤ 10 MB) |
| `web_gif.mjs` | อัดหน้าเว็บเป็น GIF 10 fps กว้าง 960 px ≤ 20 วินาที ≤ 3 MB (สำหรับ `gpu-e2e.gif`, `gpu-load.gif`, `gpu-failover.gif` และ `TC-*.gif`) |
| `backcheck.mjs` | อัดวิดีโอ `vast_backcheck.mp4` (≤ 60 วินาที) หน้า Billing → Instances พร้อมเบลอข้อมูลส่วนตัวและซ้อนนาฬิกา UTC + `nonce` มุมจอ |

## การใช้งาน

### 1. บนเครื่องที่เช่า (GPU)
```bash
python3 agent.py --serve --host 127.0.0.1 --port 9100
```

### 2. เปิด SSH tunnel และ Dashboard บนเครื่องเรา
```bash
ssh -L 9100:127.0.0.1:9100 <vast-host> -N &
python3 server.py --agent-url http://127.0.0.1:9100/api/agent --port 8501
```

### 3. ติดตั้ง Playwright และจับภาพ Vast.ai + Timelapse (ขั้นที่ 4)
```bash
npm install
export VAST_STORAGE_STATE=/path/outside/repo/vast_state.json
node vast_shot.mjs --out .runtime/vast_latest.jpg
node capture.mjs --url http://127.0.0.1:8501 --remote-host <vast-host> --wait-phase
```

### 4. รวมวิดีโอ Timelapse บนเครื่องที่เช่า (ก่อน `teardown`)
```bash
bash make_video.sh ~/evidence/evidence/live/timelapse
```

### 5. อัด GIF ฉาก GPU (ขั้นที่ 6) และวิดีโอย้อนตรวจ (ขั้นที่ 7)
```bash
node web_gif.mjs --url http://127.0.0.1:3430/telemetry --out ../results/gpu-load.gif --duration 15
export NONCE=<nonce>
node backcheck.mjs --out vast_backcheck.mp4 --nonce "$NONCE"
```

## ทดสอบกับโฟลเดอร์ตัวอย่างในเครื่อง
```bash
python3 server.py --data-dir /tmp/voc_demo --port 8501
```
