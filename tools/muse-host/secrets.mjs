import fs from 'node:fs';
import path from 'node:path';
import { randomBytes } from 'node:crypto';
import { spawnSync } from 'node:child_process';

export function hostToken(dir) {
  fs.mkdirSync(dir, { recursive: true });
  const file = path.join(dir, 'token');
  try { fs.writeFileSync(file, randomBytes(32).toString('hex'), { flag: 'wx', mode: 0o600 }); }
  catch (e) { if (e.code !== 'EEXIST') throw e; }
  const token = fs.readFileSync(file, 'utf8').trim();
  if (!/^[a-f0-9]{64}$/.test(token)) throw new Error('Invalid host token');
  return token;
}

// Only ciphertext crosses stdout; secrets enter PowerShell through stdin, never command arguments.
export function dpapi(value, decrypt = false) {
  if (process.platform !== 'win32') throw new Error('DPAPI unavailable');
  const operation = decrypt ? 'Unprotect' : 'Protect';
  const script = `Add-Type -AssemblyName System.Security; $v=[Convert]::FromBase64String([Console]::In.ReadToEnd()); $r=[Security.Cryptography.ProtectedData]::${operation}($v,$null,[Security.Cryptography.DataProtectionScope]::CurrentUser); [Console]::Out.Write([Convert]::ToBase64String($r))`;
  const r = spawnSync('powershell.exe', ['-NoProfile', '-NonInteractive', '-Command', script], {
    input: Buffer.from(value).toString('base64'), encoding: 'utf8', windowsHide: true, timeout: 10000,
  });
  if (r.error || r.status !== 0 || !r.stdout.trim()) throw new Error('DPAPI unavailable');
  return Buffer.from(r.stdout.trim(), 'base64');
}

export class SecretStore {
  constructor(dir, cipher = dpapi) { this.file = path.join(dir, 'bridge.dpapi'); this.cipher = cipher; this.cached = undefined; }
  invalidate() { this.cached = undefined; }
  get() {
    if (this.cached !== undefined) return this.cached;
    // Failed decryptions are never cached or replaced by a plaintext fallback.
    const key = fs.existsSync(this.file) ? this.cipher(fs.readFileSync(this.file), true).toString('utf8') : null;
    this.cached = key;
    return key;
  }
  set(key) {
    this.invalidate();
    const encrypted = this.cipher(Buffer.from(key));
    const temp = this.file + '.tmp';
    fs.writeFileSync(temp, encrypted, { mode: 0o600 });
    fs.renameSync(temp, this.file);
  }
}
