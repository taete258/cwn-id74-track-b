import { test, expect, expectAccepted, login, submit, waitFinal } from '../helpers';

// TEST-PLAN 4.1 · R1–R4 · G7 · mock pattern (data: docs/TEST-DATA.md section 2)
const CASES: [string, string, string][] = [
  ['TC-R1-1', '[[neg:79]] ส่งช้า', 'WARN'],
  ['TC-R1-2', '[[neg:80]] ส่งช้า', 'ALERT'],
  ['TC-R1-3', '[[neg:81]] ส่งช้า', 'ALERT'],
  ['TC-R2-1', '[[q:10]] มีสีดำไหม', 'WARN'],
  ['TC-R2-2', '[[q:99]] มีสีดำไหม', 'WARN'],
  ['TC-R3-1', '[[pos:49]] ใช้ได้', 'WARN'],
  ['TC-R3-2', '[[pos:50]] ใช้ได้', 'OK'],
  ['TC-R3-3', '[[pos:51]] ใช้ได้', 'OK'],
  ['TC-R3-4', '[[neu:49]] ใช้ได้', 'WARN'],
  ['TC-R3-5', '[[neu:50]] ใช้ได้', 'OK'],
  ['TC-R3-6', '[[neu:51]] ใช้ได้', 'OK'],
  ['TC-R4-1', 'ดี', 'INVALID'],
  ['TC-R4-2', 'ดีๆ', 'OK'],
  ['TC-R4-3', 'ดีนะ', 'OK'],
  ['TC-R4-4', '[[xx:90]] ส่งช้า', 'INVALID'],
  ['TC-PRI-1', '[[neg:95]] แย', 'INVALID'],
  ['TC-MOCK-1', 'สินค้าถึงแล้ว', 'OK'],
  ['TC-PRI-2', '[[pos:30]] ดี', 'INVALID'],
];

for (const [tc, text, expected] of CASES) {
  test(`${tc} "${text}" → ${expected}`, async ({ page, tc: _ }) => {
    await login(page, 'staff1');
    expectAccepted(await submit(page, [text]));
    const rows = await waitFinal(page, 1);
    expect(rows[0].item).toBe('1');
    expect(rows[0].status).toBe(expected);
  });
}
