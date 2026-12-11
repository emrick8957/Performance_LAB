'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const {webcrypto} = require('node:crypto');
// Only code supplied by Runtime from verified installation assets enters this context.
const packet = JSON.parse(fs.readFileSync(0,'utf8'));
const context = vm.createContext({
  TextEncoder,TextDecoder,structuredClone,crypto:webcrypto,payload:packet.payload,
  document:{getElementById(id) {
    if (!Object.hasOwn(packet.config,id)) throw Error('unknown engine resource');
    return {textContent:packet.config[id]};
  }}
}, {codeGeneration:{strings:false,wasm:false}});
vm.runInContext(packet.code,context,{timeout:5000});
const result=vm.runInContext('opsAnalyze(payload)',context,{timeout:20000});
process.stdout.write(JSON.stringify(result));
