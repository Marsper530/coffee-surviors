#!/usr/bin/env python3
"""Diagnostic for the cooperative run: why are the party mates invisible?

The party panel shows a row for every mate, but no avatar appears in the
world.  Two things have to be true for the client to draw a mate:

  * runWelcome/runJoin must carry a `look` the sprite builder accepts, and
  * the client must actually send the `k:"me"` frames that move the mate.

This script therefore records three things:

  * every uncaught error / unhandled rejection in the page,
  * every websocket frame the page sends and receives,
  * the state of the cooperative session once the run has started.

Usage:  python3 scripts/coop-ui-diag.py
Env:    COFFEE_UI_URL  (default http://127.0.0.1:8799/)
"""

import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault('COFFEE_UI_URL', 'http://127.0.0.1:8799/')

BASE = os.environ['COFFEE_UI_URL']
BASE_B = os.environ.get('COFFEE_UI_URL_B') or BASE.replace('127.0.0.1', 'localhost')


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


arena = _load('arena', HERE + '/arena-e2e.py')
lobby = _load('lobby', HERE + '/lobby-ui-e2e.py')
e2e = lobby.e2e

# Records page errors and every websocket frame.  The WebSocket wrapper must
# keep the static constants (OPEN, CLOSED, ...): the client checks
# `ws.readyState === WebSocket.OPEN` and would otherwise consider itself
# offline and never send a frame.
RECORDER = """
(function(){
  if(window.__diag) return;
  window.__diag={errs:[],frames:[]};
  window.addEventListener('error',function(e){
    window.__diag.errs.push('error: '+String(e.message||e.error)
      +' @'+(e.filename||'')+':'+(e.lineno||''));
  });
  window.addEventListener('unhandledrejection',function(e){
    var r=e.reason;
    window.__diag.errs.push('rejection: '+(r&&r.stack?r.stack:String(r)));
  });
  var OW=window.WebSocket;
  function WS(url,protos){
    var ws=protos?new OW(url,protos):new OW(url);
    ws.addEventListener('message',function(ev){
      try{
        var d=JSON.parse(ev.data);
        window.__diag.frames.push({dir:'in',url:String(url),t:d.t,
          k:(d.d&&d.d.k)||d.k||null,d:d});
      }catch(e){}
    });
    var os=ws.send.bind(ws);
    ws.send=function(s){
      try{
        var d=JSON.parse(s);
        window.__diag.frames.push({dir:'out',url:String(url),t:d.t,
          k:(d.d&&d.d.k)||d.k||null,d:d});
      }catch(e){}
      return os(s);
    };
    return ws;
  }
  WS.prototype=OW.prototype;
  try{ Object.getOwnPropertyNames(OW).forEach(function(k){
    try{ WS[k]=OW[k]; }catch(e){} }); }catch(e){}
  window.WebSocket=WS;
})();
"""

PARTY_SIZE = """(() => {
  const g = window.__lobby;
  if (!g || !g.party) return 0;
  return g.party.members ? g.party.members.length : 0;
})()"""

DIAG = """(() => {
  const d = window.__diag || {errs:[],frames:[]};
  const out = {errs: d.errs.slice(0, 40), frames: [], summary: {}};

  // Summarise the frames instead of dumping them: the run sends "me" and
  // "mobs" several times per second and the dump drowns everything else.
  const counts = {};
  for (const f of d.frames) {
    if (f.t !== 'run' && f.t !== 'runWelcome' && f.t !== 'runJoin'
        && f.t !== 'runLeave' && f.t !== 'runHost') continue;
    const slim = {dir: f.dir, t: f.t, k: f.k};
    if (f.t === 'runWelcome') {
      slim.me = f.d.me; slim.host = f.d.host;
      slim.mates = (f.d.mates || []).map(m => ({
        mid: m.mid, name: m.name, look: m.look}));
    } else if (f.t === 'runJoin') {
      slim.m = f.d.m;
    } else if (f.t === 'run') {
      slim.from = f.d.from; slim.dk = f.d.d && f.d.d.k;
      if (f.d.d && f.d.d.k === 'me') {
        slim.me = {x: f.d.d.x, y: f.d.d.y, hp: f.d.d.hp, mhp: f.d.d.mhp};
      }
    }
    const key = slim.dir + ' ' + slim.t + ' ' + (slim.dk || slim.t);
    counts[key] = (counts[key] || 0) + 1;
    if (counts[key] <= 2) out.frames.push(slim);
  }
  out.summary = counts;

  // The decisive measurement: the client hides a mate's name label when
  // its sprite failed to load ("label.hidden = !avatar.player"), so the
  // label element exists either way.  Counting labels proves nothing.
  const labels = [...document.querySelectorAll('#run-labels .run-mate')];
  out.labels = labels.map(n => ({
    text: (n.textContent || '').trim(),
    hidden: n.hidden,
    display: getComputedStyle(n).display,
    visibility: getComputedStyle(n).visibility,
    opacity: getComputedStyle(n).opacity,
    left: n.style.left, top: n.style.top,
  }));
  const rows = [...document.querySelectorAll('#run-party .rp-row')];
  out.rows = rows.map(n => (n.textContent || '').trim());
  out.waitHidden = (() => {
    const w = document.getElementById('party-wait');
    return w ? (w.classList.contains('hidden') ? 'hidden' : 'visible') : 'missing';
  })();
  out.timer = (document.querySelector('#timer') || {}).innerText || '';
  out.stageCanvases = document.querySelectorAll('#stage canvas').length;
  out.stageChildren = (document.getElementById('stage') || {children:[]}).children.length;
  return JSON.stringify(out);
})()"""


def wait_for(fn, timeout=45, step=1.0):
    end = time.time() + timeout
    last = None
    while time.time() < end:
        last = fn()
        if last:
            return last
        time.sleep(step)
    return last


def new_tab(base):
    import urllib.parse
    import urllib.request
    req = urllib.request.Request(
        'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(base), method='PUT')
    try:
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    except Exception:
        req = urllib.request.Request(
            'http://127.0.0.1:18800/json/new?' + urllib.parse.quote(base))
        tid = json.load(urllib.request.urlopen(req, timeout=15))['id']
    tab = arena.Tab(tid)
    tab.setup()
    tab.send("Page.addScriptToEvaluateOnNewDocument", {"source": RECORDER})
    return tab, tid


def click_primary(tab, timeout=40):
    expr = """(()=>{
      const bs=[...document.querySelectorAll('#npc-dialog button')].filter(b=>!b.disabled);
      if(!bs.length) return 'no-btn';
      const p=bs.find(b=>b.classList.contains('primary'));
      const b=p||bs[bs.length-1];
      b.click(); return 'ok';})()"""
    end = time.time() + timeout
    last = ''
    while time.time() < end:
        last = tab.evaluate(expr, 6)
        if last in ('ok', 'no-btn', 'disabled'):
            return last
        time.sleep(1.0)
    return 'timeout:' + str(last)


def main():
    a = e2e.make_account('DA')
    b = e2e.make_account('DB')
    print('A:', a['id'], a['char'], ' B:', b['id'], b['char'], flush=True)
    ta, ida = new_tab(BASE)
    tb, idb = new_tab(BASE_B)
    try:
        lobby.login(ta, a)
        lobby.login(tb, b)
        peer = wait_for(lambda: (ta.evaluate("""(()=>{const g=window.__lobby;
          if(!g)return '';
          for(const [id,o] of g.others) if(o.name===%s) return String(id);
          return '';})()""" % json.dumps(b['char']), 8) or '').strip(), timeout=40)
        print('peer:', peer, flush=True)
        ta.evaluate("""(()=>{const g=window.__lobby;
          g.net.send({t:'partyInvite', id:%s}); return 'sent';})()""" % peer)
        wait_for(lambda: tb.evaluate("""(()=>{const d=document.getElementById('npc-dialog');
          return (d&&!d.classList.contains('hidden'))?1:'';})()""", 8), timeout=30)
        print('accept:', click_primary(tb), flush=True)
        wait_for(lambda: (ta.evaluate(PARTY_SIZE, 8) or 0) >= 2, timeout=30)
        print('party size A:', ta.evaluate(PARTY_SIZE, 8), flush=True)
        ta.evaluate("""(()=>{const g=window.__lobby;
          g.proposeTrip({stage:'prontera',
            diff:{count:1,damage:1,hp:1,speed:1,events:1,bank:0}});
          return 'sent';})()""")
        time.sleep(3)
        print('A ready:', click_primary(ta), flush=True)
        time.sleep(1.5)
        print('B ready:', click_primary(tb), flush=True)

        # Wait until the run is live on both sides.
        def in_run(tab):
            return tab.evaluate("""(()=>{
              const w=document.getElementById('party-wait');
              return (w&&!w.classList.contains('hidden'))?1:'';})()""", 8)

        wait_for(lambda: in_run(ta) and in_run(tb), timeout=120, step=2)
        time.sleep(12)   # let the clients send their first k:"me" frames

        for label, tab in (('A', ta), ('B', tb)):
            raw = tab.evaluate(DIAG, 20)
            print()
            print('===== %s =====' % label, flush=True)
            if not raw or raw.startswith('('):
                print('  (no diag)', raw, flush=True)
                continue
            data = json.loads(raw)
            print('  errors: %d' % len(data['errs']), flush=True)
            for e in data['errs'][:12]:
                print('    !', e[:300], flush=True)
            print('  labels: %s' % json.dumps(data['labels'], ensure_ascii=False), flush=True)
            print('  rows  : %s' % data['rows'], flush=True)
            print('  wait  : %s   timer=%s' % (data['waitHidden'], data['timer']), flush=True)
            print('  stage : canvases=%s children=%s' %
                  (data['stageCanvases'], data['stageChildren']), flush=True)
            print('  frame counts:', flush=True)
            for k, v in sorted(data['summary'].items()):
                print('    %-24s %d' % (k, v), flush=True)
            print('  first frames:', flush=True)
            for f in data['frames']:
                if f['t'] == 'runWelcome':
                    print('    in  runWelcome me=%s host=%s mates=%s' %
                          (f.get('me'), f.get('host'),
                           json.dumps(f.get('mates'), ensure_ascii=False)[:500]),
                          flush=True)
                elif f['t'] == 'runJoin':
                    print('    in  runJoin m=%s' % json.dumps(f.get('m'), ensure_ascii=False)[:300],
                          flush=True)
                elif f['t'] == 'run':
                    extra = ''
                    if f.get('me'):
                        extra = ' x=%s y=%s hp=%s' % (f['me'].get('x'), f['me'].get('y'),
                                                     f['me'].get('hp'))
                    print('    %s run from=%s k=%s%s' %
                          (f['dir'], f.get('from'), f.get('dk'), extra), flush=True)
                else:
                    print('    %s %s' % (f['dir'], f['t']), flush=True)
            print('  page exceptions:', flush=True)
            for row in tab.logs[:10]:
                print('    ', str(row)[:300], flush=True)
    except Exception as error:
        import traceback
        traceback.print_exc()
    finally:
        import urllib.request
        for tid in (ida, idb):
            try:
                urllib.request.urlopen(
                    urllib.request.Request('http://127.0.0.1:18800/json/close/' + tid),
                    timeout=5)
            except Exception:
                pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
