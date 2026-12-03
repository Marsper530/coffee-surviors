// Resolve paths created by the preserved runtime, rather than duplicate item IDs.
// The exported alias for the run item table differs between builds (12-01 uses
// `dj`, the earlier build used `di`), so pick it by content instead of by name.
import './native-host.mjs';
import * as linker from '../client/build/soul_linker-JI7_ZzFw.js';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const source='client/build/soul_linker-JI7_ZzFw.js';
const candidates=Object.values(linker).filter(value=>value&&typeof value==='object'&&!Array.isArray(value));
const runItems=candidates.find(value=>{
  const entries=Object.values(value);
  return entries.length>0&&entries.every(item=>item&&typeof item==='object'&&typeof item.id==='string'&&typeof item.slot==='string');
});
assert.ok(runItems,'Preserved run item definitions were not loaded');
const items=Object.values(runItems).filter(item=>typeof item.img==='string');
assert.ok(items.length,'Preserved run item definitions were not loaded');
const paths=[...new Set(items.map(item=>'assets/'+item.img))].sort();
assert.ok(paths.every(path=>/^assets\/runitems\/[a-z0-9_]+\.png$/.test(path)));
process.stdout.write(JSON.stringify({paths,sources:{[source]:createHash('sha256').update(readFileSync(new URL('../'+source,import.meta.url))).digest('hex')}}));
process.exit(0);
