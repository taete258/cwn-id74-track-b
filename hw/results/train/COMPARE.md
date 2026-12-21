# Model Comparison & Error Analysis · VoiceOfCustomer (M4 · `hw-74b-2s9utb`)

- **Model:** `Qwen/Qwen3-4B-Instruct-2507` + QLoRA (`lora_rank = 16` · `learning_rate = 2e-4` · batch `16` · GPU 1 ใบ) · LoRA ที่ใช้คือ state ที่ step `339` (epoch `1.356`) ซึ่งได้ `val_metric` สูงสุดระหว่างเทรน (`selected_checkpoint = "epoch-1"` ใน `train-config.json` เพราะสคริปต์นับ epoch ของจุดนี้เป็น 1) · `train_seconds = 2882.73`
- **Baseline:** `Qwen/Qwen3-4B-Instruct-2507` ไม่มี LoRA · prompt (`prompt/system.txt`) และการตั้งค่าเรียกเดียวกันทั้ง 2 โมเดล (`max_tokens = 16` · `logprobs = true`)
- **ตัวชี้วัดหลัก:** `macro_f1` (4 คลาส `pos` · `neu` · `neg` · `q`) ทศนิยม 3 ตำแหน่ง · เป้าหมายบนชุดวัดผลลับ `≥ 0.450` และ Trained − Baseline `≥ 0.030`

## 1. ตัวชี้วัดบน Validation (`val_predictions.jsonl`, N = 800) — M4a

คำนวณซ้ำจาก `results/train/val_predictions.jsonl` (1,600 แถว = 800 `trained` + 800 `baseline`) ด้วย `compute_metrics` / `compute_detailed_metrics` ใน `app/ai/eval/metrics.py` · ยิงผ่าน NGINX แบบที่ 3 บนเครื่องเช่า (vLLM)

| ตัวชี้วัด | Baseline | Trained | ส่วนต่าง |
|---|---:|---:|---:|
| **`macro_f1`** (หลัก) | **`0.421`** | **`0.595`** | **`+0.174`** |
| `recall_neg` | `0.783` | `0.787` | `+0.004` |
| `accuracy_pct` | `46.5%` | `68.1%` | `+21.6` จุด |
| error | `0` | `0` | — |

F1 รายคลาส (TP / FP / FN):

| คลาส (จำนวนในเฉลย) | Baseline | Trained |
|---|---|---|
| `pos` (157) | `0.407` (78 / 148 / 79) | `0.492` (76 / 76 / 81) |
| `neu` (418) | `0.397` (117 / 55 / 301) | `0.722` (298 / 110 / 120) |
| `neg` (207) | `0.678` (162 / 109 / 45) | `0.767` (163 / 55 / 44) |
| `q` (18) | `0.201` (15 / 116 / 3) | `0.400` (8 / 14 / 10) |

- Baseline ตอบ `neu` เพียง `172` ครั้ง จาก `418` รายการที่เป็น `neu` และตอบ `q` เกินถึง `131` ครั้ง (เฉลยมี 18) · Trained เรียนรู้สัดส่วนของข้อมูลได้ใกล้ขึ้น (ทาย `neu 408 · neg 218 · pos 152 · q 22`) จึงได้ `macro_f1` เพิ่มมากที่สุดที่ `neu` (+0.325) และ `q` (+0.199)
- จุดอ่อนที่เหลือของ Trained: `pos` (F1 `0.492`) สับสนกับ `neu` และ `q` จับได้ 8 จาก 18
- ไม่มีการเลือก threshold หรือ prompt จากผล · ไม่ได้ใช้ชุดวัดผลลับเทรนหรือปรับค่าใดๆ
- `val_metric` ใน `val-log.csv` (`0.487` · `0.533`) วัดระหว่างเทรนด้วย `model.generate` ของ transformers บน 4-bit model จึงต่างจากค่าข้างบนที่วัดผ่าน vLLM (bf16 + LoRA) · ใช้ค่าข้างบนเป็นค่าหลักของ M4a
- ชุดวัดผลลับ (200 รายการ): ส่ง `predictions.jsonl` และ `baseline_predictions.jsonl` ครบ 200/200 · error 0 · มี `raw.logprobs` และ `answer.conf_pct` ทุกบรรทัด · คะแนนบนเฉลยลับผู้สอนเป็นผู้คำนวณ

## 2. รายการของชุดวัดผลลับที่อ่านแล้ว Trained ตอบผิด — M4b

_(รอเจ้าของงานอ่านข้อความชุดลับบนเครื่องตัวเองแล้วเลือก ≤ 10 `id`)_

## 3. Overfitting — M4c

ข้อมูลจาก `train-log.csv` (339 step · 1 epoch = 250 step ตามช่อง `epoch` ในล็อก) และ `val-log.csv`

| ช่วง | step | `train_loss` เฉลี่ย | `train_loss` เฉลี่ย 10 step สุดท้าย | `val_loss` | `val_metric` |
|---|---|---:|---:|---:|---:|
| epoch 1 (`epoch` 0.004–1.000) | 1–250 | `0.2100` | `0.1519` | `0.082857` (step 250) | `0.487` |
| epoch 2 บางส่วน (`epoch` 1.004–1.356) | 251–339 | `0.1262` | `0.1396` | `0.084514` (step 339) | `0.533` |

- **ข้อสรุป:** มีสัญญาณ overfitting เล็กน้อยแต่ยังไม่ชัด · `train_loss` ลดต่อ (เฉลี่ย `0.2100 → 0.1262`) ขณะที่ `val_loss` เพิ่มเล็กน้อย `0.082857 → 0.084514` (+2.0%) แต่ `val_metric` ยังเพิ่ม `0.487 → 0.533` · จึงเลือก state ล่าสุด (step 339) ตาม `val_metric`
- **ข้อจำกัด:** เทรนได้ `1.356` epoch จาก 2 ที่ตั้งไว้ เพราะความเร็วจริง ~`8.5` วินาทีต่อ step บน GPU 1 ใบ สคริปต์หยุดเองที่ 45 นาทีเพื่อไม่ให้ช่วง `train` เกิน 60 นาที · `val_loss` จึงมี 2 จุดที่ epoch `1.000` และ `1.356` ไม่ใช่ 2 epoch เต็ม ข้อสรุปข้างบนจึงยังไม่หนักแน่น
- **สิ่งที่ควรทำต่อ:**
  1. เทรนด้วย GPU 2 ใบ (DDP) หรือ LoRA แบบ bf16 แทน 4-bit เพื่อให้ครบ 2 epoch ใน 45 นาที แล้วดู `val_loss` ของ epoch 2 เต็ม
  2. วัด validation ทุก ~100 step แทนทุก epoch เพื่อให้เห็นจุดที่ `val_loss` เริ่มขึ้นชัดขึ้น และใช้ early stopping ตาม `val_loss`
  3. คลาส `pos` และ `q` มีน้อย (q = 184 จาก 8,000 ใน train) ลองถ่วงน้ำหนักคลาสหรือเพิ่มตัวอย่างเพื่อยก F1 ของ 2 คลาสนี้
