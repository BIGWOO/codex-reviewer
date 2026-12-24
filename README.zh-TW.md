<div align="center">

<img src="assets/codex-reviewer-cover.png" alt="Codex Reviewer v3 · GPT-6.3 Astra · 選取第 1、3 項進行複查" width="100%" />

# Codex Reviewer

[English](README.md) · **繁體中文**<br />
[看實際畫面](#why-install) · [試用示範](#demo) · [安裝或升級](#upgrade) · [開始使用](#quick-start) · [審查強度](#presets) · [限定範圍](#bounded-review-contract) · [正式審查](#gate) · [使用手冊](references/usage-guide.md)

</div>

## 看懂 Bug，再決定要修哪幾項

- **勾選想修的問題**，其餘先略過。送出前可以預覽修正清單，隨時重選。
- **用白話說明 Bug**，講清楚在什麼情況下會發生、誰會受影響。
- **一眼看出優先順序**，每項都標示重要程度，附上修正建議和驗證方法。
- **點「舉個例子」看實際情境**，再點「看證據」核對檔名、行號和判斷依據。
- **依原編號複查**，逐項確認哪些已修好、哪些仍有問題、哪些還缺證據。

Codex Reviewer 透過獨立的 Codex CLI 程序，用 `gpt-6.3-astra` 做唯讀審查。安裝獨立版 CLI 後，日常使用不需要 npm。

[![Release](https://img.shields.io/github/v/release/BIGWOO/codex-reviewer?style=flat-square&color=79C9AD&label=release)](https://github.com/BIGWOO/codex-reviewer/releases)
[![Tests](https://img.shields.io/github/actions/workflow/status/BIGWOO/codex-reviewer/test.yml?branch=main&style=flat-square&label=tests)](https://github.com/BIGWOO/codex-reviewer/actions/workflows/test.yml)
![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-343B43?style=flat-square)
![Codex CLI 0.177.3+](https://img.shields.io/badge/Codex_CLI-0.177.3%2B-343B43?style=flat-square)

<a id="upgrade"></a>

### 貼給 Agent，安裝或升級到最新版

macOS、Windows 和 WSL 都用這段。請貼到平常做審查的環境，Windows 和 WSL 各自安裝。

```text
請幫我安裝或升級 BIGWOO/codex-reviewer 到最新正式版。先辨識目前系統及技能位置。
檢查 Git 和 Python 3.10+，缺少時用可信的官方來源在使用者範圍補齊。
從 https://github.com/BIGWOO/codex-reviewer/releases/latest 下載 install.py 到新暫存目錄，
核對發布頁的 SHA-256 後，用 Python 執行 -I -B -S <安裝檔完整路徑> --migrate --ensure-cli。
保留備份，不卸載舊工具、不改登入設定。遇到多份安裝、客製修改、需要管理員權限或本人登入時先停下說明。
回報版本、提交、安裝位置、備份、CLI 來源與 doctor 和試跑結果。不要發起模型審查。
```

[手動安裝與排錯](references/usage-guide.md#安裝) · [v3.0.1 更新內容](references/releases/v3.0.1.md)

<a id="why-install"></a>

### 1. 點兩杯拿鐵，為什麼只收一杯的錢？

顧客把數量從一杯改成兩杯，小計卻停在 60 元。展開 **R1（P1 重要）**，就能看到應收的 120 元怎麼算，也能查到 `cart.py` 第 2 行只回傳單價，漏算了杯數。

![亮色審查清單。第一項標為重要，展開例子與證據後可看見小計少算 60 元的原因](assets/review-findings.png)

### 2. 這次只修金額和收據

**R 是問題編號，P 是優先等級。** R2 和 R3 都是 P2，這次只勾選 R1（P1 重要）和 R3（P2 建議修正）。按「預覽要修的項目」就能核對修正範圍與驗證方式，R2 的免運問題留到下次處理。

![亮色交辦草稿。已勾選結帳金額和收據杯數，免運問題留待下次處理](assets/review-handoff.png)

在支援後續訊息的 App 裡，確認草稿後就能交辦。離線報告可把最後一段貼回原對話，也可以直接說「只修 R1、R3」。勾選和預覽都不會改程式。修正前會核對版本，交辦修正不包含提交、推送或部署。

### 3. 修好後，對照原本的問題看結果

複查保留 **R1（P1 重要）、R3（P2 建議修正）**。兩杯拿鐵現在收 120 元，收據也印出兩杯。畫面上的「0 項發現」只限這次複查，R2 仍待處理。

![亮色複查報告。R1、R3 已驗證修正，並提醒R2 仍待處理](assets/review-recheck.png)

*以上三張圖都從離線報告實際擷取。咖啡店是虛構案例，審查與複查使用模擬回覆。*

<details>
<summary>報告裡的小彩蛋與例外處理</summary>

正式審查零發現，或選中的問題全部修好、沒有新發現，而且證據齊全時，報告可能會提到這次改動帶來的好處，隨機配一句鼓勵。同一份報告在對話、Markdown 和離線 HTML 都保留同一句，不會多呼叫模型，也不影響判定。

如果 15 項發現中有一筆路徑錯誤，報告會保留其餘 14 項和原編號，指出哪筆需要補證據。無法核對的項目不能交辦，整份審查也不能放行。

</details>

<a id="demo"></a>
## 不用登入，先試介面

在本專案目錄，用 Python 3.10 以上版本與 Git 執行。示範會在臨時目錄建立測試專案，用模擬回覆走完整的報告產生流程。這一步不呼叫模型。

```bash
OUT="$(mktemp -d)"
python3 -m tests.demo "$OUT"
printf '%s\n' "$OUT/demo.html" "$OUT/recheck.html"
```

用瀏覽器開啟 `demo.html`，展開例子、查看證據，或勾選兩項預覽草稿。再開啟 `recheck.html`，對照 R1、R3 的模擬複查結果。英文版放在同一個目錄的 `en/` 子目錄，只有示範報告使用翻譯介面，日常審查仍預設使用繁體中文。

<a id="install"></a>
<a id="quick-start"></a>
## 開始使用

**使用 Codex 獨立版，日常審查完全不需要 Node.js 或 npm。** 審查、複查、產生互動清單和離線報告都能直接使用。內建格式只用 Python 標準函式庫。

使用[上方提示詞](#upgrade)或依[手冊](references/usage-guide.md#安裝)安裝。需要 Git、Python 3.10 以上、穩定版 Codex CLI `0.177.3` 以上及可使用 Astra 的帳號。`--ensure-cli` 只在缺少合用的非 npm 版時執行[官方安裝程式](https://learn.chatgpt.com/docs/codex/cli)。

安裝後開新對話，請 Agent 確認載入的 `SKILL.md` 來自工具列出的目錄。以下範例用新安裝的預設路徑，舊版原地升級請換成實際路徑。若要重查環境，可執行：

```bash
REVIEW="$HOME/.agents/skills/codex-reviewer/scripts/codex_review.py"
python3 "$REVIEW" doctor
```

`doctor` 檢查本機設定與登入狀態。試跑只用臨時範例，不會把專案送給模型。帳號能否使用 Astra，仍要以實際審查結果為準。

Reviewer 先找 PATH 和官方安裝目錄中不需要 npm 啟動的 CLI。只要有符合門檻的穩定版，就不執行 npm 或 npm 版啟動器，即使 npm 版比較新也一樣。找不到合用版本時才嘗試 npm 版。也可用 `--codex-bin` 指定執行檔。預設不安裝或升級，詳見 [CLI 參考](references/codex_cli_reference.md#安裝來源與自動更新)。

<details>
<summary><strong>宿主只讀取 ~/.codex/skills？</strong></summary>

在 macOS／Linux，可將同一份 skill 連結到宿主的 skills 目錄。僅在目標路徑尚不存在時建立；已有安裝或連結就先確認來源。

```bash
mkdir -p "$HOME/.codex/skills"
ln -s "$HOME/.agents/skills/codex-reviewer" \
  "$HOME/.codex/skills/codex-reviewer"
```

Windows 的路徑與程序管理注意事項見[使用手冊](references/usage-guide.md#windows-執行相容性)。

</details>

### 在對話裡直接說

> 用 $codex-reviewer 看這次相對 main 的變更。先告訴我哪個問題會影響顧客，再列出證據。先不要改程式。

> R1 在什麼情況才會發生？拿一筆訂單舉例，順便打開對應程式碼。

> 只修 R1、R3。照剛才的例子驗證，告訴我修完有什麼不同。

### 在終端機保留可重看的結果

切到要審查的 Git 專案。以下命令審查已暫存、未暫存和未追蹤的檔案。審查結果存在專案外，避免下一輪把報告本身送審。

```bash
REVIEW="$HOME/.agents/skills/codex-reviewer/scripts/codex_review.py"
OUT="$(mktemp -d)"
python3 "$REVIEW" review --markdown \
  --result-json "$OUT/result.json" --report-html "$OUT/review.html"
```

| 想做的事 | 使用方式 |
|---|---|
| 比較目前分支與 main 的共同起點 | `review --base main` |
| 只看某次提交，合併提交以第一個父提交為基準 | `review --commit HEAD` |
| 追加驗收情境 | `review --instructions "核對杯數從一杯改成兩杯後的小計"` |
| 先看範圍與命令，不執行推理 | `review --dry-run --result-json "$OUT/plan.json"` |
| 用既有結果重建清單，不再呼叫模型 | `report --previous "$OUT/result.json" --report-html "$OUT/review.html"` |
| 核對版本並找出原始檔與行號 | `locate --previous "$OUT/result.json" --select R1,R3` |
| 修正後只複查所選檔案的未提交差異 | `recheck --previous "$OUT/result.json" --select R1,R3 --result-json "$OUT/recheck.json" --markdown` |

建議把輸出存在專案外，避免下次把舊報告一起送審。輸出前會檢查目的地是否指向受審檔案，包含硬連結。完整工作區審查會等版本核對結束，才在專案內建立指定的新紀錄檔。

預設報告不附原始碼。確認適合揭露時，加 `--include-source` 會核對檔案內容後附上引用行，每項最多 12 行，每行最多 240 字。檔名、說明與證據仍可能涉及私有資訊，請先檢查再分享。要嵌入支援的 App，可用 `--ui-fragment` 產生互動片段。App 是否能直接送出交辦取決於當下可用的功能。

<a id="presets"></a>
## 審查強度

| 選項 | 推理強度 | 適合時機 |
|---|---|---|
| `--quick` | medium | 開發途中先掃一眼 |
| `--preset standard` | high | 日常審查與正式檢查，預設值 |
| `--preset deep` | xhigh | 經明確指定，深入看複雜問題 |
| `--preset ultra` | ultra | 明確允許分工的通用審查，最多兩個並行代理 |

所有模式固定使用 `gpt-6.3-astra`。模型或推理能力不符就停下來說明。原生審查與限定範圍審查都不使用 ultra。另有 `--reasoning-effort max`，限能完整計算差異的單一專案，最多 15 個檔案、1,200 行增刪，不能略過上限。限定範圍模式只接受 standard 和 deep。

<a id="modes"></a>

## 依工作選模式

| 想做什麼 | 模式 |
|---|---|
| 保存穩定的 JSON findings | `review` 或 `structured-review` |
| 只看特定程式片段與驗證證據，禁止 reviewer 使用工具 | `bounded` 或 `bounded-review` |
| 使用 Codex 內建審查規則 | `native-review` |
| 自訂條件或安全、效能、架構等專項審查 | `custom`、`security`、`performance`、`architecture` 等 generic 模式 |
| 確認安裝與環境 | `doctor` |

Native 使用 Codex 內建規則，不能套用同一份自訂提示、output schema、圖片或 live search。更多選擇見[模式與操作細節](references/operation-details.md)。

<a id="bounded-review-contract"></a>
## 限定範圍，把證據交給審查者

已經知道問題在哪幾個檔案時，主代理可以先抽出指定內容，附上測試結果。審查程序只接收這份資料，工具呼叫上限為零。結果記錄實際檔案數、行數、位元組數與內容雜湊，方便核對審了什麼。

以下範例在本專案執行，只看目前提交中負責放行判定的檔案。

```bash
cat > "$OUT/scope.json" <<'JSON'
{
  "version": 1,
  "kind": "commit_snapshot",
  "commit": "HEAD",
  "files": [{"path": "scripts/codex_reviewer/gate.py", "ranges": [{"start": 11, "end": 34}]}]
}
JSON
python3 "$REVIEW" bounded --bounded-scope "$OUT/scope.json" \
  --result-json "$OUT/bounded.json" --markdown
```

`commit_snapshot` 取指定行，首尾都包含。要看某次提交的差異，用 `commit_diff` 和檔名陣列。要看尚未提交的差異，用 `uncommitted_diff` 和檔名陣列，省略 `commit`。只接受專案內的相對路徑。

可加 `--evidence-json` 傳入主代理的檢查結果。下方是格式示例，請填入實際結果。

```json
{
  "version": 1,
  "checks": [
    {"name": "結帳小計", "status": "passed", "detail": "單價 60 元，兩杯合計 120 元"},
    {"name": "舊版畫面", "status": "not_run", "required": false}
  ]
}
```

檢查預設為必要項目。必要檢查出現 `failed` 或 `not_run` 會留下證據缺口。沒有提供測試資料，代表這份審查沒有附測試證明。

<a id="gate"></a>
## 正式審查怎麼判定

需要讓 CI 決定是否繼續時，在 `review` 或 `bounded` 加上 `--enforce-gate`。一般執行的退出碼 0 只代表命令成功完成。正式審查另檢查結論、問題優先度與證據是否充分。

| 退出碼 | 判定 | 下一步 |
|---|---|---|
| `0` | 結論正確，無關鍵缺口。只剩 P3 時為帶提醒通過 | 繼續既定流程，保留提醒 |
| `2` | 有 P0、P1 或 P2 問題 | 核對原因並修正，再驗證受影響範圍 |
| `1` | 執行失敗、缺少結論、證據不足或選項不適用 | 查看錯誤或補齊關鍵證據 |
| `130` 或 `143` | 使用者中斷或程序收到結束訊號 | 核對取消原因 |

快速檢查、純文字模式、試跑、自訂格式和局部複查都不能替整份變更放行。只有進度訊息、審查逾時或必要檢查沒做，也拿不到正式通過。第一份結果保持原樣，方便回查每項問題的處置。限定審查的結論只適用於報告列出的檔案、差異或行數。

若模型已完成，但個別問題的格式或位置無法核對，工具會回傳 `1`。`--result-json` 保存完整回覆和 `invalid_findings`，以從 0 開始的索引對應原始 `findings`。`--markdown`、`--report-html`、`--ui-fragment` 和離線 `report` 都能顯示其餘有效項目。版本變動、逾時或缺少完整結論時，不會沿用舊位置。

## 相容性與保護措施

這是社群維護的工具。審查程序只有工作區的讀取權限，送審的程式碼仍會傳給你設定的模型服務並使用帳號額度。審查結果需要核對，也不能取代測試。

<details>
<summary>與官方 Codex 審查有什麼差別？</summary>

| 面向 | 官方 Codex | 這個 skill 多做的事 |
|---|---|---|
| 程式碼審查 | CLI `/review` 可審未提交變更、commit、base branch 或自訂指示 | 統一入口與模式選擇；native 模式仍使用官方審查規則 |
| 唯讀與執行控制 | 官方 review 不修改工作區；CLI 也提供 sandbox 與設定控制 | 明確套用 read-only、ephemeral、停用 hooks 與一般代理委派等政策 |
| Structured output | 官方 `codex exec --output-schema` 可產生指定格式 | 封裝內建 findings schema、結果 envelope、本地驗證與 gate 判定 |
| 精確範圍 | 官方支援 Git 審查範圍與提示指定需求 | bounded 模式將確切片段、差異與 evidence 封裝成 packet，禁止 child tools |
| 自動 PR 審查 | 官方 GitHub 整合支援 `@codex review` 與自動審查 | 聚焦本地與主代理流程；安裝後不會自動啟用 GitHub PR bot |

</details>


- v3 保留 `structured-review`、`bounded-review`、`native-review` 和原有專項命令。原生模式採用 Codex 內建規則。自訂規格、圖片、跨專案與進階參數見 [操作細節](references/operation-details.md)。
- `--result-json` 保留 `schema_version: 2` 外層格式。內建審查新增 `evidence_gaps`、例子、建議、驗證方式和證據。依賴舊欄位集合的解析器需依 [v3 格式](references/review_output_schema.json) 更新。舊結果缺少位置紀錄，不能用來定位或複查。
- 同一專案的不同子目錄共用執行鎖。限定範圍模式預設 600 秒，完整審查預設 300 秒。逾時請核對範圍與進度，不會自動換模型重跑。
- 所有審查使用唯讀沙箱。限定範圍還會停用工具開關並檢查事件，遇到工具呼叫或未知事件即失敗。這些檢查無法保證在所有副作用發生前攔截。

## 自訂格式與驗證依賴

自訂 `--schema` 才需要安裝 `requirements-schema.txt`。在專案根目錄執行本機測試，測試使用模擬 CLI，不消耗模型用量。

```bash
python3 -m pip install -r requirements-schema.txt
python3 -m unittest discover -s tests -v
```

### 開發者選用的介面測試

只有要自動測試介面或重拍截圖時，才需要下面的工具。直接開啟離線報告或[試用示範](#demo)都可跳過這段。

在專案根目錄使用 Node.js 20 以上版本與 npm。測試套件和[鎖定版本](tests/package-lock.json)放在 `tests/`，不必全域安裝 Playwright，也不用設定 `NODE_PATH`。

```bash
OUT="$(mktemp -d)"
python3 -m tests.demo "$OUT"
npm --prefix tests ci
npm --prefix tests run install-browser -- --only-shell
npm --prefix tests test -- "$OUT"
```

已有 Chrome 時可略過下載瀏覽器，最後一步改用 `CHROME_CHANNEL=chrome npm --prefix tests test -- "$OUT"`。要重拍中英文首頁各三張亮色截圖，在最後再加一個參數 `"$PWD/assets"`。

### CI 與跨平台驗證

[GitHub CI](.github/workflows/test.yml) 在 PR 和推送到 main 時執行 6 項檢查。Ubuntu 和 Windows 各測 Python 3.10、3.13，另外在 Ubuntu 測互動報告和固定版 Codex CLI。只有報告的瀏覽器測試需要 npm。每週排程只測最新版獨立 CLI，手動執行則包含全部檢查。

修改 CLI 探測、安裝或啟動流程時，依[跨平台驗證步驟](references/usage-guide.md#跨平台驗證)在 Mac、WSL 和原生 Windows 檢查獨立版及 npm 版。macOS 也會驗證唯讀沙盒能否讀取 Git 差異。

## Windows 執行相容性

Windows 使用 UTF-8、原生檔案鎖與 Job Object 管理子程序，輸出沿用目錄存取權限。使用 `python -m unittest tests.test_windows_compat -v` 在 Windows 驗證。上方範例使用 Bash。

[技能入口](SKILL.md) · [CLI 診斷與版本](references/codex_cli_reference.md) · [審查提示範例](references/example_prompts.md) · [v3 設計與驗收](references/v3-plan.md)

[英文首頁](README.md) · [使用手冊](references/usage-guide.md) · [歷史版本 v261001](references/releases/v261001.en.md) · [回報問題](https://github.com/BIGWOO/codex-reviewer/issues)
