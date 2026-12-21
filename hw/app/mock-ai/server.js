'use strict';

const http = require('node:http');
const { randomBytes } = require('node:crypto');

const PREFIX = /^\[\[([^\]\r\n:]+):(\d+)\]\] /;
const API_KEY = process.env.AI_API_KEY || 'mock-only-key';
const DELAY_MS = Math.max(0, Number.parseInt(process.env.MOCK_DELAY_MS || '200', 10) || 0);
const PORT = Number.parseInt(process.env.PORT || '8001', 10);

function requestId() { return randomBytes(16).toString('hex'); }
function usageFor(text) {
  const prompt = Math.max(1, Math.ceil(String(text || '').length / 4));
  return { prompt_tokens: prompt, completion_tokens: 5, total_tokens: prompt + 5 };
}
function resultFor(body) {
  const messages = Array.isArray(body.messages) ? body.messages : [];
  const user = [...messages].reverse().find((m) => m && m.role === 'user');
  const original = typeof user?.content === 'string' ? user.content : '';
  const match = PREFIX.exec(original);
  let label = match ? match[1] : 'neu';
  let pct = match ? Number(match[2]) : 90;
  if (pct > 100) pct = 100;
  const text = match ? original.slice(match[0].length) : original;
  const normalized = text.trim();
  if (normalized.includes('poison')) return { error: true };
  if (normalized.includes('fail2') && ['1', '2'].includes(String(body._attempt || ''))) return { error: true };
  const logprob = pct === 100 ? 0 : Math.log((pct + 0.5) / 100);
  const content = `{"label": "${label}"}`;
  const usage = usageFor(original);
  const tokens = [
    { token: '{"label": "', logprob: 0, bytes: [123, 34, 108, 97, 98, 101, 108, 34, 58, 32, 34], top_logprobs: [{ token: '{"label": "', logprob: 0 }] },
    { token: label, logprob, bytes: Array.from(Buffer.from(label)), top_logprobs: [{ token: label, logprob }] },
    { token: '"}', logprob: 0, bytes: [34, 125], top_logprobs: [{ token: '"}', logprob: 0 }] },
  ];
  return { content, tokens, usage };
}

function sendJson(res, status, value) {
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8' });
  res.end(JSON.stringify(value));
}

const server = http.createServer(async (req, res) => {
  const id = requestId();
  res.setHeader('X-Request-Id', id);
  res.setHeader('X-Upstream', process.env.UPSTREAM_NAME || `mock-ai:${PORT}`);
  if (req.method !== 'POST' || req.url?.split('?')[0] !== '/v1/chat/completions') {
    return sendJson(res, 404, { error: { message: 'not found', type: 'not_found' } });
  }
  if (req.headers.authorization !== `Bearer ${API_KEY}`) {
    return sendJson(res, 401, { error: { message: 'invalid API key', type: 'authentication_error' } });
  }
  let raw = '';
  for await (const chunk of req) {
    raw += chunk;
    if (Buffer.byteLength(raw) > 32 * 1024 * 1024) return sendJson(res, 413, { error: { message: 'request too large' } });
  }
  let body;
  try { body = JSON.parse(raw); } catch { return sendJson(res, 400, { error: { message: 'invalid JSON' } }); }
  if (!Array.isArray(body.messages)) return sendJson(res, 400, { error: { message: 'messages must be an array' } });
  body._attempt = req.headers['x-attempt'];
  if (DELAY_MS) await new Promise((resolve) => setTimeout(resolve, DELAY_MS));
  const result = resultFor(body);
  if (result.error) return sendJson(res, 500, { error: { message: 'simulated failure', type: 'server_error' } });
  const stream = body.stream === true;
  if (!stream) {
    return sendJson(res, 200, {
      id: `chatcmpl-${id}`, object: 'chat.completion', created: Math.floor(Date.now() / 1000),
      model: body.model || 'voc', choices: [{ index: 0, message: { role: 'assistant', content: result.content },
        logprobs: body.logprobs ? { content: result.tokens } : null, finish_reason: 'stop' }], usage: result.usage,
    });
  }
  res.writeHead(200, { 'content-type': 'text/event-stream; charset=utf-8', 'cache-control': 'no-cache', connection: 'keep-alive' });
  const base = { id: `chatcmpl-${id}`, object: 'chat.completion.chunk', created: Math.floor(Date.now() / 1000), model: body.model || 'voc' };
  for (let i = 0; i < result.tokens.length; i += 1) {
    const token = result.tokens[i];
    const chunk = { ...base, choices: [{ index: 0, delta: { content: token.token },
      logprobs: body.logprobs ? { content: [token] } : null, finish_reason: null }] };
    res.write(`data: ${JSON.stringify(chunk)}\n\n`);
    await new Promise((resolve) => setImmediate(resolve));
  }
  res.write(`data: ${JSON.stringify({ ...base, choices: [{ index: 0, delta: {}, finish_reason: 'stop' }] })}\n\n`);
  if (body.stream_options?.include_usage === true) {
    res.write(`data: ${JSON.stringify({ ...base, choices: [], usage: result.usage })}\n\n`);
  }
  res.end('data: [DONE]\n\n');
});

server.listen(PORT, '0.0.0.0');
