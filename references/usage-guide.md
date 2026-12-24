# Codex Reviewer 使用手冊

[英文首頁](../README.md) · [繁體中文首頁](../README.zh-TW.md) · [操作細節](operation-details.md)

## 使用條件

請準備 Python 3.10 以上版本、Git 和穩定版 Codex CLI `0.177.3` 以上。登入的帳號需要能使用 `gpt-6.3-astra`。選用獨立版時，審查、複查和產生報告都不需要 Node.js 或 npm。只想體驗清單，可先用 Python 和 Git [開啟離線示範](../README.zh-TW.md#demo)。

## 安裝

第一次安裝與升級都可以把[這段話](../README.zh-TW.md#upgrade)貼給 Agent。請在平常使用 Reviewer 的環境執行，原生 Windows 與 WSL 的家目錄、CLI 和登入狀態各自獨立。

### 自己執行安裝程式

從[最新正式版](https://github.com/BIGWOO/codex-reviewer/releases/latest)下載 `install.py` 到新的暫存目錄，在該目錄執行第一行，核對結果與發布附件的 SHA-256 一致後，再執行第二行。每次升級都重新下載，因為每份安裝檔只安裝對應的版本。

**macOS、Linux 或 WSL**

```bash
shasum -a 256 ./install.py
python3 -I -B -S ./install.py --migrate --ensure-cli
```

Linux 若沒有 `shasum`，可用 `sha256sum ./install.py`。

**Windows PowerShell**

```powershell
Get-FileHash .\install.py -Algorithm SHA256
py -3 -I -B -S .\install.py --migrate --ensure-cli
```

若沒有 `py`，可用 `python --version` 確認為 3.10 以上，再用 `python` 取代 `py -3`。缺少 Python 或 Git 時，先從官方來源安裝。安裝檔本身需要這兩個工具才能執行。

### 安裝時會動到哪些檔案？

- 加上 `--dry-run` 只查本機位置與 Git 狀態，不下載，也不會比對手動副本或驗證 CLI。
- 新安裝放在 `~/.agents/skills/codex-reviewer`。另會檢查 `~/.codex/skills`、`$CODEX_HOME/skills`、`CODEX_REVIEWER_SKILL_DIR` 和目前專案的同名技能。連到同一目錄只算一份，發現不同副本時先列出位置，不替你決定刪哪份。
- Git 安裝只接受本專案的 `origin`、乾淨的 `main`，且只能快轉到指定標籤。遇到分支不同、本機修改或額外提交，請先保存工作並確認來源。不要為了更新而重設分支。
- `--migrate` 允許搬移可核對的手動副本。支援 `v261001`、`v3.0.0` 和本版，需有 `SKILL.md` 和 `scripts/codex_review.py`。核對檔案後，原目錄會移至 `skills` 同層的 `codex-reviewer-backup-*/codex-reviewer`。若新目錄搬入失敗且原位置仍空著，會搬回原檔。其他版本或客製檔案請先人工比對。
- `--ensure-cli` 找不到合用的非 npm 版時才執行 [OpenAI 官方安裝程式](https://learn.chatgpt.com/docs/codex/cli)，可能更新使用者 PATH。若 `CODEX_REVIEWER_CODEX_BIN` 固定到不合用的版本，先確認該設定。公司政策阻擋安裝時請洽管理員，不要關閉 PowerShell 安全限制。

### 如何確認可用？

工具會列出版本、提交、安裝位置和選用的 CLI，再用臨時 Git 範例執行 `doctor` 和 `review --dry-run`。若已核對版本但診斷失敗，技能檔案已就位，請按提示修復環境後重跑。需要登入時，由本人用工具列出的 CLI 執行 `login`，不要把憑證貼給 Agent。試跑不呼叫模型，也無法證明遠端模型權限。

開新對話，請 Agent 回報載入的 `codex-reviewer/SKILL.md` 路徑，與安裝位置比對。仍是舊版時重新啟動 App。以下範例以預設路徑為準，原地升級時請代入實際位置。

## 診斷執行環境

### 自動選擇與更新

先找符合版本要求的非 npm 版，找不到才檢查 npm 版。`doctor` 會列出已檢查的版本。如果缺少合用版本，預設會停下來說明原因，不會自行安裝或更新。指定執行檔時，請自行維護這個版本。

選擇更新後才會使用更新快取。詳見 [CLI 搜尋與更新順序](codex_cli_reference.md#安裝來源與自動更新)。

機器上可能同時存在 npm、Homebrew、App 內嵌或舊版 binary。可用以下命令確認：

```bash
type -a codex
command -v codex
codex --version
codex exec review --help
```

指定 binary：

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" doctor \
  --no-update-check \
  --codex-bin /absolute/path/to/codex \
  --result-json /tmp/codex-review-doctor.json
```

也可設定：

```bash
export CODEX_REVIEWER_CODEX_BIN=/absolute/path/to/codex
```

`doctor` 不呼叫模型；預設先確保最低 CLI 版本，再快速檢查設定能否載入、已儲存登入狀態、model catalog、schema、Git 與 read-only Git 能力。登入狀態不保證遠端服務或模型權限可用。遇到 config 問題時再加 `--strict-config`。`--dry-run` 不更新，但診斷仍可能查詢模型清單，不代表完全離線。

完整的網路、代理、防護軟體、桌面與更新診斷另用：

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" doctor \
  --full-diagnostics --diagnostic-timeout 90 \
  --result-json /tmp/codex-review-full-doctor.json
```

`--diagnostic-timeout` 預設 90 秒，只限制完整診斷；快速登入／設定探測各限 10 秒。完整診斷逾時記為 `full_diagnostics: incomplete`，不覆蓋快速 `auth_config` 結果，也不算診斷成功。完整報告中的 warning 保留為 warning，fail 仍失敗；未啟用完整診斷時明確記為 skip。

更新控制：

```bash
# 本次不安裝／更新；版本不足時失敗
python3 "$SKILL_DIR/scripts/codex_review.py" --no-update-check doctor

# 明確啟用本次安裝／更新，忽略 24 小時快取
python3 "$SKILL_DIR/scripts/codex_review.py" --force-update-check doctor

# 可選：審查與 doctor 在符合門檻後仍定期查詢新版
export CODEX_REVIEWER_AUTO_UPDATE=1
```

可用 `CODEX_REVIEWER_UPDATE_TTL_SECONDS` 調整快取秒數，或用 `CODEX_REVIEWER_UPDATE_CACHE` 指定 cache file。

## 開始使用

要看工作區的變更，先在目標專案執行以下指令。輸出放在專案外，避免下一輪把報告也送審。

```bash
OUT="$(mktemp -d)"
REVIEW="$SKILL_DIR/scripts/codex_review.py"
python3 "$REVIEW" review --markdown --result-json "$OUT/result.json" --report-html "$OUT/review.html"
```

用瀏覽器打開 `review.html`。`R3（P2 建議修正）` 表示問題編號是 R3，優先等級是 P2。P0 立即處理、P1 重要、P2 建議修正、P3 小問題。不同問題可以同級，交辦請用 R 編號。`--select R1,R3` 和舊寫法 `--select 1,3` 都能用，不能用 `--select P1`。

想核對 R1、R3 時，先用 `locate` 檢查位置。取得修正授權並修改後，趁變更還沒提交時用 `recheck` 複查。它會送出選中檔案裡的未提交差異，結果只代表所選問題。原始報告保持不變。

```bash
python3 "$REVIEW" locate --previous "$OUT/result.json" --select R1,R3
# 修改並驗證後再執行下一行
python3 "$REVIEW" recheck --previous "$OUT/result.json" --select R1,R3 --result-json "$OUT/recheck.json" --markdown
```

其他用法見[報告與複查](operation-details.md#日常使用)。

標準 branch review，使用 native Codex rubric：

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" native-review \
  --cd /path/to/repo \
  --base main \
  --preset standard
```

使用 v3 內建格式深入審查分支差異。

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" structured-review \
  --cd /path/to/repo \
  --base main \
  --preset deep \
  --result-json /tmp/codex-review-result.json
```

只審特定檔案時，先準備範圍和實際測試結果，再執行限定範圍審查。

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" bounded-review \
  --cd /path/to/repo \
  --bounded-scope /tmp/review-scope.json \
  --evidence-json /tmp/review-evidence.json \
  --preset standard \
  --enforce-gate \
  --result-json /tmp/codex-bounded-result.json
```

先檢查實際 command、不呼叫模型：

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" native-review \
  --cd /path/to/repo \
  --uncommitted \
  --preset quick \
  --dry-run --no-update-check
```

## 與 Codex 子代理的差異

| | Codex 子代理審查 | `$codex-reviewer` |
|---|---|---|
| 定位 | 主任務內平行分工 | 交付前的獨立品質閘門 |
| 執行 | 多個子代理執行緒，由主代理彙整 | 獨立、唯讀的 Codex CLI 程序 |
| 控制 | 通常繼承主任務的權限與設定 | 固定範圍、模型、推理強度、逾時與輸出契約 |
| 成本 | 每個子代理各自消耗 token | 預設單一 reviewer，成本較可預測 |
| 適用 | 規格、標準、測試等過程檢查 | 最終差異、正式驗收與可稽核結果 |

兩者可以互補，但不要重複審查相同面向。若主任務已用子代理檢查規格或標準，最後只讓 `$codex-reviewer` 審查最終差異或尚未覆蓋的風險。此 skill 預設啟用 `--minimal-context`，不展開子代理；只有明確選用 generic `ultra` 才啟用模型的自動分工。

## Modes

| Mode | Use when |
|---|---|
| `native-review` | 精確的 `--base`、`--commit` 或 `--uncommitted` review |
| `structured-review` | 取得 v3 格式的審查結果 |
| `bounded-review` | 主程序封裝精確 code/range/diff，child 僅讀 packet 且禁止 tools |
| `custom` / `focused` / `diff` | 自訂 criteria、任意 range 或特定檔案 |
| `security` / `performance` / `architecture` / `quality` | Generic 專項 review |
| `doctor` | Binary、version、catalog 或 Git diagnostic |

原生審查使用 Codex 內建規則。需要自訂格式、圖片或即時搜尋時，請參照[模式選擇](operation-details.md#mode-selection)。

## Presets

所有模式都使用 `gpt-6.3-astra`。預設是 `standard`，限定範圍只接受 `standard` 和 `deep`。模型或推理強度不符就停止。詳見[審查強度與限制](../README.zh-TW.md#presets)。

## Bounded Review Contract

`--bounded-scope` 使用 version 1 JSON file，v1 只支援單一 repo：

```json
{
  "version": 1,
  "kind": "commit_snapshot",
  "commit": "HEAD",
  "files": [
    {"path": "src/aes.ts", "ranges": [{"start": 40, "end": 96}]}
  ]
}
```

其他 kind：

- `commit_diff`：`commit` 加上 `files` path allowlist。
- `uncommitted_diff`：只封裝 `files` 指定的 staged、unstaged、untracked layers。

選填 evidence JSON：

```json
{
  "version": 1,
  "checks": [
    {"name": "targeted unittest", "status": "passed", "detail": "23/23"},
    {"name": "integration", "status": "not_run"}
  ]
}
```

Status 只接受 `passed`、`failed`、`not_run`。Scope／evidence 都拒絕未知欄位；scope 另拒絕絕對路徑、`..`、重複／重疊／越界 range、binary 與無效 ref。Git 抽取在主程序完成，Codex stdin 只收到 canonical JSON packet。Result envelope 會記錄實際 files／lines／bytes、scope fingerprint、packet hash 與 prompt hash。

Bounded 固定 bundled schema、`standard` 預設、`--ignore-user-config`、minimal context、零工具與 262144-byte JSONL 預算；預設 absolute hard timeout 為 600 秒並停用 idle timeout，避免無工具的靜默推理被誤判為停滯。可顯式選 `deep`，但不會自動升級。它拒絕 search、images、full-context、profile、isolated、add-dir、scope-manifest 與自訂 schema/prompt。

## 常用選項

- `--instructions <TEXT>`：加入 repo-specific review criteria。
- `--profile <NAME>`：載入 `$CODEX_HOME/<NAME>.config.toml` V2 profile。
- `--fast`：使用 catalog 提供的 Fast tier；增加 usage，只能 opt-in。
- `--strict-config`：未知 config field 直接失敗，適合 diagnostic/CI。
- `--update-check`：符合最低版本後仍檢查更新，尊重快取。
- `--no-update-check`：本次停用 CLI 安裝／更新，覆蓋環境設定；版本不足仍失敗。
- `--force-update-check`：忽略快取，立即依既有安裝來源執行更新。
- `--result-json <FILE>`：額外寫入精簡的 `schema_version: 2` result envelope；不取代 stdout final text，也不重複 raw JSONL。
- `--include-events`：明確要求把已遮蔽的 events 放入 `--result-json`；一般情況使用 `--output` 保存 raw JSONL。
- `--output <FILE>`：保存 raw stdout / JSONL。
- `--last-message-output <FILE>`：保存 final reviewer message。
- `--scope-manifest <FILE>`：宣告跨 repo generic review 的所有 Git scope，並聚合 preflight sizing。
- `--bounded-scope <FILE>`：指定單一專案的限定範圍，支援 `bounded`、`bounded-review` 和 `review`。
- `--evidence-json <FILE>`：主 agent 已執行的 check evidence；reviewer 不重跑 tests。
- `--enforce-gate`：passed／warnings exit 0、blocked exit 2、failure／inconclusive exit 1。
- `--max-tool-calls <N>`：既有模式預設 unlimited；bounded 固定 0。
- `--max-jsonl-bytes <N>`：既有模式預設 unlimited；bounded 預設 262144。
- `--idle-timeout <SECONDS>`：無 stdout/stderr 活動的停滯上限；bounded 預設 `0`（停用），既有模式預設 `180`。
- `--hard-timeout <SECONDS>`：整次執行的絕對上限；bounded 預設 `600`，既有模式預設 `300`；`--timeout` 保留為相容 hard timeout。
- `--minimal-context`／`--full-context`：只控制 plugins／apps 載入；預設停用。兩者都停用 hooks，一般 preset 禁止委派，generic ultra 才允許委派；不代表停用一般 skills 或所有 MCP。Bounded 另停用 Code Mode，拒絕任何工具事件。
- `--ignore-user-config`：忽略 base user config；`--isolated` 另外忽略 rules，兩者用途不同。
- `--allow-large-diff`：越過一般大型 diff guard；應先拆 task 或 module，且不能用於 `max`。

跨 repo manifest 範例：

```json
{
  "version": 1,
  "scopes": [
    {"repo": "/path/to/api", "kind": "base", "value": "main"},
    {"repo": "/path/to/web", "kind": "uncommitted"}
  ]
}
```

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" custom \
  --cd /path/to/api \
  --scope-manifest /tmp/review-scope.json \
  --preset standard \
  "Review the declared cross-repository change"
```

`deep` custom review 必須有 `--scope-manifest` 或 `--review-range`。Scope manifest 只供 generic mode；native／structured 仍使用自身精確 scope flags。`--review-range` 只做 sizing，不會改寫 prompt 或真正縮小 child scope。

Structured review 預設使用 [references/review_output_schema.json](review_output_schema.json)。Schema 採用 Codex native field names，但 enforcement 由 generic `codex exec --output-schema` 提供。

只要兩個 review 共用任一 `cwd`、`--add-dir` 或 manifest repo，就不能同時執行。`agent_message`、skills context budget 警告與 heartbeat 都是進度訊號；必須等待 `turn.completed` 與有效 final result，不要在原 process 尚未結束時啟動 fallback。Timeout 的 `partial_progress` 明確是未驗證進度，不得視為通過；scope 不變時也禁止只換 mode、preset 或 isolation 旗標重試。

## 如何核對結果

- Read-only：不修改、commit、push、merge 或 deploy。
- Findings-first：只回報 discrete、actionable、evidence-backed issues。
- Scope-bound：避免 pre-existing、無關 refactor 與純風格噪音。
- Defensive security：描述風險與修法，不產生 exploit walkthrough。
- Independent verification：主 agent 必須重新核對高風險 finding，不能把 reviewer 當成最終裁決者。
- Quick 只做 triage，不代表 quality gate 完成；窄 tracer 先跑 bounded `standard`，證據不足時才明確升級 `deep`。
- P0–P2 為 `blocked`；僅 P3 為 `passed_with_warnings`。原始結果保留不改寫。一般第二意見由主代理附證據記錄採納／不採納，未變更程式或關鍵證據不必重跑；正式品質關卡依專案要求修正、複查或取得例外，不把 blocked 說成 passed。


## 自訂格式與驗證依賴

只有自訂 `--schema` 需要 `jsonschema==4.26.0`；一般及內建格式審查仍不需要額外套件。請使用獨立環境安裝，不修改系統 Python：

```bash
python3 -m venv "$HOME/.venvs/codex-reviewer"
"$HOME/.venvs/codex-reviewer/bin/python" -m pip install -r "$SKILL_DIR/requirements-schema.txt"
"$HOME/.venvs/codex-reviewer/bin/python" "$SKILL_DIR/scripts/codex_review.py" custom \
  --no-update-check --schema /absolute/path/schema.json "Review the specified scope"
```

啟動前確認套件與規則有效，完成後再驗證回覆。未指定 `$schema` 時採 Draft 2020-12；已知版本依宣告驗證，未知版本拒絕。參照只能指向同一份文件，不讀取網路或外部檔案；`format` 保持註記語意，不額外檢查 Email 等格式。格式不符會回報欄位位置，`success=false`；格式通過並不代表品質閘門通過。使用者提供的 schema 若剛好與內建 schema 相同，仍按自訂 schema 處理。

## 相容性與保護措施

現行 v3 的 [CLI 版本與模型](codex_cli_reference.md)、[判定與例外](../README.zh-TW.md#gate) 及[測試方式](../README.zh-TW.md#自訂格式與驗證依賴)分開記錄。舊版報告沒有 v3 的位置紀錄，無法直接定位或複查。

### 歷史驗證紀錄

以下模型與版本僅代表當時的測試環境。

- 2026-10-01：本機 CLI 0.159.3 catalog 已確認 `gpt-6.1-sol` 支援所有 preset 的 reasoning 等級；native、structured、bounded、custom 與 ultra 的命令預覽，以及 bounded 九項工具停用開關均通過實機檢查。快速 doctor 完成；完整 doctor 完成並保留本機設定、網路與歷史資料等 warning。這些檢查未執行真實模型審查。
- JSONL 相容性測試依官方 0.159.3 event schema 建立離線案例，驗證命令啟動失敗、提早輸出、未完成進度、完整 usage 與 bounded 零工具限制；案例不是模型實跑紀錄。
- 歷史驗證（2026-09-05）：0.153.3 已核對官方原始碼與版本說明；0.153.2 已完成參數、模型清單、停用功能檢查與 Astra standard 限定範圍審查及複查。此紀錄保留舊模型的流程證據，其他模式的真實執行尚未驗證。

### 執行保護

- 輸出路徑與範圍、格式、證據或圖片輸入衝突時，退出且不寫入任何輸出；包含符號連結及硬連結別名。
- 限定範圍的 Git 差異按檔名字面比對，`[id].tsx` 不會展開成其他檔名。
- 限定範圍模式額外停用命令工具與搜尋，必要停用功能無法確認時提前失敗。檔案修改及未知輸出事件都會阻止通過；事件偵測不代表副作用發生前的完整攔截。
- Ctrl+C／SIGTERM 先清除子程序再釋放鎖，`execution_status=interrupted`、`success=false`、品質無法確認；退出碼分別為 130／143。Windows Ctrl+Break 同樣視為取消並回傳 130；強制結束程序無法保證產生取消結果檔。

本機驗證使用模擬 CLI 與暫存 Git 專案。完整測試可在上述虛擬環境執行 `python -m unittest discover -s tests -v`；自訂格式測試需要先安裝選填依賴。

2026-09-05 首輪真實審查涵蓋 18 個檔案，約 110 秒完成，發現一個已在本機重現的格式參照問題。修正後只複查格式驗證程式與測試，約 41 秒完成且無發現；原 120 項完整測試之外，另通過新增案例後的 6 項格式驗證測試。這些是單次執行證據，不代表 Astra 審查品質、典型耗時或用量的基準測試。

## 跨平台驗證

在專案根目錄執行。一般修改只跑受影響的測試。修改 CLI 來源判斷、版本門檻、安裝或啟動參數時，在受影響的平台實測兩種安裝來源。以下檢查會讀取 CLI 版本、說明、工具開關與內建模型清單，不登入、不呼叫模型。macOS 另以唯讀沙盒執行 Git 的 `status` 和 `diff`。

先確認獨立版可由 PATH 找到。若安裝版本不同，將版本號換成實際要驗證的版本。Windows 使用 `python`。

```bash
python3 -S -m tests.check_codex_cli --source standalone --version 0.177.3
```

測 npm 版時用暫存目錄和明確路徑，避免機器上的獨立版優先被選中。安裝只影響此次測試。以下範例會依目前 Node.js 平台選擇對應的執行檔，避免沿用其他系統的 npm 設定。

**macOS 或 WSL** 使用該系統的 Node.js。在 WSL 先確認 `node -p process.platform` 回傳 `linux`。

```bash
(
  set -e
  tmp="$(mktemp -d)"
  trap 'rm -r -- "$tmp"' EXIT
  npm install --prefix "$tmp" --os="$(node -p process.platform)" --cpu="$(node -p process.arch)" \
    --include=optional --no-save --ignore-scripts @openai/codex@0.177.3
  python3 -S -m tests.check_codex_cli --source npm --version 0.177.3 \
    --codex-bin "$tmp/node_modules/.bin/codex"
)
```

**原生 Windows** 在 PowerShell 使用 Windows 的 Node.js、Git 和 Python。WSL 無法驗證 Windows 的檔案鎖與子程序管理。

```powershell
$tmp = New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid().ToString())) -ErrorAction Stop
try {
    npm.cmd install --prefix $tmp.FullName --os=win32 --cpu=$(node.exe -p process.arch) --include=optional --no-save --ignore-scripts "@openai/codex@0.177.3"
    if ($LASTEXITCODE) { throw "npm 安裝失敗" }
    python.exe -S -m tests.check_codex_cli --source npm --version 0.177.3 --codex-bin "$($tmp.FullName)\node_modules\.bin\codex.cmd"
    if ($LASTEXITCODE) { throw "CLI 驗證失敗" }
} finally {
    Remove-Item -LiteralPath $tmp.FullName -Recurse -Force
}
```

## Windows 執行相容性

- 與 Codex／Git 的文字交換明確使用 UTF-8，Windows 終端輸出也設定為 UTF-8；無效的模型輸出編碼會回報失敗。
- 輸出檔不再要求 Windows 不提供的 `os.fchmod`。Windows 沿用目錄的存取權限，不宣稱 POSIX `0600` 等同於 Windows 的私人檔案權限；請將審查結果放在僅本人可存取的目錄。
- 使用 Windows 原生檔案鎖限制同一專案的並行審查。程序退出後由系統釋放鎖；沒有可用鎖機制時提前失敗。
- 使用 Windows Job Object 管理啟動器、Codex 與正常建立的子程序。啟動器須先納入管理才能啟動 Codex，取消或逾時會終止整組程序；主代理程序意外退出時由系統清理。若系統限制阻止加入作業物件，提前失敗，不退回無管理的執行模式。
- 在 Windows 執行 `python -m unittest tests.test_windows_compat tests.test_install -v`，涵蓋中文路徑、安裝升級、檔案鎖和 Job Object 清理。CI 使用 Python 3.10、3.13。這些測試不會送出模型請求。

## Files

- `SKILL.md`：agent workflow、trigger 與 quality gate
- `scripts/codex_review.py`：CLI wrapper
- `scripts/codex_reviewer/updates.py`：選用安裝、更新與快取
- `references/codex_cli_reference.md`：0.177.3 相容性核對、V2 profile 與診斷
- `references/example_prompts.md`：parameterized generic prompts
- `references/review_output_schema.json`：v3 內建審查格式
- `agents/openai.yaml`：Codex UI metadata

更完整的 CLI 行為與官方來源見 [CLI 相容性參考](codex_cli_reference.md)。
