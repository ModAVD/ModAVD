'use strict';
// SPDX-License-Identifier: Apache-2.0
// Explicit, bounded developer session. No auto-discovery, security bypass,
// guest filesystem staging or alternative mapping route.
const sha256 = '0f0c0bacc8ab585ac84e25d2d8acfe28a32ada336ab6736ee6c2596f613a3272';
const protection = /(?:anogs|tersafe|anticheat|anti-cheat|tss_sdk)/i;
let cm = null, native = null, selected = null, pending = null;
let mutationPending = false;

function appModule(c, name) {
  const module = Process.getModuleByName(name);
  const dir = c.apk.slice(0, -"/base.apk".length);
  if (!module.path.startsWith(dir + "/lib/") && !module.path.startsWith(c.apk + "!/lib/"))
    throw Error("Module is not from selected APK: " + name);
  return module;
}

function verify(c) {
  if (Process.id !== c.pid || Process.arch !== 'x64' ||
      typeof c.package !== 'string' || c.package.length >= 128 ||
      !/^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$/.test(c.package) ||
      !['owned', 'async'].includes(c.mode) ||
      typeof c.apk !== 'string' || !/^\/data\/app\/[A-Za-z0-9_~./=-]+\/base\.apk$/.test(c.apk) ||
      c.apk.split('/').includes('..')) throw Error('Process/ABI or config mismatch');
  if (selected && JSON.stringify(c) !== JSON.stringify(selected)) throw Error('Session changed');
  const file = new File('/proc/self/cmdline', 'rb');
  try {
    const bytes = new Uint8Array(file.readBytes(128));
    const end = bytes.indexOf(0);
    if (end < 0 || String.fromCharCode(...bytes.subarray(0,end)) !== c.package)
      throw Error('Wrong selected process');
  } finally { file.close(); }
  if (Process.enumerateModules().some(m => protection.test(m.name)))
    throw Error('Protected process; stop');
  const threads = Process.enumerateThreads().filter(t => t.name === 'UnityMain');
  if (threads.length !== 1) throw Error('No unique UnityMain');
  appModule(c, 'libunity.so');
  const il2cpp = appModule(c, 'libil2cpp.so');
  let boundary = null;
  if (c.mode === 'owned') {
    if (!/^lib[A-Za-z0-9_.-]+\.so$/.test(c.module) ||
        ['libunity.so','libil2cpp.so','libc.so','libdl.so'].includes(c.module) ||
        !/^[A-Za-z_][A-Za-z0-9_]*$/.test(c.symbol)) throw Error('Invalid own-app boundary');
    const owner = appModule(c, c.module);
    boundary = owner.getExportByName(c.symbol);
    if (!owner.enumerateRanges('r-x').some(r => boundary.compare(r.base) >= 0 &&
        boundary.compare(r.base.add(r.size)) < 0)) throw Error('Boundary is not executable in owned module');
  } else if (c.module || c.symbol) throw Error('Mixed invocation modes');
  return {thread: threads[0].id, boundary, resolver: il2cpp.getExportByName('il2cpp_resolve_icall')};
}

function open(c, bytes) {
  verify(c);
  if (cm || pending || selected) throw Error('Existing native session');
  if (!(bytes instanceof ArrayBuffer) || bytes.byteLength !== 8648 ||
      Checksum.compute('sha256', bytes) !== sha256) throw Error('Native payload pin mismatch');
  cm = new CModule(bytes);
  try {
    native = {
      apply: new NativeFunction(cm.modavd_unity_apply_v1, 'int', ['pointer','int','pointer','pointer']),
      restore: new NativeFunction(cm.modavd_unity_restore_v1, 'int', ['pointer','pointer'])
    };
    selected = c;
  } catch (e) {
    cm.dispose(); cm = null; native = null;
    throw e;
  }
}

function invoke(c, target, context) {
  const live = verify(c);
  if (live.thread !== context.thread || Process.getCurrentThreadId() !== context.thread)
    throw Error('Unity thread changed');
  const rates = Memory.alloc(8);
  rates.writeS32(0); rates.add(4).writeS32(0);
  const name = Memory.allocUtf8String(c.package);
  if (target !== null) mutationPending = true;
  const code = target === null ? native.restore(name, rates) :
      native.apply(name, target, live.resolver, rates);
  // Native policy owns rollback and exact state. Failed set may require restore.
  if (target === null && code >= 0) mutationPending = false;
  return {code, before: rates.readS32(), after: rates.add(4).readS32()};
}

function atBoundary(c, target) {
  const context = verify(c);
  if (!native || pending) throw Error('Native session unavailable/busy');
  if (c.mode === 'async') {
    // Explicit developer-only: this can deadlock or crash and is not a known
    // safe player-loop callback. Never use as an automatic product toggle.
    pending = true;
    return Promise.resolve().then(() => Process.runOnThread(context.thread, () => invoke(c,target,context)))
      .finally(() => { pending = null; });
  }
  return new Promise((resolve, reject) => {
    let fired = false;
    const settle = (result, error) => {
      if (fired) return;
      fired = true; clearTimeout(timer); listener.detach(); pending = null;
      if (error) reject(error); else resolve(result);
    };
    const listener = Interceptor.attach(context.boundary, {
      onEnter() {
        if (fired || Process.getCurrentThreadId() !== context.thread) return;
        try { settle(invoke(c,target,context), null); } catch (e) { settle(null,e); }
      }
    });
    const timer = setTimeout(() => settle(null, Error('Owned boundary timed out')), 8000);
    pending = listener;
  });
}

function dispose() {
  if (pending || mutationPending) throw Error('Restore not verified; restart selected test app');
  if (cm) cm.dispose();
  cm = null; native = null; selected = null;
  return true;
}

rpc.exports = {
  probe(c, bytes) {
    open(c,bytes); dispose();
    return {mapped:true, disposed:true};
  },
  async apply(c,target,bytes) {
    if (!Number.isInteger(target) || target <= 60 || target > 500) throw Error('Invalid target');
    open(c,bytes);
    return atBoundary(c,target);
  },
  status(c) { verify(c); if (!cm || !selected) throw Error('No active session'); return true; },
  async restore(c) {
    verify(c);
    if (!mutationPending) { dispose(); return {code:1,before:0,after:0,disposed:true}; }
    const result = await atBoundary(c,null);
    if (result.code >= 0) result.disposed = dispose();
    return result;
  }
};
