import test from 'node:test';
import assert from 'node:assert/strict';
import {
  admission,
  bodyLength,
  canAccess,
  confPctFromLogprobs,
  CSV_COLUMNS,
  evaluateStatus,
  formatRate,
  isRed,
  lengthL,
  MAX_ATTEMPTS,
  okRateTenths,
  parseBatch,
  parseModelAnswer,
  pickUrgent,
  validateBatch,
  validateReason,
} from '../lib/rules.ts';

test('G1–G3 batch bounds and whole-batch blank-line rejection', () => {
  assert.deepEqual(parseBatch('one\r\ntwo'), { ok: true, items: ['one', 'two'] });
  assert.equal(parseBatch('one\n\ntwo').ok, false);
  assert.equal(parseBatch('one\n').ok, false);
  assert.equal(validateBatch(0, false) !== null, true);
  assert.equal(validateBatch(1, false), null);
  assert.equal(validateBatch(2, false), null);
  assert.equal(validateBatch(29, false), null);
  assert.equal(validateBatch(30, false), null);
  assert.notEqual(validateBatch(31, false), null);
  assert.equal(validateBatch(4, true), null);
  assert.equal(validateBatch(5, true), null);
  assert.notEqual(validateBatch(6, true), null);
});

test('G2 and mock prefix lengths count trimmed Unicode code points', () => {
  assert.equal(bodyLength('', 'gpu'), 0);
  assert.equal(bodyLength('ก', 'gpu'), 1);
  assert.equal(bodyLength('😀', 'gpu'), 1);
  assert.equal(bodyLength(' x ', 'gpu'), 1);
  assert.equal(bodyLength('[[neg:85]] 😀 ', 'mock'), 1);
  assert.equal(lengthL('  ดีๆ  ', 'gpu'), 3);
  assert.equal(bodyLength(`a${'ก'.repeat(499)}`, 'gpu'), 500);
  assert.equal(bodyLength(`a${'ก'.repeat(500)}`, 'gpu'), 501);
});

test('R1–R4 thresholds and priority', () => {
  const status = (label: string, conf_pct: number, L = 5) => evaluateStatus({ label, conf_pct }, L);
  assert.equal(status('neg', 79), 'WARN');
  assert.equal(status('neg', 80), 'ALERT');
  assert.equal(status('neg', 81), 'ALERT');
  assert.equal(status('q', 10), 'WARN');
  assert.equal(status('q', 99), 'WARN');
  assert.equal(status('pos', 49), 'WARN');
  assert.equal(status('pos', 50), 'OK');
  assert.equal(status('pos', 51), 'OK');
  assert.equal(status('neu', 49), 'WARN');
  assert.equal(status('neu', 50), 'OK');
  assert.equal(status('neu', 51), 'OK');
  assert.equal(status('pos', 90, 2), 'INVALID');
  assert.equal(status('pos', 90, 3), 'OK');
  assert.equal(status('pos', 90, 4), 'OK');
  assert.equal(status('xx', 90), 'INVALID');
  assert.equal(status('neg', 95, 2), 'INVALID');
  assert.equal(evaluateStatus(null, 5), 'INVALID');
});

test('confidence uses only logprobs for tokens overlapping the label value', () => {
  const content = '{"label": "neg"}';
  const tokens = [
    { token: '{"label": "', logprob: -10 },
    { token: 'ne', logprob: Math.log(0.8) / 2 },
    { token: 'g', logprob: Math.log(0.8) / 2 },
    { token: '"}', logprob: -10 },
  ];
  assert.equal(confPctFromLogprobs(content, tokens), 80);
  assert.equal(confPctFromLogprobs('{bad json}', tokens), null);
});

test('model answer parsing keeps unknown labels normalized', () => {
  assert.equal(parseModelAnswer('{"label":" NEG "}'), 'neg');
  assert.equal(parseModelAnswer('{"label":" XX "}'), 'xx');
  assert.equal(parseModelAnswer('not json'), null);
  assert.equal(parseModelAnswer('{"other":1}'), null);
});

test('G4 queue fairness and G5 attempt bound', () => {
  assert.equal(pickUrgent(false, false, 0), null);
  assert.equal(pickUrgent(false, true, 0), 'normal');
  assert.equal(pickUrgent(true, false, 10), 'urgent');
  assert.equal(pickUrgent(true, true, 3), 'urgent');
  assert.equal(pickUrgent(true, true, 4), 'normal');
  assert.equal(MAX_ATTEMPTS, 3);
});

test('G6 admission limit and Retry-After', () => {
  assert.deepEqual(admission(199, 1, false), { accepted: true, retryAfter: null });
  assert.deepEqual(admission(200, 0, false), { accepted: true, retryAfter: null });
  assert.deepEqual(admission(200, 1, false), { accepted: false, retryAfter: 60 });
  assert.deepEqual(admission(200, 9, false), { accepted: false, retryAfter: 120 });
  assert.deepEqual(admission(200, 100, true), { accepted: true, retryAfter: null });
});

test('G8–G12 reason, integer rate, red threshold, CSV columns, and role access', () => {
  assert.equal(validateReason('  123456789  '), false);
  assert.equal(validateReason('  1234567890  '), true);
  assert.equal(validateReason('😀'.repeat(10)), true);
  assert.equal(okRateTenths(1, 15, 0), 63); // 6.25% rounds half up.
  assert.equal(okRateTenths(599, 401, 0), 599);
  assert.equal(formatRate(599), '59.9');
  assert.equal(formatRate(null), 'NA');
  assert.equal(isRed(599), true);
  assert.equal(isRed(600), false);
  assert.equal(isRed(601), false);
  assert.equal(canAccess('staff', '/submit'), true);
  assert.equal(canAccess('staff', '/results'), true);
  assert.equal(canAccess('staff', '/report'), false);
  assert.equal(canAccess('reviewer', '/submit'), false);
  assert.equal(canAccess('reviewer', '/results'), true);
  assert.equal(canAccess('reviewer', '/report'), true);
  assert.equal(canAccess('admin', '/telemetry'), true);
  assert.equal(canAccess('admin', '/results'), false);
  assert.deepEqual(CSV_COLUMNS, ['date', 'unit', 'total', 'ok', 'warn', 'alert', 'invalid', 'error', 'ok_rate']);
});
