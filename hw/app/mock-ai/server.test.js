'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { once } = require('node:events');
const net = require('node:net');

async function freePort() {
  const s = net.createServer(); s.listen(0, '127.0.0.1'); await once(s, 'listening');
  const { port } = s.address(); await new Promise((r) => s.close(r)); return port;
}

test('mock chat completion, confidence logprobs, errors, and streaming', async (t) => {
  const port = await freePort();
  const child = spawn(process.execPath, ['server.js'], { cwd: __dirname, env: { ...process.env, PORT: String(port), AI_API_KEY: 'test-key', MOCK_DELAY_MS: '0' }, stdio: 'ignore' });
  t.after(() => child.kill('SIGTERM'));
  let ready = false;
  for (let i = 0; i < 50 && !ready; i += 1) {
    try { const r = await fetch(`http://127.0.0.1:${port}/`); await r.text(); ready = true; } catch { await new Promise((r) => setTimeout(r, 20)); }
  }
  const endpoint = `http://127.0.0.1:${port}/v1/chat/completions`;
  const post = (payload, headers = {}) => fetch(endpoint, { method: 'POST', headers: { authorization: 'Bearer test-key', 'content-type': 'application/json', ...headers }, body: JSON.stringify(payload) });
  const base = { model: 'voc', messages: [{ role: 'user', content: '[[neg:93]] ส่งช้ามาก' }], logprobs: true };
  const response = await post(base);
  assert.equal(response.status, 200);
  assert.match(response.headers.get('x-request-id'), /^[a-f0-9]{32}$/);
  const data = await response.json();
  assert.equal(data.choices[0].message.content, '{"label": "neg"}');
  const labelToken = data.choices[0].logprobs.content.find((token) => token.token === 'neg');
  assert.equal(Math.floor(Math.exp(labelToken.logprob) * 100), 93);
  assert.ok(data.usage.total_tokens > 0);
  const unknown = await (await post({ ...base, messages: [{ role: 'user', content: '[[xx:90]] ส่งช้า' }] })).json();
  assert.equal(unknown.choices[0].message.content, '{"label": "xx"}');
  assert.equal((await post({ ...base, messages: [{ role: 'user', content: '[[pos:100]] ดี' }] })).status, 200);
  assert.equal((await post({ ...base, messages: [{ role: 'user', content: '[[neg:90]] poison' }] })).status, 500);
  assert.equal((await post({ ...base, messages: [{ role: 'user', content: 'fail2' }] }, { 'X-Attempt': '2' })).status, 500);
  assert.equal((await post({ ...base, messages: [{ role: 'user', content: 'fail2' }] }, { 'X-Attempt': '3' })).status, 200);
  assert.equal((await fetch(endpoint, { method: 'POST', headers: { authorization: 'Bearer wrong', 'content-type': 'application/json' }, body: JSON.stringify(base) })).status, 401);
  const streamed = await post({ ...base, stream: true, stream_options: { include_usage: true } });
  const sse = await streamed.text();
  assert.equal(streamed.status, 200);
  assert.match(sse, /data: \[DONE\]/);
  assert.match(sse, /"token":"neg"/);
  assert.match(sse, /"usage":/);
});
