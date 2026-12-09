import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { timingSafeEqual } from 'node:crypto';
import { hostToken, SecretStore } from './secrets.mjs';
import { Supervisor } from './supervisor.mjs';

export const MAX_IMAGE = 20 * 1024 * 1024;
const idPath = /^\/v1\/(?:jobs\/[A-Za-z0-9_-]{1,100}|assets\/[A-Za-z0-9_-]{1,100}\/content)$/;
const imageMimes = new Set(['image/png', 'image/jpeg', 'image/webp']);
function equal(a, b) { const x = Buffer.from(a ?? ''); const y = Buffer.from(b); return x.length === y.length && timingSafeEqual(x, y); }
export async function readBody(stream, max) {
  const parts = []; let size = 0;
  for await (const p of stream) { size += p.length; if (size > max) throw Object.assign(new Error('too large'), { status: 413 }); parts.push(p); }
  return Buffer.concat(parts);
}

// A fixed loopback destination; native http does not follow redirects or inherit proxy/cookie settings.
export function bridgeClient({ port = 47821, secrets, timeoutMs = 30000 }) {
  return (route, { method = 'GET', body, headers = {}, auth = true } = {}) => new Promise((resolve, reject) => {
    let key;
    try { key = auth ? secrets.get() : null; } catch { reject(new Error('secret store unavailable')); return; }
    if (auth && !key) { reject(new Error('missing key')); return; }
    let connected = false;
    const req = http.request({ hostname: '127.0.0.1', port, path: route, method,
      headers: { ...headers, ...(key ? { Authorization: `Bearer ${key}` } : {}) } }, async res => {
      try {
        if (res.statusCode === 401) secrets.invalidate?.();
        const bytes = await readBody(res, route.startsWith('/v1/assets/') ? MAX_IMAGE : 2 * 1024 * 1024);
        resolve({ status: res.statusCode, body: bytes, type: res.headers['content-type'] ?? 'application/octet-stream' });
      } catch (e) { res.destroy(); reject(e); }
    });
    req.on('socket', socket => {
      if (!socket.connecting) connected = true;
      else socket.once('connect', () => { connected = true; });
    });
    const timer = setTimeout(() => req.destroy(new Error('bridge deadline')), timeoutMs);
    req.on('close', () => clearTimeout(timer));
    req.on('error', error => {
      // A reset or timeout is never proof of non-delivery, even before response headers.
      const refused = !connected && ['ECONNREFUSED', 'ENOTFOUND', 'EHOSTUNREACH', 'ENETUNREACH', 'EADDRNOTAVAIL'].includes(error.code);
      reject(Object.assign(new Error('bridge request failed'), { bridgeUnreachable: refused }));
    });
    req.end(body);
  });
}

export function validateJob(v) {
  if (!v || typeof v !== 'object' || Array.isArray(v)) return false;
  if (Object.keys(v).some(k => !['kind', 'prompt', 'mode', 'reference_id', 'reference_ids', 'repeat', 'account'].includes(k))) return false;
  if (v.kind !== 'image' || v.account !== 'auto' || typeof v.prompt !== 'string' || !v.prompt.trim() || v.prompt.length > 4000) return false;
  if (!['text', 'reference'].includes(v.mode) || !Number.isInteger(v.repeat) || v.repeat < 1 || v.repeat > 4) return false;
  const validId = s => typeof s === 'string' && /^[A-Za-z0-9_-]{1,100}$/.test(s);
  if (v.reference_id !== undefined && !validId(v.reference_id)) return false;
  if (v.reference_ids !== undefined && (!Array.isArray(v.reference_ids) || !v.reference_ids.length || v.reference_ids.length > 4 || !v.reference_ids.every(validId))) return false;
  if (v.reference_id && v.reference_ids) return false;
  return v.mode === 'reference' ? !!(v.reference_id || v.reference_ids) : !v.reference_id && !v.reference_ids;
}

export function createHost({ token, supervisor, request }) {
  const server = http.createServer(async (req, res) => {
    const json = (status, body) => { if (!res.headersSent) res.writeHead(status, { 'Content-Type': 'application/json', 'Cache-Control': 'no-store' }); res.end(JSON.stringify(body)); };
    try {
      if ('origin' in req.headers) return json(403, { code: 'origin_forbidden' });
      if (!equal(req.headers.authorization, `Bearer ${token}`)) return json(401, { code: 'unauthorized' });
      const route = req.url ?? ''; const method = req.method;
      if (method === 'GET' && route === '/pod/status') return json(200, await supervisor.status());
      const actions = { '/pod/ensure': 'ensure', '/pod/login': 'login', '/pod/signout': 'signOut', '/pod/use-bundled': 'useBundled' };
      if (method === 'POST' && Object.hasOwn(actions, route)) {
        await readBody(req, 1024); await supervisor[actions[route]](); return json(200, await supervisor.status());
      }
      const get = method === 'GET' && (route === '/v1/status' || idPath.test(route));
      const post = method === 'POST' && ['/v1/references', '/v1/jobs'].includes(route);
      if (!get && !post) return json(404, { code: 'not_found' });
      let body; const headers = {};
      if (post) {
        const reference = route === '/v1/references';
        if (reference && !imageMimes.has(req.headers['content-type'])) return json(415, { code: 'invalid_image' });
        body = await readBody(req, reference ? MAX_IMAGE : 32768);
        if (reference && !body.length) return json(400, { code: 'invalid_image' });
        if (!reference) {
          let value; try { value = JSON.parse(body); } catch { return json(400, { code: 'invalid_request' }); }
          if (!validateJob(value)) return json(400, { code: 'invalid_request' });
          const key = req.headers['idempotency-key'];
          if (typeof key !== 'string' || !/^[\x20-\x7e]{1,100}$/.test(key)) return json(400, { code: 'invalid_idempotency_key' });
          headers['Idempotency-Key'] = key;
        }
        headers['Content-Type'] = reference ? req.headers['content-type'] : 'application/json';
        if (reference) headers['X-File-Name'] = 'reference';
      }
      const r = await request(route, { method, body, headers });
      if (r.status >= 300 && r.status < 400) {
        if (method === 'POST' && route === '/v1/jobs') return json(504, { code: 'submit_ambiguous' });
        return json(502, { code: 'bridge_redirect' });
      }
      res.writeHead(r.status, { 'Content-Type': r.type, 'Cache-Control': 'no-store' }); res.end(r.body);
    } catch (e) {
      if (e.status === 413) return json(413, { code: 'body_too_large' });
      if (req.method === 'POST' && req.url === '/v1/jobs') {
        return json(e.bridgeUnreachable === true ? 503 : 504, { code: e.bridgeUnreachable === true ? 'bridge_unreachable' : 'submit_ambiguous' });
      }
      json(502, { code: 'bridge_unavailable' });
    }
  });
  server.requestTimeout = 40000; server.headersTimeout = 10000;
  return server;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
  const dir = path.join(root, 'data/muse-host');
  const token = hostToken(dir); const secrets = new SecretStore(dir);
  const request = bridgeClient({ secrets });
  const supervisor = new Supervisor({ exe: path.join(root, 'tools/muse4ai/dist/Muse4AI.exe'), dir, secrets, request });
  const server = createHost({ token, supervisor, request });
  server.on('error', () => { process.stderr.write('muse_host_start_failed\n'); process.exitCode = 1; });
  server.listen(Number(process.env.MUSE_HOST_PORT ?? 47830), '127.0.0.1', () => { void supervisor.ensure(); });
}
