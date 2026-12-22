const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');

let name='com.example.owned\0', protectedApp=false, digestOk=true, mapAllowed=true,
    maps=0, disposals=0, callback, detaches=0, rate=60, packageModule=true;
const ptr=n=>({compare:other=>n-other.n, n, add:v=>ptr(n+v)});
const baseConfig={package:'com.example.owned',pid:123,apk:'/data/app/test/base.apk',
  mode:'owned',module:'libowned.so',symbol:'frame_boundary'};
const asyncConfig={...baseConfig,mode:'async',module:'',symbol:''};
const ctx={
  rpc:{}, ArrayBuffer, Uint8Array,
  Process:{
    id:123,arch:'x64',
    enumerateModules:()=>protectedApp?[{name:'libanogs.so'}]:[],
    enumerateThreads:()=>[{name:'UnityMain',id:5}],
    getModuleByName:n=>({path:(packageModule?'/data/app/test/lib/x86_64/':'/system/lib64/')+n,
      getExportByName:()=>ptr(10),enumerateRanges:()=>[{base:ptr(0),size:100}]}),
    getCurrentThreadId:()=>5,
    runOnThread:(_,cb)=>Promise.resolve(cb()),
  },
  File:class {readBytes(){return Uint8Array.from(name,c=>c.charCodeAt(0)).buffer;}close(){}},
  Checksum:{compute:()=>digestOk?'0f0c0bacc8ab585ac84e25d2d8acfe28a32ada336ab6736ee6c2596f613a3272':'0'},
  CModule:class{
    constructor(){if(!mapAllowed)throw Error('mapping refused');maps++;this.modavd_unity_apply_v1='apply';this.modavd_unity_restore_v1='restore';}
    dispose(){disposals++;}
  },
  NativeFunction:function(api){return(...args)=>{const target=api==='apply'?args[1]:60;
      const rates=args[args.length-1];rates.writeS32(rate);rate=target;rates.add(4).writeS32(rate);return 0;};},
  Memory:{alloc(){let v=[0,0];const p=i=>({writeS32:x=>v[i]=x,readS32:()=>v[i],add:()=>p(1)});return p(0);},
    allocUtf8String:x=>x},
  Interceptor:{attach(_,cb){callback=cb;return{detach(){detaches++;}};}},
  setTimeout,clearTimeout,
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'..','loader-cmodule.js'),'utf8'),ctx);
(async()=>{
  const rpc=ctx.rpc.exports, bytes=new ArrayBuffer(8648);
  assert.throws(()=>rpc.probe({...baseConfig,pid:9},bytes),/mismatch/);
  name='com.other.app\0';assert.throws(()=>rpc.probe(baseConfig,bytes),/Wrong selected/);
  name='com.example.owned\0'; protectedApp=true; assert.throws(()=>rpc.probe(baseConfig,bytes),/Protected/);
  protectedApp=false; digestOk=false;assert.throws(()=>rpc.probe(baseConfig,bytes),/pin mismatch/);
  digestOk=true; mapAllowed=false;assert.throws(()=>rpc.probe(baseConfig,bytes),/mapping refused/);
  mapAllowed=true;packageModule=false;assert.throws(()=>rpc.probe(baseConfig,bytes),/not from selected APK/);
  packageModule=true;assert.equal(maps,0);assert.equal(rpc.probe(baseConfig,bytes).disposed,true);
  let result=rpc.apply(baseConfig,240,bytes); assert.equal(rate,60);
  callback.onEnter();result=await result;assert.equal(result.after,240);assert.equal(rate,240);
  assert.throws(()=>rpc.status({...baseConfig,symbol:'wrong'}),/Session changed/);
  result=rpc.restore(baseConfig);callback.onEnter();result=await result;
  assert.equal(result.after,60);assert.equal(result.disposed,true);assert.equal(detaches,2);
  result=await rpc.apply(asyncConfig,240,bytes);assert.equal(result.after,240);
  result=await rpc.restore(asyncConfig);assert.equal(result.after,60);assert.equal(result.disposed,true);
  assert.equal(maps,3);assert.equal(disposals,3);
  console.log('CModule developer guards and both lifecycle modes passed');
})().catch(e=>{console.error(e);process.exitCode=1;});
