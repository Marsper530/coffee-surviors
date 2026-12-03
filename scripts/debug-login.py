#!/usr/bin/env python3
"""Debug the login -> lobby step used by the browser acceptance suites."""
import importlib.util
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault('COFFEE_UI_URL', 'http://127.0.0.1:8799/')
BASE = os.environ['COFFEE_UI_URL']

def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

arena = _load('arena', HERE + '/arena-e2e.py')
lobby = _load('lobby', HERE + '/lobby-ui-e2e.py')
e2e = lobby.e2e

def new_tab(base):
    import urllib.parse, urllib.request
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
    return tab, tid

def dump(tab, label):
    raw = tab.evaluate("""(()=>JSON.stringify({
      href:location.href,
      bodyClass:document.body.className,
      visible: [...document.querySelectorAll('.screen,#loading,#lobby-online,#npc-dialog,#slots,#btn-play')]
        .filter(e=>e.getClientRects().length>0).map(e=>e.id||e.className),
      dialogHidden:(document.getElementById('npc-dialog')||{className:'?'}).className,
      dialogText:((document.getElementById('npc-dialog')||{}).innerText||'').replace(/\\s+/g,' ').slice(0,200),
      dialogButtons:[...document.querySelectorAll('#npc-dialog button')].map(b=>b.textContent.trim()+'|lb='+(b.dataset.lb||'')),
      lobby:typeof window.__lobby,
      myId:(window.__lobby||{}).myId,
      status:(window.__lobby||{}).status,
      session:!!localStorage.getItem('ro-survivors-session'),
    }))()""", 10)
    print('  [%s]' % label, raw, flush=True)

def main():
    acct = e2e.make_account('DBG')
    tab, tid = new_tab(BASE)
    try:
        print('=== 1. set session + reload ===', flush=True)
        tab.evaluate("""(() => {
          localStorage.setItem('ro-survivors-session', %s);
          return 'set';
        })()""" % json.dumps(json.dumps({
            'token': acct['token'], 'id': acct['id'],
            'name': acct['name'], 'guest': False})))
        tab.evaluate('location.reload()', 8)
        for i in range(6):
            time.sleep(5)
            dump(tab, 'reload+%ds' % ((i+1)*5))

        print('=== 2. splash / slot / play ===', flush=True)
        print('  開始遊戲:', tab.click("開始遊戲"), flush=True)
        time.sleep(6)
        dump(tab, 'after-splash')
        tab.evaluate("""(()=>{const s=document.querySelector('#slots');
          const sl=s&&s.querySelector('.slot[data-i="0"]'); if(sl)sl.click(); return 'sel';})()""")
        time.sleep(3)
        dump(tab, 'after-slot')
        print('  play:', tab.evaluate("""(()=>{const b=document.querySelector('#btn-play');
          if(!b)return 'no-btn'; if(b.disabled) return 'disabled'; b.click(); return 'play';})()"""), flush=True)
        time.sleep(14)
        dump(tab, 'after-play')

        print('=== 3. lobby picker attempts ===', flush=True)
        for i in range(8):
            tab.evaluate("""(()=>{const e=document.getElementById('lobby-online');
              if(e)e.click(); return 'clicked';})()""")
            time.sleep(1.5)
            dump(tab, 'lobby-try%d' % i)
            picked = tab.evaluate("""(()=>{const b=document.querySelector(
              '#npc-dialog button[data-lb="1"]'); if(!b) return 'no-lobby-btn';
              b.click(); return 'lb1';})()""")
            print('    picked:', picked, flush=True)
            if tab.evaluate("""(()=>{const g=window.__lobby;
              return !!(g&&typeof g.myId==='number'&&g.myId>=0);})()"""):
                print('    JOINED', flush=True)
                break
            time.sleep(1)

        print('=== 4. logs ===', flush=True)
        for row in tab.logs[-25:]:
            print('  ', ' | '.join(str(x)[:200] for x in row), flush=True)
        print('  dialogs:', tab.dialogs[:6], flush=True)
    finally:
        import urllib.request
        try:
            urllib.request.urlopen(
                urllib.request.Request('http://127.0.0.1:18800/json/close/' + tid), timeout=5)
        except Exception:
            pass

if __name__ == '__main__':
    raise SystemExit(main())
