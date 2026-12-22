// Offline mock: no Frida or emulator.
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');
const path = require('node:path');
let name = 'com.example.game\0';
let protectedApp = false;
let loads = 0;
const fake = {
  rpc: {},
  Process: {
    id:1234, arch:'x64',
    enumerateModules: () => protectedApp ? [{name:'libanogs.so'}] : [],
    enumerateThreads: () => [{name:'UnityMain',id:1}],
    getModuleByName: () => ({getExportByName:()=>1})
  },
  File: class { readBytes(){return Uint8Array.from(name, c=>c.charCodeAt(0)).buffer;} close(){} },
  Module: {load(){loads++;throw Error('mock loaded');}}
};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'..','loader.js'),'utf8'), fake);
(async()=>{
  const fn=fake.rpc.exports.apply;
  const p='/system/lib64/libmodavd_unity_refresh.modavdunity.so';
  await assert.rejects(fn('com.example.game',2,p,240),/identity mismatch/);
  name='com.other.game\0';
  await assert.rejects(fn('com.example.game',1234,p,240),/Wrong process/);
  name='com.example.game\0';
  protectedApp=true;
  await assert.rejects(fn('com.example.game',1234,p,240),/Protected process/);
  protectedApp=false;
  await assert.rejects(fn('com.example.game',1234,'/tmp/arbitrary.so',240),/legitimate guest/);
  await assert.rejects(fn('com.example.game',1234,p,60),/Unsupported target/);
  assert.equal(loads,0);
  console.log('5 loader guard cases passed');
})().catch(err=>{console.error(err);process.exitCode=1;});
