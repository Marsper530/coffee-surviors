#!/usr/bin/env python3
"""Player trading acceptance against the local plaza WebSocket.

The shipped 12-01 client speaks the trade protocol on the plaza socket.
This drives two real clients through the whole exchange and checks that
the server, not the client, decides what happens:

  1. two accounts register, get a character and enter lobby 1
  2. one asks the other to trade, the other accepts
  3. both get the trade window with the real tradable list
  4. both set an offer, both press OK, both confirm
  5. the gear and the Kafra really change hands in the accounts
  6. the gear that came in through a trade is bound for good
  7. an unbalanced trade is refused
  8. an account that is too young cannot trade
  9. an account that used up its five trades cannot trade

The fixtures are prepared straight in the QA database: a client may not
put a piece into its own inventory, so the pieces a trade needs cannot be
made through the API.

Usage:  python3 scripts/trade-e2e.py [base-url]
Default base-url: http://127.0.0.1:8799 (the QA stack, never production)
"""

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

# The guard runs before the modules it protects are imported: it has to
# refuse the production deployment before anything else can fail, because
# a missing module would otherwise hide the refusal behind an
# ImportError.
def _load_guard(suite_file):
    import importlib.util
    import os
    here=os.path.dirname(os.path.abspath(suite_file))
    for candidate in (here,os.path.dirname(here),os.path.dirname(os.path.dirname(here))):
        path=os.path.join(candidate,'qa-guard.py')
        if os.path.isfile(path):
            spec=importlib.util.spec_from_file_location('qa_guard',path)
            module=importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError(
        "qa-guard.py is not next to this suite.  A suite has to be run from "
        "the repository's scripts/ directory (or from a container that has "
        "it in scripts/), not copied somewhere else.")
_guard=_load_guard(__file__)

BASE = (sys.argv[1] if len(sys.argv) > 1
        else os.environ.get("COFFEE_UI_URL", "http://127.0.0.1:8799")).rstrip("/")
# The check is by port, so 'localhost:8787' is refused as well.
_guard.require_isolated_http(BASE)

import websocket
WS = BASE.replace("http://", "ws://").replace("https://", "wss://") + "/ws?l=1"
API = BASE + "/api/"
CONTAINER = os.environ.get("COFFEE_QA_DB", "coffee-survivors-qa-db-1")
PSQL = ["docker", "exec", "-i", CONTAINER, "psql", "-U", "coffee", "-d", "coffee",
        "-v", "ON_ERROR_STOP=1", "-q"]
GEAR = 2355          # a piece the engine knows and that is not starter gear
GEAR_VALUE = 68      # what the engine says it is worth in a trade


def http(action, body=None, token=None, method=None):
    """Same call shape as scripts/test-backend.py."""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["x-session"] = token
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(API + action, data=data, headers=headers,
                                 method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            payload = json.load(exc)
        except Exception:
            payload = {"raw": exc.read()[:200].decode("utf-8", "replace")}
        raise AssertionError("%s %s -> %s %s" % (method or "POST", action, exc.code, payload))


def sql_json(value):
    """A JSON value as a SQL string literal."""
    return "'" + json.dumps(value).replace("'", "''") + "'::jsonb"


def sql_doc_value(value):
    """A document value as a SQL string literal.

    The document the server keeps stores every value as a JSON *string*,
    the way the client does: the engine parses `doc['account.v1']` with
    JSON.parse, so it has to be a string and not an object.
    """
    return "'" + json.dumps(json.dumps(value)).replace("'", "''") + "'::jsonb"

def psql(sql):
    """Run SQL in the QA database."""
    result = subprocess.run(PSQL, input=sql, capture_output=True, text=True,
                            timeout=60)
    if result.returncode:
        raise AssertionError("psql failed: %s" % result.stderr.strip()[:400])


def make_account(tag, pieces=1, kafra=1000, days_old=10, trades_today=0, young=False):
    """Register an account and prepare it for trading.

    `pieces` is how many tradable pieces it gets, `kafra` how many Kafra
    points it holds, `trades_today` how many trades it already made and
    `young` whether its account is too new to trade at all.
    """
    now = int(time.time())
    name = ("tr" + tag + str(now % 1000000))[:16]
    status, acct = http("register", {"name": name, "password": "LocalQA123!", "doc": {}})
    assert status == 200, (status, acct)
    token = acct["token"]
    aid = acct["id"]

    status, saved = http("save", token=token)
    doc = dict(saved["doc"])
    chars = json.loads(doc.get("characters.v1", "[]"))
    cid = "trchar" + tag + str(now % 100000)
    chars.append({
        "id": cid, "slot": 0, "name": "TR" + tag.upper() + str(now % 10000),
        "job": "swordsman", "look": {"gender": "m", "hair": 1, "hairColor": 0, "cloth": 0},
        "createdAt": now * 1000,
        "record": {"bestTime": 0, "bestLevel": 1, "bestKills": 0, "totalKills": 0,
                   "runs": 0, "wins": 0, "totalTime": 0},
        "level": 1, "exp": 0, "jobLevel": 1, "jobExp": 0, "talents": {},
        "stats": {"str": 1, "agi": 1, "vit": 1, "int": 1, "dex": 1, "luk": 1},
        "equipped": {}, "starterGiven": True, "levelRules": 5,
    })
    doc["characters.v1"] = json.dumps(chars)
    status, _ = http("save", {"rev": saved["rev"], "doc": doc,
                              "wid": "tr-fixture-" + cid}, token, "PUT")
    assert status == 200, status

    # The pieces and the Kafra are written straight into the account: a
    # client may not put a piece into its own inventory, so the API can
    # never hand out something tradable.
    inventory = []
    for index in range(pieces):
        inventory.append({
            "uid": "trgear%s%d" % (tag, index), "itemId": GEAR, "cards": [],
            "quality": 1, "affixes": [], "tier": 1, "ilvl": 1, "refine": 0,
        })
    account = {
        "inventory": inventory, "cards": {"1": 4}, "kafra": kafra,
        "materials": {}, "dust": 0, "unlocks": [], "jewels": {},
    }
    psql("""
        UPDATE localro.accounts
           SET doc = jsonb_set(doc, ARRAY['account.v1'], %s::jsonb),
               created_at = now() - (%s || ' days')::interval
         WHERE id = %d;
    """ % (sql_doc_value(account), "0" if young else str(days_old), aid))

    ledger = {"kafra": kafra, "bound": [], "days": {}}
    if trades_today:
        ledger["days"] = {time.strftime("%Y-%m-%d", time.gmtime()): trades_today}
    psql("""
        INSERT INTO localro.services(account,key,value) VALUES(%d,'trade.v1',%s::jsonb)
        ON CONFLICT(account,key) DO UPDATE SET value=EXCLUDED.value;
    """ % (aid, sql_json(ledger)))
    return {"id": aid, "name": name, "token": token, "cid": cid,
            "char": "TR" + tag.upper() + str(now % 10000), "pieces": pieces}


def snapshot(token):
    status, value = http("save", token=token)
    assert status == 200, status
    doc = dict(value["doc"])
    account = json.loads(doc.get("account.v1", "{}"))
    return {"account": account, "trade": value.get("trade", {})}


class Client:
    """One plaza socket, with the frames it receives kept in a list."""

    def __init__(self, label, account):
        self.label = label
        self.account = account
        self.inbox = []
        self.lock = threading.Lock()
        self.ws = websocket.create_connection(WS, timeout=30)
        threading.Thread(target=self._reader, daemon=True).start()

    def _reader(self):
        while True:
            try:
                raw = self.ws.recv()
            except Exception:
                break
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            with self.lock:
                self.inbox.append(msg)

    def send(self, payload):
        self.ws.send(json.dumps(payload))

    def wait(self, kind, timeout=10, last=False):
        """Wait for a frame.

        `last` waits for the most recent one instead of the first: the
        trade state is sent again on every change, so the first one is
        the empty offer the window opens with.
        """
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                found = [msg for msg in self.inbox if msg.get("t") == kind]
                if found:
                    return found[-1] if last else found[0]
            time.sleep(0.05)
        return None

    def wait_state(self, timeout=10, want=None):
        """Wait for a trade state that carries the values of the offers.

        The window opens with an empty offer, so the first trade state
        the client sees says nothing; the one that matters is the last.
        """
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                states = [msg for msg in self.inbox if msg.get("t") == "tradeState"]
                if want is None and states:
                    return states[-1]
                for msg in states:
                    if msg.get("mv") == want[0] and msg.get("tv") == want[1]:
                        return msg
            time.sleep(0.05)
        return None

    def drain(self):
        with self.lock:
            out = list(self.inbox)
            self.inbox = []
        return out

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


def check(label, ok, detail=""):
    print("  [%s] %s%s" % ("PASS" if ok else "FAIL", label,
                           (" -- " + detail) if detail else ""), flush=True)
    return bool(ok)


def main():
    results = []

    print("=== 1. 建立測試帳號 ===", flush=True)
    a = make_account("a", pieces=1)
    b = make_account("b", pieces=1)
    print("  A:", a["id"], a["name"], "  B:", b["id"], b["name"], flush=True)

    print()
    print("=== 2. 兩個 client 進 lobby 1 ===", flush=True)
    ca = Client("A", a)
    ca.send({"t": "hello", "token": a["token"]})
    welcome_a = ca.wait("welcome", 10)
    cb = Client("B", b)
    cb.send({"t": "hello", "token": b["token"]})
    welcome_b = cb.wait("welcome", 10)
    results.append(check("兩邊都收到 welcome", bool(welcome_a and welcome_b)))

    print()
    print("=== 3. 交易視窗開啟，附真實可交易清單 ===", flush=True)
    ca.send({"t": "tradeReq", "id": b["id"]})
    ask = cb.wait("tradeAsk", 10)
    results.append(check("B 收到 tradeAsk", bool(ask)))
    if not ask:
        return finish(results)
    results.append(check("tradeAsk 帶對方的 id", ask.get("id") == a["id"],
                          "id=%s" % ask.get("id")))

    cb.send({"t": "tradeReply", "id": a["id"], "ok": True})
    open_a = ca.wait("tradeOpen", 10)
    open_b = cb.wait("tradeOpen", 10)
    results.append(check("兩邊都收到 tradeOpen", bool(open_a and open_b)))
    if not open_a or not open_b:
        return finish(results)
    allow_a = open_a.get("allow") or {}
    allow_b = open_b.get("allow") or {}
    results.append(check("allow 帶真實可交易 uid", len(allow_a.get("uids") or []) == 1,
                          "uids=%s" % allow_a.get("uids")))
    results.append(check("allow 的 cards 是陣列",
                          isinstance(allow_a.get("cards"), list),
                          "cards=%s" % allow_a.get("cards")))
    results.append(check("allow 帶可交易 Kafra", allow_a.get("kafra") == 1000,
                          "kafra=%s" % allow_a.get("kafra")))

    print()
    print("=== 4. 雙方設定 offer 與 OK ===", flush=True)
    # The fixture names its pieces after the account tag, so read them back
    # from the account instead of guessing.
    before_a = snapshot(a["token"])
    before_b = snapshot(b["token"])
    uid_a = before_a["account"]["inventory"][0]["uid"]
    uid_b = before_b["account"]["inventory"][0]["uid"]

    ca.send({"t": "tradeOffer", "o": {"gear": [{"uid": uid_a}], "cards": [],
                                      "ores": [], "kafra": 0}})
    offer_to_b = cb.wait("tradeOffer", 10)
    results.append(check("B 收到 A 的 offer", bool(offer_to_b)))
    if offer_to_b:
        got = offer_to_b.get("o") or {}
        results.append(check("offer 帶回真正的裝備",
                              bool(got.get("gear")) and got["gear"][0].get("uid") == uid_a,
                              "gear=%s" % got.get("gear")))

    # B gives a piece of the same value, so the two sides are worth the
    # same and the trade goes through.
    cb.send({"t": "tradeOffer", "o": {"gear": [{"uid": uid_b}], "cards": [],
                                      "ores": [], "kafra": 0}})
    offer_to_a = ca.wait("tradeOffer", 10)
    results.append(check("A 收到 B 的 offer", bool(offer_to_a)))

    state_a = ca.wait_state(10, want=(GEAR_VALUE, GEAR_VALUE))
    state_b = cb.wait_state(10, want=(GEAR_VALUE, GEAR_VALUE))
    results.append(check("兩邊都收到帶價值的 tradeState", bool(state_a and state_b)))
    if state_a:
        results.append(check("tradeState 帶雙方價值",
                              state_a.get("mv") == GEAR_VALUE and state_a.get("tv") == GEAR_VALUE,
                              "mv=%s tv=%s" % (state_a.get("mv"), state_a.get("tv"))))

    ca.send({"t": "tradeLock"})
    cb.send({"t": "tradeLock"})
    time.sleep(0.5)

    print()
    print("=== 5. 雙方確認，物品真的換手 ===", flush=True)
    ca.send({"t": "tradeConfirm"})
    cb.send({"t": "tradeConfirm"})
    done_a = ca.wait("tradeDone", 15)
    done_b = cb.wait("tradeDone", 15)
    results.append(check("兩邊都收到 tradeDone", bool(done_a and done_b)))
    if not done_a or not done_b:
        return finish(results)

    after_a = snapshot(a["token"])
    after_b = snapshot(b["token"])
    uids_a = [item["uid"] for item in after_a["account"]["inventory"]]
    uids_b = [item["uid"] for item in after_b["account"]["inventory"]]
    results.append(check("A 收到 B 的裝備", uid_b in uids_a,
                          "A inventory=%s" % uids_a))
    results.append(check("B 收到 A 的裝備", uid_a in uids_b,
                          "B inventory=%s" % uids_b))
    results.append(check("A 的 Kafra 沒有變動", after_a["account"]["kafra"] == 1000,
                          "kafra=%s" % after_a["account"]["kafra"]))
    results.append(check("B 的 Kafra 沒有變動", after_b["account"]["kafra"] == 1000,
                          "kafra=%s" % after_b["account"]["kafra"]))
    results.append(check("A 的卡片沒有變動", after_a["account"]["cards"] == before_a["account"]["cards"]))

    print()
    print("=== 6. 交易取得的裝備永久綁定 ===", flush=True)
    bound_a = after_a["trade"].get("bound") or []
    results.append(check("新取得的裝備在 bound 清單裡",
                          uid_b in bound_a, "bound=%s" % bound_a))
    results.append(check("不能再給出去", uid_b not in (after_a["trade"].get("uids") or []),
                          "uids=%s" % after_a["trade"].get("uids")))

    print()
    print("=== 7. 值差超過 10% 的交易被拒 ===", flush=True)
    c = make_account("c", pieces=1)
    d = make_account("d", pieces=1)
    cc = Client("C", c)
    cc.send({"t": "hello", "token": c["token"]})
    cc.wait("welcome", 10)
    cd = Client("D", d)
    cd.send({"t": "hello", "token": d["token"]})
    cd.wait("welcome", 10)
    cc.send({"t": "tradeReq", "id": d["id"]})
    results.append(check("D 收到 tradeAsk", bool(cd.wait("tradeAsk", 10))))
    cd.send({"t": "tradeReply", "id": c["id"], "ok": True})
    results.append(check("兩邊都收到 tradeOpen",
                          bool(cc.wait("tradeOpen", 10)) and bool(cd.wait("tradeOpen", 10))))
    before_c = snapshot(c["token"])
    uid_c = before_c["account"]["inventory"][0]["uid"]
    cc.send({"t": "tradeOffer", "o": {"gear": [{"uid": uid_c}], "cards": [],
                                      "ores": [], "kafra": 0}})
    cd.send({"t": "tradeOffer", "o": {"gear": [], "cards": [],
                                      "ores": [], "kafra": 5}})
    time.sleep(0.5)
    cc.send({"t": "tradeLock"})
    cd.send({"t": "tradeLock"})
    time.sleep(0.5)
    cc.send({"t": "tradeConfirm"})
    cd.send({"t": "tradeConfirm"})
    end_c = cc.wait("tradeEnd", 15)
    end_d = cd.wait("tradeEnd", 15)
    results.append(check("不平衡的交易被拒", bool(end_c) and bool(end_d)))
    if end_c:
        results.append(check("拒絕原因是 balance", end_c.get("why") == "balance",
                              "why=%s" % end_c.get("why")))
    after_c = snapshot(c["token"])
    results.append(check("被拒的交易沒有動到帳戶",
                          after_c["account"]["inventory"] == before_c["account"]["inventory"]
                          and after_c["account"]["kafra"] == before_c["account"]["kafra"]))
    cc.close()
    cd.close()

    print()
    print("=== 8. 帳齡不足不能交易 ===", flush=True)
    young = make_account("y", pieces=1, young=True)
    other = make_account("o", pieces=1)
    cy = Client("Y", young)
    cy.send({"t": "hello", "token": young["token"]})
    cy.wait("welcome", 10)
    co = Client("O", other)
    co.send({"t": "hello", "token": other["token"]})
    co.wait("welcome", 10)
    cy.send({"t": "tradeReq", "id": other["id"]})
    end_y = cy.wait("tradeEnd", 10)
    results.append(check("帳齡不足被拒", bool(end_y)))
    if end_y:
        results.append(check("拒絕原因是 young", end_y.get("why") == "young",
                              "why=%s" % end_y.get("why")))
    results.append(check("對方沒有收到 tradeAsk", not co.wait("tradeAsk", 2)))
    cy.close()
    co.close()

    print()
    print("=== 9. 每日交易次數用完不能交易 ===", flush=True)
    busy = make_account("x", pieces=1, trades_today=5)
    peer = make_account("p", pieces=1)
    cbz = Client("X", busy)
    cbz.send({"t": "hello", "token": busy["token"]})
    cbz.wait("welcome", 10)
    cp = Client("P", peer)
    cp.send({"t": "hello", "token": peer["token"]})
    cp.wait("welcome", 10)
    cbz.send({"t": "tradeReq", "id": peer["id"]})
    end_x = cbz.wait("tradeEnd", 10)
    results.append(check("次數用完被拒", bool(end_x)))
    if end_x:
        results.append(check("拒絕原因是 limit", end_x.get("why") == "limit",
                              "why=%s" % end_x.get("why")))
    cbz.close()
    cp.close()

    ca.close()
    cb.close()
    return finish(results)


def finish(results):
    passed = sum(1 for item in results if item)
    print()
    print("=== %d/%d passed ===" % (passed, len(results)), flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
