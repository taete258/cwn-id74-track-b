# Prompts · VoiceOfCustomer

พรอมต์ที่ใช้จริงทุกขั้น เรียงตามเวลา · คำตอบอยู่ใน `results/answers/`

## ระยะ A · 17 ธ.ค. 2569 · Claude Code (claude-opus-5-5)

ขั้น A1–A4 สั่งรวมครั้งเดียว โดยก่อนหน้านั้นให้ Claude Code อ่านโจทย์กลาง ไฟล์โจทย์ข้อ 2 และวางแผนแล้ว

> วางแผนเลยเราจะทำการบ้านกัน ของเราเลข id 74

> เริ่มระยะ A

คำตอบ: `results/answers/A.md`

## ระยะ B · 18 ธ.ค. 2569 · Claude Code วางแผน · ทีม Codex (cyolo1) + Antigravity (gyolo1) สร้าง

> เราจะใช้แค่ cyolo1 กับ ag1

> เป้าหมายคือได้หลักฐานที่ต้องส่งการบ้านครบ

> เริ่มเลย

- B1: Claude Code เขียน `plan/blocks.json` (13 บล็อก) · ช่อง `detail` ของแต่ละบล็อกคือพรอมต์ที่ทีมได้รับ
- B2: `dagplan.py plan voc --accounts cyolo1,gyolo1` · What-if: `--accounts cyolo1,gyolo1:3`
- B3: `dagplan.py export voc` → `dagplan.py run voc --detach` · run `voc-20261218-094108`
- ตรวจหลังทีมจบ: Claude Code เปิด Docker Compose แล้วทดสอบผ่านเบราว์เซอร์ตาม V1–V17 และแก้จุดที่พบ
- ซ้อมก่อนเช่า GPU (19 ธ.ค.) > ซ้อม cluster.sh --fake ไปก่อนเลย
  - Claude Code รัน `cluster.sh up c1|c2|c3 --fake` ในคอนเทนเนอร์ Ubuntu 24.04 แล้วแก้ 1 จุด: `nginx -t` ล้มเมื่อคีย์ยาว 64 ตัว จึงเพิ่ม `map_hash_bucket_size 256` ใน NGINX ทั้ง 3 ไฟล์ และให้ `test_serve.py` ใช้คีย์ยาวเท่าจริง
  - ผลซ้อม: c3 กระจาย 39/41 ระหว่าง 8001/8002 · หยุด GPU 1 กลางโหลด 400/400 ตอบ 200 · `test_serve.py` ผ่าน 4/4
- ซ้อมเทรนแบบ smoke (20 ธ.ค.) > ซ้อมต่อเลย
  - Claude Code รัน `prepare_data.py`, `train.py --method lora`, `finish_train.py` แบบ `--smoke` บน CPU (Qwen2.5-0.5B) ได้ไฟล์ครบทุกไฟล์ของ M2 ไม่ต้องแก้โค้ด
- ซ้อม eval, loadgen, failover (20 ธ.ค.) > ซ้อมต่อไปแบบเดิมให้แน่ใจ
  - Claude Code ใช้ชุดข้อมูลปลอมรูปแบบเดียวกับชุดลับ (200 ไฟล์ + `manifest.csv`) กับเซิร์ฟเวอร์ fake แล้วแก้ `failover.py`: เดิมบันทึก `stop_utc` หลัง `stop-gpu1` ทำงานเสร็จ ซึ่งรอ vLLM ปิดได้หลายวินาที ทำให้เวลาหยุดเลยช่วง ±2 วินาทีของโจทย์ · ตอนนี้บันทึกตอนสั่งหยุด และเพิ่มการตรวจใน `test_loadgen.py`
- ซ้อม dashboard, timelapse, GIF, selfcheck (20 ธ.ค.) > ซ้อมต่อ
  - Claude Code รัน `agent.py` + `server.py` + `capture.mjs` (ภาพ 1280×720 ราว 50–70 KB) · `make_video.sh` · `web_gif.mjs` · `selfcheck.py` แล้วเปลี่ยนเพดานขนาดไฟล์ทุกตัวเป็นหน่วยฐานสิบ (3,000,000 / 10,000,000 / 150,000 ไบต์) เพราะเดิมใช้ MiB และ GIF 20 วินาทีได้ 3.06 MB ซึ่งเกิน 3 MB ถ้านับแบบฐานสิบ
- เขียน runbook บนเครื่องเช่า (20 ธ.ค.) > เขียน runbook ขั้นตอนบนเครื่องเช่าให้หน่อย
  - Claude Code เพิ่ม `--append` ใน `ai/eval/run_eval.py` ให้ใส่ baseline ลง `val_predictions.jsonl` ไฟล์เดียวกับ trained ได้ (ช่อง `model` แยก) และปฏิเสธถ้าโมเดลนั้นมีอยู่แล้ว · เพิ่มการตรวจใน `test_eval.py` · กัน `results/train/adapter/` ใน `.gitignore` เพราะ adapter ส่งทาง Release

คำตอบ: `results/answers/B.md`

