import { test } from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { createHost, bridgeClient, validateJob } from './muse-host.mjs';
import { Supervisor, connectionState } from './supervisor.mjs';
import { hostToken, SecretStore, dpapi } from './secrets.mjs';

const job = { kind: 'image', mode: 'text', prompt: 'test', repeat: 2, account: 'auto' };
const token = 'a'.repeat(64);
async function listen(server) { await new Promise(r => server.listen(0, '127.0.0.1', r)); return `http://127.0.0.1:${server.address().port}`; }
async function close(server) { server.closeAllConnections(); await new Promise(r => server.close(r)); }
function temp(t) { const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'pod-host-')); t.after(() => fs.rmSync(dir, { recursive: true, force: true })); return dir; }

test('host authentication, browser rejection and route allowlist', async t => {
  const calls = [];
  const server = createHost({ token, supervisor: { status: async () => ({ muse4ai: 'running', connection: 'ready' }) }, request: async (...args) => { calls.push(args); return { status: 200, type: 'application/json', body: Buffer.from('{}') }; } });
  const base = await listen(server); t.after(() => close(server));
  const req = (route, init = {}) => fetch(base + route, { ...init, headers: { Authorization: `Bearer ${token}`, ...init.headers } });
  assert.equal((await fetch(base + '/pod/status')).status, 401);
  assert.equal((await req('/pod/status', { headers: { Origin: 'null' } })).status, 403);
  assert.equal((await req('/pod/status')).status, 200);
  for (const route of ['/v1/openapi.json', '/v1/jobs', '/v1/jobs/x/cancel', '/v1/assets/x/content?url=evil', '/v1/jobs/%2e%2e']) assert.equal((await req(route)).status, 404);
  assert.equal((await req('/v1/jobs', { method: 'POST', headers: { 'Idempotency-Key': 'gen-1' }, body: JSON.stringify(job) })).status, 200);
  assert.equal(calls[0][1].headers['Idempotency-Key'], 'gen-1');
  assert.equal((await req('/v1/jobs', { method: 'POST', body: JSON.stringify({ ...job, kind: 'video' }) })).status, 400);
  assert.equal((await req('/v1/jobs', { method: 'POST', body: 'x'.repeat(32769) })).status, 413);
  assert.equal((await req('/v1/references', { method: 'POST', headers: { 'Content-Type': 'text/plain' }, body: 'bad' })).status, 415);
});

test('strict image-only payload validation', () => {
  assert.equal(validateJob(job), true);
  for (const v of [{ ...job, url: 'http://evil' }, { ...job, repeat: 5 }, { ...job, repeat: 1.5 }, { ...job, mode: 'reference' }, { ...job, account: 'someone' }, { ...job, prompt: ' ' }]) assert.equal(validateJob(v), false);
  assert.equal(validateJob({ ...job, mode: 'reference', reference_ids: ['ref-1'] }), true);
});

test('bridge sends its own key and never follows redirects', async t => {
  let authorization; let hits = 0;
  const bridge = http.createServer((req, res) => { hits++; authorization = req.headers.authorization; res.writeHead(302, { Location: 'http://example.invalid' }); res.end(); });
  await listen(bridge); t.after(() => close(bridge));
  const client = bridgeClient({ port: bridge.address().port, secrets: { get: () => 'bridge-private' } });
  assert.equal((await client('/v1/status')).status, 302);
  assert.equal(authorization, 'Bearer bridge-private'); assert.equal(hits, 1);
});

test('DPAPI store fails closed and token persists', t => {
  const dir = temp(t); assert.equal(hostToken(dir), hostToken(dir));
  assert.equal(hostToken(dir).length, 64);
  const store = new SecretStore(dir, () => { throw new Error('unavailable'); });
  assert.throws(() => store.set('SECRET')); assert.equal(fs.existsSync(store.file), false);
});

test('supervisor bootstraps once, encrypts handover, cleans one-time files', async t => {
  const dir = temp(t); const exe = path.join(dir, 'Muse4AI.exe'); fs.writeFileSync(exe, 'fake');
  let key = null; let started = false; let launches = 0;
  const supervisor = new Supervisor({ exe, dir, secrets: { get: () => key, set: value => { key = value; } },
    request: async route => ({ status: route === '/v1/health' ? (started ? 200 : 503) : key ? 200 : 401, body: Buffer.from(JSON.stringify(route === '/v1/health' ? { pod: true } : { accounts: { ready: 1 } })) }),
    launch: (_exe, args) => { launches++; started = true; const cfg = JSON.parse(fs.readFileSync(args[2])); fs.writeFileSync(cfg.keyOut, 'private'); }, sleep: async () => {} });
  await Promise.all([supervisor.ensure(), supervisor.ensure()]);
  assert.equal(launches, 1); assert.equal(key, 'private');
  assert.deepEqual(fs.readdirSync(dir), ['Muse4AI.exe']); assert.equal((await supervisor.status()).connection, 'ready');
});

test('supervisor refuses an unpatched bridge', async t => {
  const dir = temp(t); const exe = path.join(dir, 'Muse4AI.exe'); fs.writeFileSync(exe, 'fake');
  const s = new Supervisor({ exe, dir, secrets: { get: () => null }, request: async () => ({ status: 200, body: Buffer.from('{}') }), launch: () => assert.fail('must not launch') });
  await s.ensure(); assert.equal((await s.status()).muse4ai, 'outdated');
});

test('supervisor fails closed on encryption error and cleans key', async t => {
  const dir = temp(t); const exe = path.join(dir, 'Muse4AI.exe'); fs.writeFileSync(exe, 'fake');
  const s = new Supervisor({ exe, dir, secrets: { get: () => null, set: () => { throw new Error('DPAPI'); } }, request: async () => ({ status: 503, body: Buffer.from('{}') }),
    launch: (_exe, args) => { const cfg = JSON.parse(fs.readFileSync(args[2])); fs.writeFileSync(cfg.keyOut, 'private'); }, sleep: async () => {} });
  await s.ensure(); assert.equal((await s.status()).muse4ai, 'failed'); assert.deepEqual(fs.readdirSync(dir), ['Muse4AI.exe']);
});

test('quota and login use real account groups', () => {
  assert.equal(connectionState({ accounts: { total: 0 } }), 'needs_login');
  assert.equal(connectionState({ accounts: { ready: 1, items: [{ group: 'ready', quota: { tier: 'exhausted' } }] } }), 'quota_limited');
  assert.equal(connectionState({ accounts: { ready: 1 } }), 'ready');
});

test('status exposes only proven capability booleans without upstream details', async () => {
  let upstream = { accounts: { ready: 1 }, capabilities: { image_from_text: true,
    image_from_reference: true, transparent_output: true, size_control: true,
    session_secret: 'private', usage_reporting: true, idempotency: true } };
  const supervisor = new Supervisor({ request: async () => ({ status: 200,
    body: Buffer.from(JSON.stringify(upstream)) }) });
  supervisor.state.muse4ai = 'running';
  const result = await supervisor.status();
  assert.deepEqual(result.capabilities, { image_from_text: true, image_from_reference: true,
    multi_reference: true, async_handles: true, download: true, size_control: false,
    aspect_control: false, transparent_output: false, usage_reporting: false, idempotency: false });
  assert.equal(JSON.stringify(result).includes('private'), false);
  // Muse4AI reports no capabilities; the host implements references 1..4 itself.
  upstream = { accounts: { ready: 1 } };
  const unreported = await supervisor.status();
  assert.equal(unreported.capabilities.image_from_text, true);
  assert.equal(unreported.capabilities.multi_reference, true);
  assert.equal(unreported.capabilities.size_control, false);
  const down = new Supervisor({ request: async () => ({ status: 500, body: Buffer.from('{}') }) });
  down.state.muse4ai = 'running';
  const failed = await down.status();
  assert.equal(failed.connection, 'error');
  assert.equal(failed.capabilities.image_from_text, false);
  assert.equal(failed.capabilities.multi_reference, false);
});

test('real Windows DPAPI round trip contains only ciphertext on disk', { skip: process.platform !== 'win32' }, t => {
  const dir = temp(t); const store = new SecretStore(dir);
  store.set('public-test-value');
  assert.equal(store.get(), 'public-test-value');
  assert.equal(fs.readFileSync(store.file).includes(Buffer.from('public-test-value')), false);
  assert.throws(() => dpapi(Buffer.from('invalid-ciphertext'), true));
});

test('login and signout invoke the bundled executable flags', async t => {
  const dir = temp(t); const exe = path.join(dir, 'Muse4AI.exe'); fs.writeFileSync(exe, 'fake');
  let group = 'ready'; const flags = [];
  const s = new Supervisor({ exe, dir, secrets: { get: () => 'private' },
    request: async route => ({ status: 200, body: Buffer.from(JSON.stringify(route === '/v1/health' ? { pod: true } : { accounts: group === 'ready' ? { ready: 1 } : { needs_user: 1, total: 1 } })) }),
    launch: (_exe, args) => { flags.push(args[0]); if (args[0] === '--pod-signout') group = 'needs_login'; }, sleep: async () => {} });
  await s.login(); await s.signOut();
  assert.deepEqual(flags, ['--pod-login', '--pod-signout']);
  assert.equal((await s.status()).connection, 'needs_login');
});

test('use bundled quits the old app then bootstraps the packaged copy', async t => {
  const dir = temp(t); const exe = path.join(dir, 'Muse4AI.exe'); fs.writeFileSync(exe, 'fake');
  let running = true; let patched = false; let key = null; const flags = [];
  const s = new Supervisor({ exe, dir, secrets: { get: () => key, set: k => { key = k; } },
    request: async route => ({ status: route === '/v1/health' ? running ? 200 : 503 : key ? 200 : 401, body: Buffer.from(JSON.stringify({ pod: patched })) }),
    launch: (_exe, args) => { flags.push(args[0]); if (args[0] === '--quit') running = false; else { running = patched = true; const cfg = JSON.parse(fs.readFileSync(args[2])); fs.writeFileSync(cfg.keyOut, 'private'); } }, sleep: async () => {} });
  await s.ensure(); assert.equal(s.state.muse4ai, 'outdated');
  await s.useBundled(); assert.equal(s.state.muse4ai, 'running');
  assert.deepEqual(flags, ['--quit', '--hidden']);
});

test('submit distinguishes connection refusal from reset and timeout after send', async t => {
  for (const mode of ['refused', 'reset', 'timeout']) {
    let received = false;
    const bridge = http.createServer((req, _res) => {
      req.resume();
      req.on('end', () => { received = true; if (mode === 'reset') req.socket.destroy(); });
    });
    await listen(bridge);
    const port = bridge.address().port;
    if (mode === 'refused') await close(bridge);
    else t.after(() => close(bridge));
    const request = bridgeClient({ port, secrets: { get: () => 'private' }, timeoutMs: 100 });
    const host = createHost({ token, supervisor: {}, request });
    const base = await listen(host); t.after(() => close(host));
    const response = await fetch(base + '/v1/jobs', { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Idempotency-Key': 'id-1' }, body: JSON.stringify(job) });
    assert.equal(response.status, mode === 'refused' ? 503 : 504);
    assert.equal((await response.json()).code, mode === 'refused' ? 'bridge_unreachable' : 'submit_ambiguous');
    assert.equal(received, mode !== 'refused');
  }
});

test('decrypted bridge key is cached, invalidated on set and re-read after 401', async t => {
  const dir = temp(t); let decryptions = 0;
  const cipher = (bytes, decrypt) => {
    if (decrypt) { decryptions++; return Buffer.from(bytes.toString().slice(4)); }
    return Buffer.from('enc:' + bytes.toString());
  };
  const store = new SecretStore(dir, cipher);
  store.set('old'); assert.equal(store.get(), 'old'); assert.equal(store.get(), 'old');
  assert.equal(decryptions, 1);
  store.set('current'); assert.equal(store.get(), 'current'); assert.equal(decryptions, 2);
  // Simulate key rotation by another process while this process still caches a key.
  fs.writeFileSync(store.file, 'enc:rotated');
  const seen = [];
  const bridge = http.createServer((req, res) => {
    seen.push(req.headers.authorization);
    res.writeHead(seen.length === 1 ? 401 : 200); res.end('{}');
  });
  await listen(bridge); t.after(() => close(bridge));
  const request = bridgeClient({ port: bridge.address().port, secrets: store });
  assert.equal((await request('/v1/status')).status, 401);
  assert.equal(decryptions, 2);
  assert.equal((await request('/v1/status')).status, 200);
  assert.equal((await request('/v1/status')).status, 200);
  assert.equal(decryptions, 3);
  assert.deepEqual(seen, ['Bearer current', 'Bearer rotated', 'Bearer rotated']);
  store.invalidate(); store.cipher = () => { throw new Error('DPAPI unavailable'); };
  assert.throws(() => store.get());
  assert.throws(() => store.get());
});
