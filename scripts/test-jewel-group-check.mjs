// Which member of a boss group the drop belongs to, and when the group
// drops at all.
import {execFileSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
const fixture=JSON.parse(readFileSync('scripts/fixtures/qa-account-coffeeqa1202.json','utf8'));
function call(body,run){
  try{return JSON.parse(execFileSync('node',['scripts/native-ledger.mjs'],{input:JSON.stringify({doc:fixture.doc,body,run}),encoding:'utf8'}));}
  catch(e){return {error:(e.stderr||e.stdout||'').trim()};}
}
const base={character_id:'2zy9xooamx6c9h4w'};
// geffen (tier 3): the kobold trio at 360 (group "kobold"), the leader at 540.
const cap={mob:8,card:4,boss:{kobold:3,kobold_leader:1,gef_argiope:1}};
const run={...base,stage:'geffen',seed:999,cap,request:{},elapsed:600};
const kob=['kobold_axe','kobold_hammer','kobold_mace'];
const drOf=list=>Object.fromEntries(list.map(m=>[m,[1,0]]));
const killsOf=list=>Object.fromEntries(list.map(m=>[m,1]));

const show=(label,r)=>console.log(label,'->',JSON.stringify(r.granted?.jewels??{}),r.error||'');

show('only one of three killed   ', call({op:'loot',key:'a',kills:killsOf(['kobold_axe']),secs:600,disc:0,dr:drOf(['kobold_axe'])},run));
show('two of three killed        ', call({op:'loot',key:'b',kills:killsOf(['kobold_axe','kobold_hammer']),secs:600,disc:0,dr:drOf(['kobold_axe','kobold_hammer'])},run));
show('all three, axe last        ', call({op:'loot',key:'c',kills:killsOf(['kobold_hammer','kobold_mace','kobold_axe']),secs:600,disc:0,dr:drOf(kob)},run));
show('all three, mace last       ', call({op:'loot',key:'d',kills:killsOf(['kobold_axe','kobold_hammer','kobold_mace']),secs:600,disc:0,dr:drOf(kob)},run));
show('trio + leader              ', call({op:'loot',key:'e',kills:killsOf([...kob,'kobold_leader']),secs:600,disc:0,dr:drOf([...kob,'kobold_leader'])},run));
show('leader alone               ', call({op:'loot',key:'f',kills:killsOf(['kobold_leader']),secs:600,disc:0,dr:drOf(['kobold_leader'])},run));
// The engine keeps handles open, so the process would linger after
// the checks are done.
process.exit(0);
