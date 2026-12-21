# E2E · C1 (serve) · hw-74b-2s9utb

เว็บบนเครื่องเรา (`AI_MODE=gpu`, build `1e86ecd`) → SSH tunnel → NGINX แบบที่ 3 บน Vast instance `67084030` · ส่ง 10 รายการแรกของ `ORDER` (NONCE ข้อ B) เป็นชุดเดียว (batch 167) จากบัญชี `staff1` เวลา 2026-12-21 08:09 UTC · ชุดนี้คือชุดที่เห็นใน `evidence/gif/gpu-e2e.gif` (ส่ง → หน้าผลการคัดแยก → `/telemetry`)

| ลำดับ ORDER | id | สถานะ | label · conf_pct | x_upstream | กลุ่ม GPU | request_id | พบใน nginx_access.log |
|---|---|---|---|---|---|---|---|
| 1 | `635f8fe5` | OK | neu · 80 | `127.0.0.1:8002` | GPU 1 | `bb524c73295c491abbee0ab708a98863` | 1 ครั้ง · upstream ตรง |
| 2 | `8fc154b4` | OK | neu · 96 | `127.0.0.1:8001` | GPU 0 | `95a127c8ad3b8b36cdafc70c34bbca8d` | 1 ครั้ง · upstream ตรง |
| 3 | `a17f7e18` | WARN | q · 49 | `127.0.0.1:8001` | GPU 0 | `c2dd5f1217f94b5ea9ac9e7f0edbc491` | 1 ครั้ง · upstream ตรง |
| 4 | `711a9d6a` | OK | neu · 59 | `127.0.0.1:8002` | GPU 1 | `58cf7c1b1075db959cc73c9d98f26028` | 1 ครั้ง · upstream ตรง |
| 5 | `28910d5c` | ALERT | neg · 99 | `127.0.0.1:8002` | GPU 1 | `0f5b5bb6e3f340676841532c18fe68f1` | 1 ครั้ง · upstream ตรง |
| 6 | `80cc60ed` | OK | neu · 99 | `127.0.0.1:8001` | GPU 0 | `e8811d115be900a97476a06d1a5b0307` | 1 ครั้ง · upstream ตรง |
| 7 | `d4663b13` | ALERT | neg · 84 | `127.0.0.1:8001` | GPU 0 | `5a43b65a3440fa6dbe08656e27b5b0fd` | 1 ครั้ง · upstream ตรง |
| 8 | `83d9dc0a` | OK | neu · 87 | `127.0.0.1:8002` | GPU 1 | `09b5851de0ca7507222abc97f8b84ec6` | 1 ครั้ง · upstream ตรง |
| 9 | `82e3c30c` | OK | neu · 52 | `127.0.0.1:8002` | GPU 1 | `965915279aa697a0e0551cc3a1d9fbd3` | 1 ครั้ง · upstream ตรง |
| 10 | `0bb7ee99` | OK | neu · 60 | `127.0.0.1:8001` | GPU 0 | `0c77fd9c4ac7be2452e232973f948a0e` | 1 ครั้ง · upstream ตรง |

สรุป: 10/10 รายการได้สถานะ · ทุก `request_id` พบใน `results/serving/nginx_access.log` 1 ครั้งและ `$upstream_addr` ตรงกับ `x_upstream` · GPU 0 (8001) 5 รายการ · GPU 1 (8002) 5 รายการ

หมายเหตุ: หน้าผลการคัดแยกแสดง 11 รายการ เพราะมีรายการเก่า 1 รายการจากการซ้อมโหมด mock วันที่ 2026-12-18 (batch 166, upstream `172.18.0.3:8001`) ไม่นับใน E2E นี้
