import fs from 'node:fs';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { randomUUID } from 'node:crypto';

export function connectionState(s) {
  if (s.key?.scope === 'status' || s.capabilities?.image_from_text === false) return 'error';
  const a = s.accounts;
  if (!a) return 'error';
  const items = a.items ?? [];
  const usable = items.filter(i => !['exhausted', 'weekly_full'].includes(i.quota?.tier));
  if (a.ready > 0 && (!items.length || usable.some(i => i.group === 'ready'))) return 'ready';
  if (items.length && !usable.length) return 'quota_limited';
  if (a.needs_user > 0 || a.total === 0) return 'needs_login';
  if (a.ready > 0) return 'quota_limited';
  return 'error';
}

export class Supervisor {
  constructor({ exe, dir, secrets, request, proxyPort = 47822, timeout = 60000,
    launch = (file, args) => {
      const child = spawn(file, args, { detached: true, stdio: 'ignore', windowsHide: true });
      child.on('error', () => {}); child.unref();
    }, sleep = ms => new Promise(r => setTimeout(r, ms)), now = Date.now }) {
    Object.assign(this, { exe, dir, secrets, request, proxyPort, timeout, launch, sleep, now });
    this.state = { muse4ai: 'starting', connection: 'error', message: null };
  }
  async health() {
    try { const r = await this.request('/v1/health', { auth: false }); return r.status === 200 ? JSON.parse(r.body) : null; }
    catch { return null; }
  }
  async keyWorks() {
    try { return !!this.secrets.get() && (await this.request('/v1/status')).status === 200; } catch { return false; }
  }
  ensure() {
    this.pending ??= this.doEnsure().finally(() => { this.pending = null; });
    return this.pending;
  }
  async doEnsure() {
    let request, keyOut;
    try {
      if (!fs.existsSync(this.exe)) { this.state.muse4ai = 'not_installed'; return; }
      let health = await this.health();
      if (health && health.pod !== true) { this.state.muse4ai = 'outdated'; this.state.message = 'Phiên bản Muse4AI khác đang chạy.'; return; }
      if (health && await this.keyWorks()) { this.state.muse4ai = 'running'; this.state.message = null; return; }
      this.state.muse4ai = 'starting';
      fs.mkdirSync(this.dir, { recursive: true });
      const id = randomUUID();
      request = path.join(this.dir, `${id}.json`); keyOut = path.join(this.dir, `${id}.key`);
      fs.writeFileSync(request, JSON.stringify({ keyOut, proxyPort: this.proxyPort, rotateKey: true }), { mode: 0o600 });
      this.launch(this.exe, ['--hidden', '--pod-bootstrap', request]);
      const until = this.now() + this.timeout;
      while (this.now() < until) {
        await this.sleep(500);
        if (fs.existsSync(keyOut)) {
          const key = fs.readFileSync(keyOut, 'utf8').trim();
          try { if (key) this.secrets.set(key); } finally { fs.rmSync(keyOut, { force: true }); }
        }
        health = await this.health();
        if (health && health.pod !== true) { this.state.muse4ai = 'outdated'; return; }
        if (health?.pod === true && await this.keyWorks()) { this.state.muse4ai = 'running'; this.state.message = null; return; }
      }
      throw new Error('startup timeout');
    } catch { this.state = { muse4ai: 'failed', connection: 'error', message: 'Không thể khởi động Muse4AI hoặc mở kho khóa Windows.' }; }
    finally {
      if (request) fs.rmSync(request, { force: true });
      if (keyOut) fs.rmSync(keyOut, { force: true });
    }
  }
  async status() {
    // These are protocol support claims, never a generation-success receipt.
    // The host implements job polling/download and validates 1..4 references.
    const capabilities = { image_from_text: false, image_from_reference: false,
      multi_reference: false, async_handles: true, download: true,
      size_control: false, aspect_control: false, transparent_output: false,
      usage_reporting: false, idempotency: false };
    if (this.state.muse4ai === 'running') {
      try {
        const r = await this.request('/v1/status');
        const status = r.status === 200 ? JSON.parse(r.body) : null;
        this.state.connection = status ? connectionState(status) : 'error';
        if (status && this.state.connection !== 'error') {
          // Muse4AI does not report capabilities; this host implements references 1..4
          // through the bridge's /v1/references and reference_ids on /v1/jobs.
          capabilities.image_from_text = true;
          capabilities.image_from_reference = true;
          capabilities.multi_reference = true;
        }
      } catch { this.state.connection = 'error'; }
    } else this.state.connection = 'error';
    return { ...this.state, capabilities };
  }
  async login() { await this.ensure(); if (this.state.muse4ai === 'running') this.launch(this.exe, ['--pod-login']); }
  async signOut() {
    await this.ensure();
    if (this.state.muse4ai !== 'running') return;
    this.launch(this.exe, ['--pod-signout']);
    const until = this.now() + this.timeout;
    while (this.now() < until) { await this.sleep(500); if ((await this.status()).connection === 'needs_login') return; }
    this.state.message = 'Đăng xuất chưa hoàn tất. Kiểm tra cửa sổ Muse4AI.';
  }
  async useBundled() {
    if (!fs.existsSync(this.exe)) { this.state.muse4ai = 'not_installed'; return; }
    this.launch(this.exe, ['--quit']);
    const until = this.now() + this.timeout;
    while (this.now() < until) { await this.sleep(500); if (!await this.health()) return this.ensure(); }
    this.state.muse4ai = 'outdated'; this.state.message = 'Hãy đóng Muse4AI đang chạy rồi thử lại.';
  }
}
