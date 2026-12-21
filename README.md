แบบทดสอบจบการศึกษา Teaching CWN

ชื่อ-นามสกุล: รัชชานนท์ พึ่งตา
รหัสพนักงาน: 33561
เลขผู้สอบ: 74
repository นี้: แทร็ก B ข้อ 2 VoiceOfCustomer

แทร็ก A: ข้อ 7 SiteGate
github.com/taete258/cwn-id74-track-a

แทร็ก B: ข้อ 2 VoiceOfCustomer
github.com/taete258/cwn-id74-track-b

## เปิดโหมดจำลอง

```bash
cd hw/app
cp .env.example .env
docker compose up -d --build
```

เปิด http://127.0.0.1:3430

เอกสาร: [User Stories](hw/docs/USER-STORIES.md) · [Requirements](hw/docs/REQUIREMENTS.md) · [Design](hw/docs/DESIGN.md) · [รายงานส่งมอบ](hw/DELIVERY.md)

## ผลบน GPU จริง (Vast.ai instance `67084030` · 2 × RTX 3090)

- เทรน: [COMPARE.md](hw/results/train/COMPARE.md) · validation `macro_f1` Trained `0.595` vs Baseline `0.421`
- Serving และ Failover: [SERVING.md](hw/results/serving/SERVING.md) · ความจุ c1 `8` · c2 `64` · c3 `128` · Failover error ช่วง [40, 90) `0`
- E2E ผ่านเว็บ: [E2E.md](hw/results/deploy/E2E.md) · GIF ใน [hw/evidence/gif/](hw/evidence/gif/)
- ค่าใช้จ่าย: [cost.md](hw/results/cost.md) · คำชี้แจง timelapse: [K15-NOTE.md](hw/results/K15-NOTE.md)
- หลักฐานสด: branch [`evidence-live`](https://github.com/taete258/cwn-id74-track-b/tree/evidence-live) · weights (LoRA adapter): Release `hw-final`

## การทดสอบ (โหมดจำลอง)

[Charters](hw/test/CHARTERS.md) · [Exploration](hw/test/EXPLORATION.md) · [Test Plan](hw/test/TEST-PLAN.md) · [Plan Review](hw/test/PLAN-REVIEW.md) · [Test Report](hw/test/TEST-REPORT.md) · [Bug Hunt](hw/test/BUG-HUNT.md) · สคริปต์ Playwright: [hw/test/e2e/](hw/test/e2e/) (`npm i && npx playwright test`) · GIF ราย Test Case: [hw/evidence/gif/](hw/evidence/gif/)
