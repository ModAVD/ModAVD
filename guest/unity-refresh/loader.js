'use strict';
// Standard developer instrumentation transport only. All Unity resolution,
// argument policy, mutation and restoration are implemented in the native .so.
const protection = /(?:anogs|tersafe|anticheat|anti-cheat|tss_sdk)/i;
let native = null;
let activePackage = null;
function verify(pkg, pid) {
  if (!/^[a-zA-Z][a-zA-Z0-9_]*(?:\.[a-zA-Z][a-zA-Z0-9_]*)+$/.test(pkg) || Process.id !== pid)
    throw Error('App identity mismatch');
  const file = new File('/proc/self/cmdline', 'rb');
  let name;
  try {
    const data = new Uint8Array(file.readBytes(128));
    const nul = data.indexOf(0);
    if (nul < 0) throw Error('No process identity');
    name = String.fromCharCode(...data.subarray(0, nul));
  } finally { file.close(); }
  if (name !== pkg) throw Error('Wrong process');
  if (!['x64', 'arm64'].includes(Process.arch)) throw Error('Unsupported native ABI');
  if (Process.enumerateModules().some(m => protection.test(m.name))) throw Error('Protected process; stop');
  const threads = Process.enumerateThreads().filter(t => t.name === 'UnityMain');
  if (threads.length !== 1) throw Error('No unique UnityMain');
  const il2cpp = Process.getModuleByName('libil2cpp.so');
  Process.getModuleByName('libunity.so');
  return { thread: threads[0].id, resolver: il2cpp.getExportByName('il2cpp_resolve_icall') };
}
function invoke(api, packageName, context, target) {
  return Process.runOnThread(context.thread, () => {
    const data = Memory.alloc(8);
    data.writeS32(0); data.add(4).writeS32(0);
    const name = Memory.allocUtf8String(packageName);
    const code = target === null ? api.restore(name, data) : api.apply(name, target, context.resolver, data);
    return { code, before: data.readS32(), after: data.add(4).readS32() };
  });
}
rpc.exports = {
  async apply(pkg, pid, path, target) {
    if (native || activePackage) throw Error('Existing native session');
    const context = verify(pkg, pid);
    if (!Number.isInteger(target) || target <= 60 || target > 500) throw Error('Unsupported target');
    if (path !== '/system/lib64/libmodavd_unity_refresh.modavdunity.so')
      throw Error('Native payload must be installed through a legitimate guest component path');
    // No alternative path, namespace tricks, APK changes or protection workarounds.
    const library = Module.load(path);
    native = {
      apply: new NativeFunction(library.getExportByName('modavd_unity_apply_v1'), 'int',
        ['pointer','int','pointer','pointer']),
      restore: new NativeFunction(library.getExportByName('modavd_unity_restore_v1'), 'int',
        ['pointer','pointer'])
    };
    activePackage = pkg;
    return invoke(native, pkg, verify(pkg, pid), target);
  },
  async restore(pkg, pid) {
    if (!native) return {code: 1, before: 0, after: 0};
    if (activePackage !== pkg) throw Error('Different selected package');
    const result = await invoke(native, pkg, verify(pkg, pid), null);
    if (result.code >= 0) activePackage = null;
    return result;
  },
  status(pkg, pid) { verify(pkg, pid); return true; }
};
