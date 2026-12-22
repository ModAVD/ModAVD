const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs'),path=require('node:path');
let thread=5,disposed=0,adjustments=0;
const listeners=new Map();
const ptr=n=>({n:Number(n),compare:o=>Number(n)-o.n,add:v=>ptr(Number(n)+v),
  equals:o=>Number(n)===o.n,toString:()=>String(n),toInt32:()=>Number(n)});
const c={package:'com.example.game',pid:123,apk:'/data/app/test/base.apk',target:240,rates:[60]};
const ctx={rpc:{},ArrayBuffer,Uint8Array,ptr,
  Process:{id:123,arch:'x64',
    enumerateThreads:()=>[{name:'UnityMain',id:5}],getCurrentThreadId:()=>thread,
    getModuleByName:n=>({path:'/data/app/test/lib/x86_64/'+n,getExportByName:()=>ptr(100),
      enumerateRanges:()=>[{base:ptr(200),size:100}]})},
  File:class{readBytes(){return Uint8Array.from('com.example.game\0',c=>c.charCodeAt(0)).buffer}close(){}},
  Checksum:{compute:()=>'4b953ac1d8495e078d2b162dea9f32bf44fa4b18f1108388b7ef697b83aa4429'},
  CModule:class{constructor(){this.modavd_unity_adjust_natural_v1=1}dispose(){disposed++}},
  NativeFunction:function(){return(_p,r,e,t,_resolver,_setter,out)=>{adjustments++;out.writeS32(t);return e===4&&r===60?0:1;}},
  Memory:{alloc(){let v=0;return{writeS32:x=>v=x,readS32:()=>v}},allocUtf8String:x=>x},
  Interceptor:{attach(p,h){listeners.set(p.n,h);return{detach(){listeners.delete(p.n)}}},flush(){}}
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'..','loader-cmodule.js'),'utf8'),ctx);
const rpc=ctx.rpc.exports;
assert.equal(rpc.start(c,new ArrayBuffer(6584)),true);
const resolver=listeners.get(100), state={};
resolver.onEnter.call(state,[{readCString:()=> 'other'}]); resolver.onLeave.call(state,ptr(220));
assert.equal(listeners.has(220),false);
resolver.onEnter.call(state,[{readCString:()=> 'UnityEngine.Application::set_targetFrameRate(System.Int32)'}]);
resolver.onLeave.call(state,ptr(220));
assert.equal(listeners.has(220),true);
const setter=listeners.get(220);
let args=[ptr(30)]; setter.onEnter(args); assert.equal(args[0].n,30);
args=[ptr(60)];thread=7;setter.onEnter(args);assert.equal(args[0].n,60);
thread=5;setter.onEnter(args);assert.equal(args[0].n,240);assert.equal(adjustments,1);
args=[ptr(60)];setter.onEnter(args);assert.equal(args[0].n,240);assert.equal(adjustments,2);
const stopped=rpc.stop();assert.equal(stopped.modified,2);assert.equal(stopped.refused,false);
assert.equal(stopped.disposed,true);assert.equal(disposed,1);assert.equal(listeners.size,0);
console.log('Natural setter observation, policy gate, repeated adjustment and cleanup passed');
