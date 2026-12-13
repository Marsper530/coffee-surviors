// The jewels of a run, end to end inside the engine.
import {execFileSync} from 'node:child_process';
import {readFileSync} from 'node:fs';

const fixture=JSON.parse(readFileSync('scripts/fixtures/qa-account-coffeeqa1202.json','utf8'));
const doc=fixture.doc;

function call(body,run){
  try{
    const out=execFileSync('node',['scripts/native-ledger.mjs'],{input:JSON.stringify({doc,body,run}),encoding:'utf8'});
    return JSON.parse(out);
  }catch(e){return {error:(e.stderr||e.stdout||'').trim()};}
}

const base={character_id:'2zy9xooamx6c9h4w'};
// geffen: gef_argiope at 180, kobold trio at 360, kobold_leader at 540.
const cap={mob:8,card:4,boss:{kobold:3,kobold_leader:1,gef_argiope:1}};
const run3={...base,stage:'geffen',seed:12345,cap,request:{},elapsed:600};

let r=call({op:'loot',key:'k1',kills:{kobold_leader:1,gef_argiope:1},secs:600,disc:0,dr:{kobold_leader:[1,0],gef_argiope:[1,0]}},run3);
console.log('tier3 solo jewels:', JSON.stringify(r.granted?.jewels), 'err=',r.error);
console.log('  wallet:', JSON.parse(r.doc['account.v1']).jewels);

r=call({op:'loot',key:'k2',kills:{kobold_leader:1,gef_argiope:1},secs:600,disc:0,dr:{kobold_leader:[1,0],gef_argiope:[1,0]}},{...run3,request:{easy:1}});
console.log('tier3 solo easy:', JSON.stringify(r.granted?.jewels), 'err=',r.error);

r=call({op:'loot',key:'k3',kills:{mastering:1},secs:600,disc:0,dr:{mastering:[1,0]}},{...base,stage:'prontera',seed:12345,cap:{mob:8,card:4,boss:{mastering:1}},request:{},elapsed:600});
console.log('tier1 solo jewels:', JSON.stringify(r.granted?.jewels), 'err=',r.error);

const a=call({op:'loot',key:'k4',kills:{kobold_leader:1,gef_argiope:1},secs:600,disc:0,dr:{kobold_leader:[1,0],gef_argiope:[1,0]}},run3);
const b=call({op:'loot',key:'k5',kills:{kobold_leader:1,gef_argiope:1},secs:600,disc:0,dr:{kobold_leader:[1,0],gef_argiope:[1,0]}},run3);
const c=call({op:'loot',key:'k6',kills:{kobold_leader:1,gef_argiope:1},secs:600,disc:0,dr:{kobold_leader:[1,0],gef_argiope:[1,0]}},{...run3,seed:778});
console.log('determinism:',JSON.stringify(a.granted?.jewels)===JSON.stringify(b.granted?.jewels),JSON.stringify(a.granted?.jewels));
console.log('other seed:',JSON.stringify(c.granted?.jewels));

// The schedule: a boss that has not appeared yet cannot have died.
r=call({op:'loot',key:'k7',kills:{kobold_leader:1},secs:600,disc:0,dr:{kobold_leader:[1,0]}},{...run3,elapsed:10});
console.log('early boss (10s elapsed) drops nothing:', JSON.stringify(r.granted?.jewels), 'err=',r.error);

// A boss that is not a boss of the stage cannot drop anything.
r=call({op:'loot',key:'k8',kills:{kobold_leader:1,ghostring:1},secs:600,disc:0,dr:{kobold_leader:[1,0],ghostring:[1,0]}},run3);
console.log('a foreign boss adds nothing:', JSON.stringify(r.granted?.jewels), 'err=',r.error);

r=call({op:'groupLoot',key:'g1',kills:{kobold_leader:1,gef_argiope:1},secs:600,disc:0,dr:{kobold_leader:[1,0],gef_argiope:[1,0]}},run3);
console.log('group jewels:', JSON.stringify(r.jewels), 'err=',r.error);

r=call({op:'groupClaim',drops:[],balls:[],jewels:{...r.jewels}} ,null);
console.log('groupClaim granted.jewels:', JSON.stringify(r.granted?.jewels), 'err=',r.error);
console.log('groupClaim wallet:', JSON.parse(r.doc['account.v1']).jewels);

r=call({op:'groupClaim',drops:[],balls:[],jewels:{'g.str.9':1}},null);
console.log('forged code rejected:', r.error, r.error==='bad');
// The engine keeps handles open, so the process would linger after
// the checks are done.
process.exit(0);
