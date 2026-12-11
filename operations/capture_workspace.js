async names => {
  const request = req => new Promise((ok,no)=>{req.onsuccess=()=>ok(req.result);req.onerror=()=>no(req.error);});
  const inventories=[],rows=[],blobs=new Map();
  const included=new Set(names),matching=name=>included.has(name);
  async function binary(blob) {
    const buffer=await blob.arrayBuffer(), hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',buffer)),b=>b.toString(16).padStart(2,'0')).join('');
    if(!blobs.has(hash)){blobs.set(hash,blob.size);
      for(let pos=0;pos<buffer.byteLength;pos+=49152){const bytes=new Uint8Array(buffer,pos,Math.min(49152,buffer.byteLength-pos));await captureChunk(hash,btoa(String.fromCharCode(...bytes)));}
      if(!buffer.byteLength)await captureChunk(hash,'');
    }
    return hash;
  }
  async function encodeValue(root){
    const seen=new Map(),nodes=[];
    async function visit(value) {
      if(value===undefined)return {type:'undefined'};
      if(typeof value==='bigint')return {type:'bigint',value:String(value)};
      if(typeof value==='number'&&(!Number.isFinite(value)||Object.is(value,-0)))return {type:'number',value:Object.is(value,-0)?'-0':String(value)};
      if(value===null||typeof value!=='object')return value;
      if(seen.has(value))return {ref:seen.get(value)};
      const id=nodes.length;seen.set(value,id);nodes.push(null);
      let n;
      if(value instanceof Blob)n={type:value instanceof File?'File':'Blob',hash:await binary(value),size:value.size,mime:value.type,...(value instanceof File?{name:value.name,modified:value.lastModified}:{})};
      else if(value instanceof Date)n={type:'Date',value:String(value.getTime())};
      else if(value instanceof RegExp)n={type:'RegExp',pattern:value.source,flags:value.flags};
      else if(value instanceof Map){n={type:'Map',entries:[]};for(const [k,v] of value)n.entries.push([await visit(k),await visit(v)]);}
      else if(value instanceof Set){n={type:'Set',values:[]};for(const v of value)n.values.push(await visit(v));}
      else if(value instanceof ArrayBuffer)n={type:'ArrayBuffer',hash:await binary(new Blob([value])),size:value.byteLength};
      else if(ArrayBuffer.isView(value))n={type:value.constructor.name,buffer:await visit(value.buffer),offset:value.byteOffset,length:value.byteLength};
      else {const array=Array.isArray(value);if(!array&&![null,Object.prototype].includes(Object.getPrototypeOf(value)))throw Error('未识别的工作区记录类型');
        n={type:array?'Array':'Object',entries:[],...(array?{length:value.length}:{})};for(const k of Object.keys(value))n.entries.push([k,await visit(value[k])]);}
      nodes[id]=n;return {ref:id};
    }
    return {root:await visit(root),nodes};
  }
  for(const k of Object.keys(localStorage).filter(matching).sort())rows.push({database:'localStorage',store:'',key:k,value:localStorage.getItem(k)});
  for(const {name,version} of (await indexedDB.databases()).filter(d=>matching(d.name)).sort((a,b)=>a.name.localeCompare(b.name))){
    const opening=indexedDB.open(name);opening.onupgradeneeded=()=>opening.transaction.abort();
    const db=await request(opening);
    try {
      const names=Array.from(db.objectStoreNames),tx=names.length?db.transaction(names,'readonly'):null;
      const stores=await Promise.all(names.map(async s=>{const store=tx.objectStore(s);
        const index=Array.from(store.indexNames,k=>{const i=store.index(k);return {name:k,keyPath:i.keyPath,unique:i.unique,multiEntry:i.multiEntry};});
        const [keys,values,count]=await Promise.all([request(store.getAllKeys()),request(store.getAll()),request(store.count())]);
        if(keys.length!==count||values.length!==count)throw Error('记录数不一致');
        return {s,keys,values,info:{name:s,count,keyPath:store.keyPath,autoIncrement:store.autoIncrement,index}};}));
      inventories.push({name,version,stores:stores.map(s=>s.info)});
      for(const {s,keys,values} of stores)for(let i=0;i<keys.length;i++)rows.push({database:name,store:s,key:await encodeValue(keys[i]),value:await encodeValue(values[i])});
    }finally{db.close();}
  }
  return {origin:location.href,databases:inventories,rows,blobs:Object.fromEntries(blobs)};
}
