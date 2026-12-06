// Minimal non-rendering host for the original build's pure game rules.
globalThis.window=globalThis;
globalThis.addEventListener=()=>{};globalThis.removeEventListener=()=>{};
globalThis.dispatchEvent=()=>true;
globalThis.setInterval=()=>0;
globalThis.matchMedia=()=>({matches:false,addEventListener(){}});
globalThis.localStorage={getItem(){return null},setItem(){},removeItem(){}};
globalThis.sessionStorage=globalThis.localStorage;
globalThis.document={
  createElement:()=>({relList:{supports:()=>true},style:{},getContext:()=>null,addEventListener(){}}),
  documentElement:{style:{}},querySelectorAll:()=>[],addEventListener(){},hasFocus:()=>true,
  body:{classList:{contains:()=>false},addEventListener(){},append(){}},
  getElementById:()=>null,querySelector:()=>null,
};
globalThis.location={href:'http://localhost/',hostname:'localhost',search:'',origin:'http://localhost'};
Object.defineProperty(globalThis,'navigator',{value:{userAgent:'node',platform:'Linux',hardwareConcurrency:2},configurable:true});
try {
  const chunks=[];for await(const c of process.stdin)chunks.push(c);
  const {doc,body,run}=JSON.parse(Buffer.concat(chunks).toString('utf8'));
  const m=await import('../native-engine.mjs');
  const result=m.nativeTransaction(doc,body,run);
  // On Linux a pipe write is asynchronous; exiting early truncates large saves.
  await new Promise((resolve,reject)=>process.stdout.write(JSON.stringify(result),error=>error?reject(error):resolve()));
  process.exit(0);
}catch(e){
  // The engine names the field that made it refuse the request
  // ("bad|loot.monster:xyz").  The reason travels with the code so the
  // server can write it down instead of only knowing that something was
  // refused.
  const message=String(e?.message??'');
  const known=['bad','missing','unsupported'];
  const code=known.find(c=>message===c||message.startsWith(c+'|'));
  process.stderr.write(code?message:'native');
  process.exit(1);
}
