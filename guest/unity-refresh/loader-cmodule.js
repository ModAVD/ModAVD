'use strict';
// SPDX-License-Identifier: Apache-2.0
// Only naturally occurring IL2CPP resolution and Unity setter calls are observed.
// No manual resolver, getter or setter calls, spawn gating, or fallback mapping.
const pin='d0ba7848d4f5953683f5c28db801027113200899a77e8ff179d346a58d83e672';
const signature=/^UnityEngine\.Application::set_targetFrameRate(?:\(System\.Int32\))?$/;
const protection=/(?:anogs|tersafe|anticheat|anti-cheat|tss_sdk)/i;
let cm, resolveListener, setterListener, setter, refused=false, closed=false;
let observed=0, modified=0, requests=new Set();

function appModule(c,name) {
  const m=Process.getModuleByName(name), dir=c.apk.slice(0,-'/base.apk'.length);
  if (!m.path.startsWith(dir+'/lib/') && !m.path.startsWith(c.apk+'!/lib/'))
    throw Error('Wrong selected APK module');
  return m;
}
function verify(c) {
  if (Process.id!==c.pid||Process.arch!=='x64'||
      !/^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$/.test(c.package)||
      !/^\/data\/app\/[A-Za-z0-9_~./=-]+\/base\.apk$/.test(c.apk)||c.apk.split('/').includes('..'))
    throw Error('Wrong process/ABI');
  const file=new File('/proc/self/cmdline','rb');
  try {
    const b=new Uint8Array(file.readBytes(128)),end=b.indexOf(0);
    if(end<0||String.fromCharCode(...b.subarray(0,end))!==c.package) throw Error('Wrong package');
  } finally { file.close(); }
  if(Process.enumerateModules().some(m=>protection.test(m.name))) throw Error('Protected app; stop');
  const threads=Process.enumerateThreads().filter(t=>t.name==='UnityMain');
  if(threads.length!==1) throw Error('Unknown UnityMain');
  return {thread:threads[0].id,unity:appModule(c,'libunity.so'),
    resolver:appModule(c,'libil2cpp.so').getExportByName('il2cpp_resolve_icall')};
}
function contains(module,p) {
  return module.enumerateRanges('r-x').some(r=>p.compare(r.base)>=0&&p.compare(r.base.add(r.size))<0);
}
function detach() {
  closed=true;
  if(setterListener) setterListener.detach();
  if(resolveListener) resolveListener.detach();
  setterListener=null; resolveListener=null;
}
function result() {
  return {observed,modified,requests:[...requests],refused,disposed:cm===null};
}
rpc.exports={
  start(c,bytes) {
    if(cm||closed||!(bytes instanceof ArrayBuffer)||bytes.byteLength!==7008||
        Checksum.compute('sha256',bytes)!==pin||
        !Number.isInteger(c.target)||c.target<=60||c.target>500||
        !Array.isArray(c.rates)||!c.rates.length||c.rates.some(x=>![-1,30,60].includes(x)))
      throw Error('Invalid pinned session');
    const context=verify(c);
    cm=new CModule(bytes);
    try {
      const adjust=new NativeFunction(cm.modavd_unity_adjust_natural_v1,'int',
        ['pointer','int','uint','int','pointer','pointer','pointer']);
      const mask=c.rates.reduce((m,r)=>m|({'-1':1,'30':2,'60':4}[r]),0);
      // Only learn a setter address from an actual named resolver return.
      resolveListener=Interceptor.attach(context.resolver,{
        onEnter(args) {
          this.matches=false;
          if(closed||refused)return;
          try { this.matches=signature.test(args[0].readCString(96)); }
          catch (_) { /* unrelated unreadable name: no action */ }
        },
        onLeave(retval) {
          if(!this.matches||closed||refused)return;
          try {
            const live=verify(c);
            if(!context.resolver.equals(live.resolver)||!contains(live.unity,retval))throw Error('Resolver/setter identity changed');
            if(setterListener){ if(!setter.equals(retval))throw Error('Setter identity changed');return; }
            setter=ptr(retval.toString());
            setterListener=Interceptor.attach(setter,{
              onEnter(args) {
                if(closed||refused)return;
                try {
                  const now=verify(c);
                  if(Process.getCurrentThreadId()!==now.thread)return;
                  if(!context.resolver.equals(now.resolver)||!contains(now.unity,setter))throw Error('Resolver/setter identity changed');
                  const requested=args[0].toInt32();
                  if(!c.rates.includes(requested))return;
                  observed++;
                  const out=Memory.alloc(4); out.writeS32(requested);
                  const code=adjust(Memory.allocUtf8String(c.package),requested,mask,c.target,
                                    now.resolver,setter,out);
                  if(code<0)throw Error('Native guard refused');
                  if(code===0 && out.readS32()===c.target) {
                    args[0]=ptr(c.target); modified++; requests.add(requested);
                  }
                } catch (_) {refused=true;}
              }
            });
          } catch (_) {refused=true;}
        }
      });
    } catch(e) {cm.dispose();cm=null;throw e;}
    return true;
  },
  status(c) {verify(c);return result();},
  stop() {
    detach();
    // No setter/getter invocation during cleanup. Stop future interception;
    // the app may keep its previous value until its own setter or restart.
    Interceptor.flush();
    if(cm){cm.dispose();cm=null;}
    return result();
  }
};
