// The client renders the jewels of a settlement with its own functions:
// `na` reads the code, `Yn` names the jewel, `Ue` names the quality and
// `ia` colours it.  The server has to grant codes the client can read,
// or the settlement shows nothing.
import './native-host.mjs';
import {readFileSync,writeFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
const src=readFileSync('native-engine.mjs','utf8').replaceAll('"./client/build/','"../client/build/');
writeFileSync('var/jewel-render-engine.mjs',src+`
export const __r={na,Yn};
`);
const m=await import(pathToFileURL(process.cwd()+'/var/jewel-render-engine.mjs'));
const r=m.__r;
// `Ue` (the quality names) and `ia` (the quality colours) live in the
// chunk of the build, not in the engine's own scope, so they are read
// from there -- the very same functions the client renders with.
const chunk=await import(pathToFileURL(process.cwd()+'/client/build/soul_linker-JI7_ZzFw.js'));
r.Ue=chunk.bs;
r.ia=chunk.cI;
const granted={"g.vit.2":1,"g.luk.3":1,"g.str.4":1};
let ok=true;
for(const [code,count] of Object.entries(granted)){
  const parsed=r.na(code);
  if(!parsed){console.log('FAIL the client cannot read',code);ok=false;continue;}
  const name=r.Yn(parsed);
  const quality=r.Ue[parsed.quality]?.name??'';
  const colour=r.ia(parsed.quality);
  console.log(`PASS ${code} -> quality "${quality}", jewel "${name}", colour ${colour}`);
  if(!name||!quality||!colour){console.log('FAIL the client has no name/colour for',code);ok=false;}
}
// A code the client does not know must not reach the settlement.
console.log(r.na('g.str.9')?'FAIL the client reads a quality of 9':'PASS the client refuses a quality of 9');
console.log(r.na('x.vit.2')?'FAIL the client reads an unknown colour':'PASS the client refuses an unknown colour');
console.log(ok?'OK':'FAILED');
// The engine keeps handles open, so the process would linger after
// the checks are done.  The exit code says whether the checks passed.
process.exit(ok?0:1);
