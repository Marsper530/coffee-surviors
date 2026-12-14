# 咖啡 RO 本機版 — 工程知識庫（萃取版）

**這份文件是什麼：** 從 128 天、11,875 回合的開發對話中萃取出「會被摘要磨掉、但下次一定還會用到」的知識。
`DEVELOPMENT.md` 記的是**修改紀錄**（做過什麼、驗了什麼）；這份記的是**不重做就會再犯的坑**與**必須維持的形狀**。

**怎麼用：** 新 session 開始前讀這份 + `DEVELOPMENT.md` 的修改紀錄。改完東西把新事實補回對應段落，不要只在修改紀錄裡寫「改了什麼」——那裡沒有上下文就沒有意義。

**萃取原則：** 只寫「驗過的當下事實」，不寫推測。帶日期與 commit 的敘述若已過時，本文件會標明需重新確認。

---

## 1. 環境與部署

### 1.1 Port 與 compose project

| 用途 | 對外 port | compose project | 啟動指令 |
|---|---|---|---|
| 正式 | `127.0.0.1:8787` → 8786 | `coffee-survivors`（預設） | `docker compose up -d` |
| 一般 QA（一次性） | `127.0.0.1:8799` / `8800` → 8786 | `coffee-survivors-qa` | `docker compose -p coffee-survivors-qa -f compose.qa.yaml up -d` |
| Arena QA（一次性） | `127.0.0.1:8797` → 8786 | `coffee-arena-qa` | `docker compose -p coffee-arena-qa -f compose.arena-qa.yaml up -d` |
| Arena QA DB | `127.0.0.1:15433` → 5432 | 同上 | 同上 |
| Pets QA | — | `coffee-pets-qa` | `compose.pets-qa.yaml` |

- **正式 port 是 8787；QA 是 8799/8800；container 內部一律 8786。** 這三個數字在腳本、compose、文件裡反覆出現，改任何一個都要全庫搜。
- 正式 stack 只綁 loopback，同機瀏覽器可玩，其他機器連不到（走 Tailscale Serve 是另一件事）。
- **一次性 QA stack 測完必須 `down -v`**，volume 一起清掉；重建 image 會清 `/app/var`，裡面的 `var/*.mjs`、`var/*.json` 是 fixture，要重新 `docker cp` 進去。

### 1.2 正式資料庫

- PostgreSQL `18.7 (Debian 18.7-1.pgdg13+5)`。
- 正式庫 **唯讀**。任何會寫入的測試只能在一次性隔離 volume 上跑。
- 已知筆數基準（2026-12-07 驗證）：`235|913|177|2037`（accounts / names / runs / writes 順序）。**正式庫不得建立測試帳號**。
- `compose.yaml` 的 `coffee-data` 是資料庫權威來源，**不得刪除此 volume**；既有 `var/pg` 保留。

---

## 2. 產生鏈與產生物

```
reference/official-2026.12.01/  (官方 build 9742f92f6 的已保存瀏覽器程式與資產)
        │
        ├─ scripts/prepare-client.py ──► client/build/main-B5fPZH1M.js
        │                              └─► native-engine.mjs
        │                              └─► scripts/native-api.js  (後端原生規則橋接)
        └─ scripts/mirror-official.py ──► client/assets/ + assets-lock
```

- **不得只修改產生物。** 改了 `prepare-client.py` 或 `native-engine.mjs` 要重新產生並 rebuild。
- `client/build/main-B5fPZH1M.js` 目前 1,812,154 bytes；`reference/official-2026.12.01/build/main-B5fPZH1M.js` 是 1,806,935 bytes。**兩者不是同一份** —— client 端多了 `prepare-client.py` 的本機 patch：`Zc()` 的 host 白名單從原版的 `c_.includes(...)` 改成先檢查 `["127.0.0.1","localhost","[::1]","100.122.233.2","chenmac-mini.tail600973.ts.net"]`。第一個差異在 byte 50073。
  → **比對客戶端行為時以 reference（未 patch）為準**；要看本機部署的實際行為才看 client。
- `standalone.py`、`arena.py`、`coop.py`、`trade.py`、`pets.py` 與 native engine 是 `COPY` 進 image 的，**不是 volume** → 改完必須 rebuild 並重啟 web。
- `compose.yaml` 用 `./client:/app/client:ro` bind mount；部署重建時要確認 host bundle 與 container 內一致。
- `client/rules.json` 是 repository 的根目錄標記 —— QA suite 用它判斷「自己在不在 repository 裡」。

---

## 3. 客戶端 bundle 的定位方式

### 3.1 用「搜尋樣式」定位，不要用行號／位移

bundle 是 minified 的單行檔，行號無意義，位移也會隨每次 rebuild 漂移。**用搜尋樣式**：

```bash
python3 - <<'EOF'
import re
s=open('client/build/main-B5fPZH1M.js',encoding='utf-8',errors='replace').read()
for kw in ['class GG{','class qM{','abandon(){','k==="bye"','function DC(','function yB(']:
    print(kw, s.find(kw))
EOF
```

### 3.2 已知的關鍵元件

| 元件 | 搜尋樣式 | 角色 |
|---|---|---|
| `GG` | `class GG{` | run 連線封裝。`onmessage` 分派 `runWelcome`/`runJoin`/`runLeave`/`runHost`/`run`/`chat`/`chatErr`。`send()` 送 `{t:"run",d:e}`；`close()` 送 code 1000 |
| 協作層 | `hostGone` / `leaderLeft` / `abandon(){` | 隊伍狀態機。`abandon()` 只在 `isHost` 時送 `{k:"bye"}` |
| `qM` | `class qM{` | 結算 UI。`begin()`→`apply()`→`render()`→`claim()`；`render()` 在 `!e.ready` 時顯示「等待其他成員」 |
| 結算提交 | `function DC(` | 結算畫面。`DC(r,a,s,l,cb, n?.gk?"group":"wait")` —— `gk` 決定走 group 結算 |
| 掉落請求 | `function yB(` | 組出 `{key,stage,kills,secs,disc,dr?,gk?,mh?,sk?}` |
| 客戶端常數 | `PV=12e4`, `u0=3e3`, `LU=3`, `S$=10`, `jU=1.5` | `PV`=12萬：group 結算等待上限；`u0`=3秒：輪詢間隔；`LU`=3：`bye` 後的 hostGone 秒數；`S$`=10：host 失聯倒數；`jU`=1.5：倒數警告提前量 |

### 3.3 原版 loot 協議的形狀（容易被參考 repo 帶偏）

- `dr` 來自 `W.dropsOut()`：**每隻怪最多兩個值**（裝備數、卡片數）。
- `disc` 是**獨立的 discovery 統計欄位**，不是 `dr[2]`。
- 原版送出的請求形狀：`{op:"loot", key, kills, secs, disc, dr, sk}`。
- Server 只讀 `kills` 與 `dr`、忽略 `disc` —— 這是安全的，`disc` 不是掉落授權。
- **拒絕 `values.length!==2` 符合原版行為**，不要因為參考 repo 允許 length-3 就放寬。
- **2026-12-09 起 server 自己算 discovery**：仍**不讀** client 送的 `disc`，改由 server 持有的角色存檔算出（見 §3.4）。`disc` 依然被忽略。

### 3.4 掉落品質機率（實測，2026-12-09）

權重來自 `client/rules.json` 的 `qualities`，引擎端是 `soul_linker` 的 `cm` 陣列：`[55, 25, 13, 6.6, 1.5, 0]`，總權重 101.1。下表是把抽樣器原樣抽出跑 30 萬次蒙地卡洛的結果。

**基礎（tier 1/2 一般怪）**：普通 54.36% / 優良 24.84% / 稀有 12.85% / 史詩 6.47% / 傳說 1.49% / 聖物 0%。

**四個會改變比率的條件**：

| 條件 | 效果 |
|---|---|
| `easy` | 史詩／傳說被壓縮：普通 56.16% / 優良 25.46% / 稀有 13.27% / 史詩 4.60% / 傳說 0.51% |
| boss 品質下限 | mini boss 下限=優良、mvp boss 下限=稀有；一般 boss（`boss` 但非 mvp/mini）**沒有下限** |
| discovery | 權重乘 `(1+d)^品級序位`，稀有以上越吃紅利（見下表） |
| tier 3 | **不是保底聖物**，見下 |

**tier 3 裝備 100% 聖物是錯的**（2026-12-09 更正）。`Jb()` 裡的 `if(t3Loot) return cm.length-1` 只在第四參數 `t3Loot=true` 時走；正式 server 的呼叫是

```js
quality = BE(boss==='mvp' ? Fr : boss==='mini' ? iy : 0, !!run.request.easy, run.request.t3 ?? 0, false)
```

第四參數固定 `false`，那條分支正式 server 走不到。**聖物是四項難度檢查全開後額外 ~1% 的機率**（官方 changelog：with all four checks on, 1% of tier 3 gear drops as Relic），一般怪 1% / mini boss 2% / mvp boss 3%。

| 情境（tier 3，四項全開） | 普通 | 稀有 | 史詩 | 傳說 | 聖物 |
|---|---|---|---|---|---|
| 一般怪 | 48.04% | 12.80% | 6.47% | 7.06% | 1.01% |
| mini boss | — | 28.35% | 14.30% | 15.38% | 2.03% |
| mvp boss | — | 32.04% | 31.21% | 33.70% | 3.05% |

**為什麼整局常常看不到聖物**：`client/rules.json` 的 `gearCap: 4`，一局約 4 件裝備 → 1% × 4 ≈ **4% 機率看到一件聖物**（期望約 25 局）。

**t3 bitmask 落差（刻意保留）**：client 送 `kN(difficulty)` bitmask（`bossUp=1`、`revenge=2`、`totem=4`、`caster=8`），server 直接把 `run.request.t3` 當成「開了幾項」餵進抽樣器第三參數。因此只開 Totem（`4`）或 Caster（`8`）就足以通過 `AU=4` 門檻，四項全開的 `15` 會把傳說倍率放大成 ×4.75（官方規格是 ×2.0）。Reference 官方 bundle 與 deployed client 的 `kN` 定義相同 —— **這是官方 bundle 自身的不一致，本專案刻意不修**，避免蓋掉 client bundle 的本機 patch 且與官方分歧更大。

**Discovery 的套用（2026-12-09 修正）**：server 原本**完全沒有**設定 discovery store，全檔 0 處賦值 → 正式 server 的聖物機率是固定的 1%/2%/3%，發掘率不生效。修正後 server 用 server-owned 的角色存檔算 discovery（`F5(character).discovery` → 12-01 別名 `K5`），在 `case 'loot'` 與 `case 'groupLoot'` 抽品質前寫入品質 store（`kj` → 12-01 別名 `Mj`，即 `soul_linker` 的 `eU`/`LJ`）。**不讀 client 上報的 `disc`**；不套用 300% 上限（那是 seeded jewel roll 的夾制，不是品質抽樣的）；每次結算都重設，避免前一角色／前一請求殘留。

---

## 4. 團隊協作（coop）協議與狀態機

### 4.1 常數

| 名稱 | 值 | 位置 |
|---|---|---|
| `PARTY_MAX` | 4 | `lobby.py:84` |
| `MAX_ROOM_MEMBERS` | 4 | `coop.py:74` |
| `MAX_NEEDS` | 2 | `coop.py:75` |
| `GROUP_REPORT_SECONDS` | 90 | `coop.py:76` |
| `GROUP_PICK_SECONDS` | 30 | `coop.py:77` |
| `GROUP_HARD_TIMEOUT` | 600 | `coop.py:78` |
| `GROUP_DROP_LIMIT` | 200 | `coop.py:79` |
| `PARTY_OFFLINE_GRACE` | 30.0 | `lobby.py:92` |

### 4.2 兩條 WebSocket，兩套角色

- `/ws` —— 廣場。`{t:"hello", v, cn, chl, lang, key, token?}` 等。`broadcast_party()` **只送給仍有廣場連線的成員** → run 中的成員收不到 party 狀態更新。
- `/ws-run` —— 協作 run。`{t:"hello", v, name, look, x, y, f, key, run:true, hm:true, token?}`。room 身分是 **party** 不是 group key；group key (`gk`) 是每次 trip 鑄造的，用來索引結算。
- 客戶端**會在開 run 前先關掉廣場 socket**。所以 party 必須靠「任一連線還活著」維持成員存在 —— `party.in_run` 就是這個用途。`drop_member_if_gone()` 給 30 秒 grace。

### 4.3 結算狀態機（`GroupLoot`）

兩個階段：

1. **回報階段** —— 每個成員交出自己的掉落（`contribute()`）。pool 只有在大家都回報後才完整。
2. **挑選階段** —— `pick_deadline` 開啟後，每人對每個 drop 選 need/greed/pass。`MAX_NEEDS=2`（need 上限，超出的自動降為 greed）。時間到或全選完就仲裁。

- `need` 有優先權：先在 need 池裡比骰，need 池為空才用 greed 池。
- `resolve()` 一定在 `finalized` 前呼叫 `expire_stragglers()`。
- `reopen()`：晚到的回報若在有人 claim 之前，可以重開仲裁。**一旦有人 claim，獎勵就凍結**。
- `view()` 的 `result` 若是空 dict，在 JavaScript 是 falsy → 客戶端不會 claim。用哨兵鍵 `'-1'` 讓它變成 truthy。

### 4.4 ✅ 已修：組隊中斷後非隊長卡死（2026-12-09）

**狀態：已修並驗證。** 修補前 HEAD `c5e32fe`。

玩家回報：「組隊如果直接中斷遊戲，除了隊長以外的玩家都會無法正常中斷」。

**根因鏈（以 12-01 正式 bundle 實測確認）：**

1. 客戶端按「中斷」→ `Pc(false, true)` → `Ot.abandon()`。
2. `abandon()` 只在 `isHost` 時送 `{k:"bye"}`；**非隊長不送任何明確訊號**，只關 run WebSocket。
3. Server 在 WebSocket 關閉後呼叫 `session.abandon(account)`，但它只把成員標成 `gone`。
4. `report_deadline` **只有在有人呼叫 `contribute()` 時才建立**。
5. `all_done()` 卻要求 gone 成員的 `report_deadline` 已到期。
6. → 若沒有人回報掉落，狀態永久停在 `ready=False` / `result=None` / `report_deadline=None`，客戶端結算畫面永遠只顯示「等待其他成員」。

**第二個競態（隊長專屬，已實測證實）：** Server 收到 `bye` 後仍在 `leave()` 裡立即交接 host 並送 `runHost`；客戶端 `hostChanged()` 收到 `runHost` 會**清除 `hostGone`**，抵銷掉 `bye` 啟動的 3 秒結束流程（`LU=3`）。

**修法（三個 commit）：**

- `a34beb7` —— `/ws-run` 明確攔截 `{k:"bye"}` → `quit_run()`：**不交接 host、不送 `runHost`**，並把 `bye` 轉發給其他成員。`leave(room, member, quit=True)`：中斷者離開時不交接 host。`GroupLoot.quit(account)`：中斷者**立即**算離開。`room.quit` 在 `join()` 時清除。
- `a63168d` —— `CoopRegistry.sweep()` **原本定義了但沒有任何地方呼叫**；接到背景 task（與 `trade_sweeper` 同一模式）。逾時的 group session 本來永遠不會被回收。
- `060b5ca` —— **回報期限改成每個成員各自計算**（見下）。

**順手修掉的三個既有缺陷：**

1. `GROUP_HARD_TIMEOUT` 原本是 600 秒（10 分鐘），但**最長的關卡是 17 分鐘**（payon／payon_cave／louyang，`runLength=1020`）→ 一局還在跑，group session 就被回收，該局的結算永遠完不成。已改為 2400 秒。
2. **回報期限原本是全域的** —— 第一個回報的人開了 90 秒視窗，視窗一過就把**還在打關卡的人**（最長 17 分鐘）標成 gone；他的掉落在他回報時已經被仲裁／領取 → **掉落永久遺失**。現在改成**每個成員各自的寬限期**：離開者 90 秒（回報是純 HTTP 呼叫，連線小斷還能補報）；仍在連線者給 `GROUP_RUN_SECONDS=1200`（最長關卡 + ready 檢查）；明確說 goodbye 者不等（它不會回報）。
3. **舊 socket 關閉會誤標 gone** —— 官方 client 會用新連線取代舊連線；舊 socket 事後關閉時原本無條件 `abandon()`，把**還在打的人**標成離開。`leave()` 現在回報是否真的把人踢掉，只有真的離開才通知結算。

另外：不在 roster 裡的成員（動態加入）的記錄原本**漏了 `quit` 欄位**，`all_done()` 讀 `m['quit']` 會 KeyError → 整個結算 500。現在每個成員記錄的欄位一致。

**驗收（已執行）：**

- `scripts/coop-abandon-e2e.py` **31/31 通過**，涵蓋兩種情境：
  - **隊長中斷**：隊友收到 `bye`、**沒有**收到 `runHost`、收到 `runLeave`、結算不卡死、回報後能走完。
  - **非隊長中斷**（玩家回報的原始症狀）：client 只關 socket 不送 bye → 隊長收到 `runLeave`、**host 角色不動**、離開者仍可補報且**掉落沒有遺失**、兩人都挑選後能仲裁、`gclaim` 成功。
- **關鍵驗證**：把 `a34beb7` 的修補 stash 掉重跑，測試在「隊長離開後仍沒有 runHost」一項失敗，收到 `{"t":"runHost","mid":3}` —— 正是取消倒數那一幀。
- `scripts/coop-loot-edge.py` 從 28 檢查長到 **52 檢查**（新增：欄位一致、還在打的成員、明確中斷、舊連線不踢新連線）。
- 既有 `coop-e2e.py`（59 PASS）與 `coop-loot-e2e.py`（51 PASS）全過，無迴歸。

**正式部署（2026-12-09）：** 三個 commit 都已 rebuild 正式 image 並上線，`coop.py` / `standalone.py` 的 SHA-256 與 host 相符，web 正常，正式庫唯讀核對無異常。

### 4.5 ✅ 已修：四人滿房時重連被拒（2026-12-12）

**狀態：已修並驗證。**

玩家回報：「四人組隊有玩家中斷後發生連線異常」。

**正式資料的佐證**（唯讀查詢，未修改任何正式資料）：

| trip (gk) | 時間 (UTC) | 人數 | 有 `result` 的成員 |
|---|---|---|---|
| `bUvZsqeAnVwN3FiikdYzy_Pz` | 08:18:12 | 4 | **2 / 4**（`EasonRO`、`LuLuCat`） |
| `gUVBb_CFLyIUlLO9ZniJ6U7T` | 08:39:19 | 4 | 4 / 4 |

第一場 4 人中只有 2 人結算，第二場 4 人全結算 —— 同一組人、同一關卡，唯一的差別是第一場有人中斷。

**真正的根因：** `coop.py` 的 run 房間容量檢查發生在 `join()` **之前**，而且沒有排除「自己重連」：

```python
room = registry.room_for_party(party)
if len(room.members) >= MAX_ROOM_MEMBERS:   # = 4
    await ws.close(code=1000); break
```

一個成員重連時，它**自己的舊連線**還在 `room.members` 裡（要等 server 才收割），所以被算成第 5 個成員。第四個成員一進房，房間就滿了 → **從此每個成員的每次重連都被拒**。

拒絕用的是 close code **1000**（正常關閉），而官方 client 對它不认识的 close code 會走 `retry` → 玩家看到「Se ha perdido la conexión con el grupo. Reconectando…」，然後永遠接不回來；其餘三人則繼續打一局那個人已經不在的 run。

**為什麼只有四人隊會踩到：** 三人以下時房間不會滿，同樣的重連可以成功。所以這個 bug 只在滿房時出現。

**修正：** 容量檢查排除該成員自己的 slot（房間是「每成員一條連線」，重連會在 `join()` 裡取代舊連線）。

**驗收（隔離 QA，`coffee-survivors-qa`）：**

- 新增 `scripts/coop-full-room-e2e.py`（7 檢查）：修正前 **6/7**，關鍵項「滿房時重連仍然被接受」FAIL；修正後 **7/7**。
- 既有 `coop-abandon-e2e.py` **31/31**、`coop-loot-e2e.py` **51/51**、`coop-loot-edge.py` **52/52**、`coop-e2e.py` 0 FAIL、`multiplayer-e2e.py` **23/23**，無迴歸。

### 4.6 ✅ 已修：結算中重啟 web → 四人局卡死在「Repartiendo el botín」（2026-12-12）

**狀態：已修、隔離 QA 驗證通過、已部署正式。** commit `53fac6b`。

**症狀：** 四人隊 `sunken`（party key `Ob4Navu0wQ6p7xsp0HLZbc_v`，成員 Moxper／EasonRO／LuLuCat／gerald）在結算階段卡住，遊戲畫面停在「Repartiendo el botín」。

**根因：** group loot session **只存在 `CoopRegistry.groups` 的記憶體裡**。正式 web 在 `2026-12-12 09:29:18 UTC` 重建時，恰好在四人隊的結算進行中 → 重啟清掉了尚未進入 `gclaim` 的 session → 客戶端永遠等不到 `result`。

兩個容易誤判的點：

1. `localro.runs.result = {"settled": true}` **不代表 group loot 已發放**。`settled` 是一般 run 的結算標記；正式 group loot 必須另外經過 `gclaim`。本次事故中 `localro.writes` 查不到任何含 `granted` 的四人局紀錄 → 確定未發獎。
2. **部署閘門只等 `localro.runs.result IS NULL` 是不夠的**：run 的 `result` 在結算**之前**就寫了，所以「沒有 in-flight run」不代表「沒有未完成的結算」。這正是本次事故能發生的原因。

**修法（三層）：**

1. **持久化**（`standalone-schema.sql` / `coop.py` / `standalone.py`）
   - 新表 `localro.group_sessions(gk, state jsonb, settling boolean)` —— 整個 session 的可序列化狀態。
   - 新表 `localro.group_grants(gk, account, receipt jsonb, pending, served)` —— 每個成員已領到的收據。
   - `GroupLoot.to_state()` / `from_state()` 負責序列化／還原。
   - `group_store()` 在**每一步**（gloot／gview／gpick／gclaim）寫入；啟動時 `group_restore_all()` 把未完成的結算放回記憶體（log 會印 `group_sessions restored=N`）。
   - 效能：`group_store()` 比對狀態是否真的變了才寫 —— 客戶端每 3 秒輪詢 `gview`，不能每次都打 DB。

2. **冪等 claim**
   - 舊行為：重複 `gclaim` 回 `409`。新行為：回 `200` + 儲存的 receipt + `again: true`，**不重複發獎**。
   - 理由：第一次 claim 的回應可能遺失（process 重啟、連線斷掉），玩家必須還是看得到自己的戰利品。

3. **pending 補送**
   - 仲裁完成後 `GROUP_CLAIM_GRACE`（預設 180 秒；QA 用 `COFFEE_GROUP_CLAIM_GRACE` 縮短）內沒來領的成員，由伺服器發放並標記 `pending`。
   - 客戶端在下次 `GET /api/save` 的 `pending` 清單裡看到它（bundle 的 `g4()` 顯示「Esta partida no se pudo cobrar al terminar. Ya está en tu cuenta:」）。
   - `pending` **只通知一次**（`served` 欄位）。

4. **部署閘門**（`scripts/deploy-web-when-idle.sh`）
   - 現在同時等「沒有 in-flight run」**和**「沒有未完成的結算」。
   - 同時補上 `docker compose build web` —— 原本只有 `up -d web`，會把**舊 image** 重新套到新容器上（本次部署就踩到：容器 hash 還是舊的 `affa6937c2c8`）。

**驗收（隔離 QA，`coffee-survivors-qa`，測完已 `down -v`）：**

- 新增 `scripts/coop-restart-recovery-e2e.py`（**39/39 通過**）：結算中途重啟 web → 池子／仲裁結果／名單都還在 → 照樣能領 → 重複領不重複入帳 → 再重啟一次冪等性仍成立 → 沒來領的成員由伺服器補送且 `pending` 帶著那份 loot。
- 既有 `coop-loot-e2e.py` **54/54**、`coop-loot-edge.py` **52/52**、`coop-e2e.py` **61/61**、`coop-full-room-e2e.py` **7/7**，無迴歸。
- 既有測試裡「重複 gclaim 被拒絕（409）」的斷言**已改為新的冪等語意**（`coop-loot-e2e.py`、`coop-e2e.py`）。

**正式部署驗證：**

- 容器 hash 與本地一致：`coop.py 8b0b7797c85d7127…`、`standalone.py e105f496d0b77cb7…`。
- `GET /api/health` → `{"ok": true, "build": "9742f92f6", "localVersion": "second-jobs-1", "database": "PostgreSQL", "version": "18.7 (Debian 18.7-1.pgdg13+5)"}`。
- 正式庫已建立 `group_sessions` 與 `group_grants` 兩張表。

---

## 5. QA 測試基礎設施

### 5.1 隔離守衛 `scripts/qa-guard.py` —— 位置規則是硬要求

守衛的**「載入」與「呼叫」都必須排在所有第三方／專案 import 之前**，而且 **base URL 必須在呼叫前就已算好**。否則缺模組的 `ModuleNotFoundError`／`NameError`／`KeyError` 會把「這是正式部署」的拒絕訊息完全蓋掉。

```python
# 唯一正確的順序
from pathlib import Path          # Path 也要在 guard 之前
ROOT = Path(__file__).resolve().parents[1]
BASE = ...                       # 先算好 base URL
guard = load_guard(__file__)     # 1. 載入
guard.require_isolated_http(BASE)  # 2. 呼叫
import websocket                 # 3. 才 import 第三方
from standalone import connect   # 4. 才 import 專案模組
```

**踩過的坑（每個都真的發生過）：**

- `websocket` 缺失 → `ModuleNotFoundError` 蓋掉拒絕（6 個 UI suite 全中）。
- `standalone.py` 模組層級 `os.environ['DATABASE_URL']` → `KeyError` 蓋掉拒絕。`from standalone import connect` 會在 import 階段就爆。
- `Path` 在 guard 之後 import → `NameError` 蓋掉拒絕（4 個檔案）。
- `RULES = json.loads(...)` 排在 guard 之前 → 規則檔讀不到就先炸。
- **PEP 562 的 `__getattr__` 只管屬性存取，不管函式內的全域名稱查找** → `test-second-jobs.py` 用 module-level `__getattr__` 提供 `Jsonb`/`connect`，函式內 `Jsonb(...)` 仍 `NameError`。改成**局部 helper**（`_jsonb()`、`_server()`）。
- `unittest.main()` 會把多餘的 positional 參數當成「要跑的測試名」 → 給錯參數變成「跑一個不存在的測試」，症狀是「錯誤數比測試數還多」（`Ran 4 tests, FAILED (errors=6)`）。守衛必須**拒絕 suite 不接受的參數**，且拒絕要發生在 `unittest.main()` 之前（模組層級，不是 `setUpClass` 裡）。
- 守衛的**載入位置**用 repository 標記（`client/rules.json`）判斷，而不是數檔案層級 —— 否則複製到 `/tmp` 的 suite 會報一個無意義的路徑。

守衛提供：`require_isolated_http(base)`、`require_isolated_ui(urls)`、`require_isolated_env()`（要 `COFFEE_ISOLATED_TEST`）、`require_isolated_compose()`（`COMPOSE_PROJECT_NAME` 必須存在且不是 `coffee-survivors`）、`load_guard()`、`find_root()`、`base_url()`。

### 5.2 註冊速率限制 —— `scripts/qa_register.py`

**Server 端限制：同一來源每 60 秒內最多 24 次 register + login（滑動視窗）。** 這是刻意的產品行為，不是缺陷 —— 測試要活著接受它。

視窗是**滑動**的，所以「等固定 60 秒」不夠：上一個 suite 的最後一次呼叫是在它發生後 60 秒才離開視窗。

**釋放速率：視窗每 2.5 秒放掉 1 個名額**（`WINDOW/LIMIT`）。

| 常數 | 值 | 意義 |
|---|---|---|
| `LIMIT` | 24 | 視窗內允許的呼叫數 |
| `WINDOW` | 60 | 視窗長度（秒） |
| `SLEEP` | 15 | 每次重試等多久 → 約放掉 6 個名額 |
| `ATTEMPTS` | 8 | 最多重試幾次 → 總共 105 秒等待 → 約放掉 42 個名額 |
| `PER_WAIT` | 6 | 一次等待放掉的數量（推導值） |
| `MAX_WAIT` | 600 | **目前沒有任何地方使用它**（`grep` 確認） |

`qa_register.register(call, body)` / `qa_register.login(call, body)` 會在 429 時自動等待重試；預算耗盡會拋 `RateLimited`，訊息明說「這是 server 自己的限制，不是產品缺陷」。

`qa_register.plan(calls)` 回傳「這個 suite 需要等多久」，目前只有 `test-pets.py` 與 `test-starter-entry.py` 呼叫它。

**⚠️ 已知預算不足：** `test-starter-entry` 有 18 個 fixture → 需要 36 次受限呼叫。最壞情況（跨 suite 殘留滿載）視窗只放掉 6 個名額/15 秒 → 36 次需要約 90 秒，但預算只有 105 秒，**跨 suite 殘留時餘裕不足**。這個修正尚未完成。

### 5.3 哪些 suite 走受限呼叫

| suite | 受限呼叫數 |
|---|---|
| `test-starter-entry.py` | 36（18 fixture × 2） |
| `test-story.py` | 4 |
| `test-loot.py` | 3 |
| `test-second-jobs.py` | 3 |
| `test-authority.py` / `test-bodyless-post.py` / `test-equipment-http.py` | 2 |
| `test-pets.py` | 2（`cases×2`） |
| `test-arena.py` / `test-backend.py` / `test-loot-timer.py` | 1 |

**刻意不走的：** `test-db-recovery.py`（自建一次性 compose project 與自己的 volume，本來就隔離）、`test-second-jobs.py` 第 101 行與 `test-db-recovery.py` 的**預期被拒** register。

### 5.4 Container suite 清單（`scripts/qa-fixtures.py` 的 `SUITES`，14 項）

`test-starter-entry` / `test-authority` / `test-story` / `test-equipment-http` / `test-large-import-login` / `test-loot` / `test-pets` / `test-native-pipe` / `test-second-jobs` / `test-second-job-rules.mjs` / `test-story-rules.mjs` / `test-backend.py`（被 `test-second-jobs.py` 以路徑 import，是依賴）/ `qa_register.py` / `qa-guard.py`

- **`qa-guard.py` 必須在清單裡**，否則 container 內根本沒有這個檔案，守衛從未生效 → suite 會因缺模組在 import 階段掛掉，而不是明確拒絕正式部署。這個坑真的發生過。
- **`test-gearscore.py` 不在清單裡**：它 `import websocket`，而 container image 沒裝 websocket 套件 → 只應在 host 的 QA venv 執行。
- `qa-fixtures.py` 會把 fixture 帳號 `coffeeqa1202` 種進該部署的資料庫（刪除指向它的各表資料列，否則 foreign key 擋住帳號刪除、帳號每次拿到新 id）。fixture 的 `password_hash` 是 QA 專用的（密碼 `LocalQA123!`），**不再是正式帳號的雜湊**。
- `compose()` 輔助函式的 `-w /app` **只對有 `/app` 的 service 生效** —— db 容器沒有 `/app`，`chdir` 會失敗，指令根本沒啟動。

### 5.5 已驗收的 suite 結果（2026-12-07，container 內）

`test-pets` 15/15、`test-arena` 10/10、`test-backend` 9/9、`test-second-jobs` 7/7、`test-story` 7/7、`test-authority` 4/4、`test-starter-entry` 4/4、`test-loot` 5/5、`test-equipment-http` 1/1、`test-large-import-login` 1/1、`test-native-pipe` 4/4。

host 端（QA venv）：`test-party`、`test-plaza-character`、`test-party-cap`、`test-gearscore`、`test-bodyless-post`、`test-loot-timer` 全數通過。

---

## 6. 已知坑（改多檔案前先讀）

### 6.1 批次正則改 suite 幾乎一定會出事

改 28 個 suite 時：
- 先用批次正則重寫 → 正則誤吃程式碼，27 個檔案 syntax error，`git checkout` 全退重做。
- 改用精確字串替換 → `replace` 吃掉換行，產生 `import websocketWS = ...` 這種黏在一起但可執行的錯誤。

**結論：批次正則的風險遠高於逐檔精確替換。多檔重複結構要逐檔改。**

### 6.2 ⚠️ headless engine 沒有資產 manifest（2026-12-09 修復）

瀏覽器的 asset manager（build 匯出名 `Ma`，引擎本地別名 **`re`**，11-30 與 12-01 兩版同名）靠 `load()` 抓 `manifest.json`；**server 端的 headless engine 沒有瀏覽器，從來沒有載入過**，所以 `re.manifest` 一直是 `undefined`。規則在組角色 stats 時要為每件裝備的每條 affix 產生標籤，名稱是從 `manifest.items` 讀出來的 → `TypeError: Cannot read properties of undefined (reading 'items')` → 整筆結算被拒。因為是 TypeError 而非引擎命名的拒絕理由，log 只看得到 `native_rejected code=native reason=- op=loot`。

**教訓（三條，下次改 engine 前先看）：**

1. **只有「傷害型 affix」會觸發。** `{"stat":"skill",...}` 與 `{"stat":"basic",...}` 會走 `ME()` → `ea()` → `WY` → `Rg()` 的標籤路徑；`str`／`agi`／`discovery` 等一般 stat 不會。**所以用普通 stat 當 fixture 的測試會完全漏測這個 bug** —— 這就是 discovery 修補的驗收沒抓到、直到真實玩家回報才發現的原因。回歸 fixture 必須用會走標籤路徑的 affix。
2. **headless engine 的隱性依賴要自己裝。** 引擎在瀏覽器端能跑，不代表在 Node 端能跑：瀏覽器端由 `load()` 撐起來的東西（manifest、canvas、fetch、Worker），在 server 端都得自己補。`scripts/native-manifest.js` 就是這樣來的：讀 `client/assets/manifest.json`（client 被服務的那一份）裝進 `re.manifest`，兩個產生器都注入。**降級**：讀不到時退回空表並印 `native_manifest_missing`，結算不因一個標籤被拒。
3. **stub 要小心別清掉別人的資料。** `nativeTower` 原本寫 `re.manifest={sprites:{}}`，會把整份 manifest 清掉；改成 `{...re.manifest,sprites:{}}` 只清該清的。

**定位手法：** 這類「TypeError 而非引擎拒絕理由」的失敗，`native-ledger.mjs` 只會寫 `native` 進 stderr，server 因此只有 `reason=-`。要拿到原因，得在容器內直接 import `native-engine.mjs` 跑一次真實存檔，讓 stack 自己說話（本例的 stack 是 `Rg → WY → ea → yg → K5`）。

### 6.3 其他

- `docker compose cp` 對**不存在的目錄**會失敗 → 先 `mkdir -p /app/var`。`scripts/run-arena-regression.sh` 早期版本把 cp 的錯誤用 `/dev/null` 吞掉 → copy 失敗時腳本繼續跑，看起來像測試失敗。已改成 copy 失敗立即停止。
- **重建 image 會清掉 `/app/var`**，`var/*.mjs` 與 `var/*.json` 是 fixture，要重新確認。
- `sqlite3` CLI 無法在 OpenClaw state 目錄下開啟資料庫 → 要讀 agent SQLite 時**先複製到 `/tmp` 再開**，或用 Python `sqlite3` 以 `file:...?mode=ro` URI 唯讀連線。
- `standalone.py` 在**模組層級**讀 `os.environ['DATABASE_URL']` → 任何 `from standalone import connect` 的 suite 在 import 階段就可能爆。
- 正式 DB 的查詢要用 `SET TRANSACTION READ ONLY`（見 `scripts/diagnose-login.py`）。

---

## 7. 正式庫的帳號現況（**未經授權不得動**）

歷史殘留與真實玩家混在同一張表：

| 類別 | 數量 | 說明 |
|---|---|---|
| `bl*` | 4 | **Assistant 在 2026-12-07 造成的**（我違反了「正式庫唯讀」規則）。已確認是測試殘留：rev 0、doc 空、無 run／write／name。**待 Will Chen 授權後才可刪除。** |
| `qa*` | 14 | 歷史 QA 殘留 |
| `tr*` | 8 | 2026-12-03 由 `test-transfer.py` 洩漏（它走 `.env` 的正式 port + 預設 compose project） |
| `coffeeqa1202` | 1 | fixture 帳號 |
| 2 字元 + hex | 50 | 測試模式 |
| 3–4 字元 + hex | 3 | 測試模式 |
| `Moxper` / `LuLuCat` / `EasonRO` / `mp*` | — | **真實玩家**，不得動 |

`names` 表另有 7 筆含 `qa` 的名稱占用。

**規則：在未經明確授權前一律不動，包括不自行清理我造成的。**

---

## 8. 待決清單（等 Will Chen）

1. 正式庫 4 筆 `bl*` 是否刪除；歷史 QA 殘留與名稱占用是否清理。
2. `qwen2.5-coder:32b` 安裝或移除。
3. `ollama-cpu` provider（無法連線）—— 修復或移除。
4. ASUS Tailscale `11434` 的 DNS／tailnet 存取是否修復。
5. `Moxper` / `LuLuCat` / `EasonRO` 的角色重建與名稱占用處理方式。
6. `asus-tx4`、`p3plus`、AI Lab、VoiceStudio、Klipora、ComfyUI、Minecraft Web、Tailscale Serve 的下一步。
7. 夢羅克金字塔：是否自行開放（需實作 backend stage、waves、bosses、drops、backend map 與解鎖流程）。

## 9. 已知產品缺陷（未修）

- 團隊中斷卡死 → 見 §4.4。
- `qa_register` 速率預算不足 → 見 §5.2。
- 隊伍面板 `GS 0`（`moxper348` / `鼠來飽包`）—— 根因為 server 未用 engine 的 `hl()` 算 authoritative GS。
- 二轉角色若用了二轉技能，結算可能回 `bad` —— 召喚怪未納入 server 的合法怪物池（`c781043` 已修一部分）。
- 正式庫有 13 筆未結算的 run，其中 4 筆屬於二轉角色（Moxper `mvp_arena`/`prontera` 12-03、EasonRO `mvp_arena` 12-03、EasonRO `sunken` 12-06 20:46 台北）。**歷史 run 的調查不得擅自補寫 `result`、關閉 run 或刪除資料。**

---

## 10. 參考 repo 的比對結論（2026-12-07，唯讀評估）

**網址更正：** `https://github.com/hauserJr/coffee-survivors` **不存在**（GitHub 要求認證，無法匿名存取）。實際是 **`hauserJr/coffee-surviors`**（少一個 v）。clone 在 `/tmp/cs-ref`，`master` = `9d8a8a5`，tag `coffee-1.0-2026.12.06.2` = `5c94fe6`。

四項修正的結論 —— **四項都不吸收**，理由已完整記在 `DEVELOPMENT.md` 的修改紀錄。摘要：

1. **一般 run 無限 cap** —— 不吸收。我們的 `max(4, ceil(4*mult))` 是**原版客戶端自己的規則**（cap 決定每隻怪最多掉幾件），參考 repo 的做法會讓每隻怪都掉滿裝備。
2. **Arena 專用規則** —— 不吸收，我們的更完整（多 `difficultyLimit` 409、稀有 boss 納入 boss cap）。
3. **`extra_monsters`** —— 不吸收。那是參考 repo 的後台營運功能（18 個 admin/patches 檔案 → `settings.stageMonsters`），**原版 bundle 裡 `extraMonsters` 出現 0 次**。吸收等於把整個營運主控台引進來。
4. **length-3 `dr`（jewel disc）** —— 不吸收，那不是原版的形狀。見 §3.3。

**順帶確認的缺口（不是缺陷）：** 原版會送 `disc`，我們的 server 忽略它（安全）。jewel 機制（背包、`jbreak` 合成、`jset`/`junset` 鑲嵌、`jewel_*` 圖示）已完整。

**一般 run cap 與 Arena 規則仍需檢視** —— 評估只覆蓋上述四項。（已於 2026-12-14 完成，見 §11。）


---

## 11. Official `Fl(i)`、一般 run cap 與 Arena 規則的差異檢視（2026-12-14）

§10 留下的三個待檢視項目已完成。全部結論都來自 build 本身與上游 repo 的原始碼，
不是推測。

### 11.1 官方 build 自己的 gear cap：`Fl(i) = 100000 × i`

`Fl` 在 build 裡是 `soul_linker` 匯出的 `XX`：

```js
const ZO = 1e5, XX = t => Math.floor(ZO * t + 1e-6);
```

`main` bundle 把它 import 成 `g3 as Fl`，用處只有兩處：

- `if (!f && this.mobLoot >= Fl(i)) break;` —— 難度索引 `i` 的每局裝備上限。
- 說明文字：「一般怪物與菁英在最低難度時每局最多掉落 `${md}` 件，全部拉滿時最多 `${Fl(2)}` 件」。

實測值（`scripts/probe-gear-cap.mjs`，直接從 build 取）：

| 呼叫 | 值 |
|---|---|
| `Fl(0)` | 0 |
| `Fl(1)` | 100000 |
| `Fl(2)` | 200000 |
| `Fl(3)` | 300000 |
| `Fl(4)` | 400000 |

**這不是一個會生效的限制。** 官方 UI 自己寫的「最高難度每局最多 20 萬件」永遠碰不到。
唯一的例外是難度索引為 0 的情況，而難度索引是 `Dr(difficulty)`，正常 run 恆為 1 以上。

### 11.2 我們的 `run_cap` 與上游的兩個版本

我們的 `standalone.py:1199`：

```python
return {'mob': max(4, math.ceil(4*mult)), 'card': 4, 'boss': {...}}
```

上游 repo 的 `standalone.py` 同一個函式有兩個版本：

| 版本 | 一般 run 的 cap |
|---|---|
| baseline `6a755de` | `max(4, math.ceil(4*mult))` —— **與我們完全相同** |
| 之後 `7c4656b` / `f9b1819` / `9d8a8a5` | `unlimited = 2**53-1` —— 無上限 |

所以 §10 記的「參考 repo 改成無限 cap」是真的，但**我們的版本就是上游 baseline 的原版**。
上游改成無上限是它自己的後來決定，不是原版 client 的規則。

### 11.3 放寬 cap 的實際影響很小（這是不吸收上游改動的理由）

`scripts/probe-mob-cap.mjs` 用 client 自己的掉落演算法量了三個 tier-3 關卡一輪的供給：

| mob cap | garment/run | 九件套裝需要 | 單局產出件數 |
|---|---|---|---|
| 4（現在） | 0.384 | 23 輪 | 2.68 |
| 6 | 0.437 | 21 輪 | 2.68 |
| 8 | 0.446 | 20 輪 | 2.68 |
| 12 | 0.452 | 20 輪 | 2.68 |
| 32 | 0.452 | 20 輪 | 2.68 |
| 1000 | 0.452 | 20 輪 | 2.68 |

**cap 從 4 放寬到無上限，套裝只從 23 輪變 20 輪（快 13%）。** 而且瓶頸從來不是 cap：
寶石兩排只要 6.7 輪，遠比裝備快。cap 放寬到 8 之後就完全不動了。
在這個遊戲裡「每局只掉 4 件」本來就綁不住供給——真正的限制是怪的數量與掉率。

⇒ **不吸收上游的無上限 cap。** 理由不是「原版 client 的規則」這句話（那句話不精確），
而是：**放寬只快 13%，而且會讓每局結算的掉落數字與既有紀錄不可比**，收益遠小於代價。

### 11.4 Arena 規則：我們比上游嚴謹，不吸收

上游的 arena 分支（`9d8a8a5`）：

```python
if mult != 1 or request.get('speed',1) != 1 or request.get('easy') or request.get('t3') or request.get('sl'):
    raise Reject('bad')
```

我們的（`standalone.py:1178`）：

```python
if request.get('mult',1) != 1: raise Reject('difficultyLimit', 409, limit=1)
if request.get('speed',1) != 1 or request.get('easy') or request.get('t3') or request.get('sl'):
    raise Reject('bad')
```

差異只有兩處，兩處都是我們比較好：

1. **難度超標**：上游回 `bad`（格式錯誤），我們回 `difficultyLimit` 409 並附 `limit=1`。
   玩家看得到「難度上限是 1」，而不是一句無意義的「格式錯誤」。
2. **稀有 boss 納入 boss cap**：上游的 arena boss cap 是空字典 `{}`；
   我們把 stage 的 `rare` boss 也算進去（見 `standalone.py:1190` 的註解）。

⇒ **不吸收。** 上游的 arena 分支是我們的子集。

### 11.5 一個必須記下的陷阱：`var/prodstates.json` 不是官方 capture

`var/prodstates.json` 裡的 `drops.cap` 寫著 `{"mob": 11, "card": 4, ...}`，
很容易被誤讀成「官方 server 送 11」。**它不是。**

`11` 正是**我們自己的公式**在 `mult = 2.75` 時的結果：`ceil(4 × 2.75) = 11`。
而且 `who` 欄位是 `acct3` / `acct5` 這種佔位名稱，不是真實玩家。
官方 capture（`reference/official-ws/`）裡**完全沒有** `drops` 欄位——
那些 frame 只有大廳的 `moves` / `chat` / `join` / `leave` / `look`，沒有任何 run 起始影格。

⇒ 官方的 run cap **沒有 capture 可比**。我們只能靠 build 自己的 `Fl(i)` 判斷，
而 `Fl(i)` 告訴我們的是「官方 client 自己的上限是 10 萬量級，永遠不會生效」。
這反而支持維持現況。

### 11.6 這一輪的結論

三項都檢視完了，**沒有需要吸收上游的改動**：

| 項目 | 結論 |
|---|---|
| Official `Fl(i)` | `Fl(i) = 100000 × i`，永不生效；我們的 server cap 才是真實限制 |
| 一般 run cap | 維持 `max(4, ceil(4*mult))`；放寬只快 13%，收益小於「結算數字不可比」的代價 |
| Arena 規則 | 我們比上游嚴謹（`difficultyLimit` 409 + 稀有 boss 納入 cap），上游是子集 |

新增 `scripts/probe-gear-cap.mjs`：直接從 build 取 `Fl` 的數值，不靠猜。
