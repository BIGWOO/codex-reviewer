# Codex Reviewer 操作細節

只讀選定模式需要的章節。一般使用先看 [SKILL.md](../SKILL.md)。

## 日常使用

用 `review` 取得內建格式，預設審未提交的變更。傳入 `--bounded-scope` 會改用限定範圍。加入 `--markdown` 切換終端顯示，原始結論仍在 `--result-json`。另外可用 `--report-html` 和 `--ui-fragment` 產生清單，只有指定 `--include-source` 才會附上已核對的程式碼。輸入與輸出應使用不同路徑。

`report` 和 `locate` 不呼叫模型，只讀既有 v3 結果。請用同一份可信任的結果檔和報告識別碼追查編號，檔案群組會依最重要的問題排序，原始 JSON 的排列順序可能不同。識別碼用來比對報告，沒有數位簽章的效力。

`recheck` 會讀取 `--select` 指定的原始問題和驗證方式，對應到原專案已變動的檔案，重新建立限定範圍的未提交差異。送出的內容包含選中檔案的所有變更層和上下文，即使其他問題也在同一檔案，交辦仍只限所選項目。檔案已重新命名、已提交、沒有新差異或跨專案時，請另外確認正確範圍。複查另存新結果，不能加 `--enforce-gate`。

複查專用的 `recheck_results` 依原 `id` 提供 `status` 和白話 `reason`。`resolved` 表示已修，`unresolved` 表示仍有問題，`insufficient_evidence` 表示證據不足。仍有問題時，`finding` 對應本輪 `findings` 從 1 開始的序號，其餘填 0。漏答、重複或對應無效時會列入證據缺口。新增問題另編號，不占用已結案的編號。原編號有缺漏時，未配對的發現先標示「待核對原編號」。

完整工作區審查結束時重新核對變更清單、HEAD、暫存區與檔案內容。子模組會核對實際簽出的提交，未初始化或有未提交變更時會提示分開處理。限定工作區審查只核對指定檔案和比較基準，在擷取差異前後及取得回覆後各檢查一次。刪除檔案的報告會標示刪除前的版本。符號連結只顯示連結文字，不會開啟它指向的檔案。

## Mode Selection

| Need | Mode |
|---|---|
| Base branch、單一 commit、未提交變更，使用內建 rubric | `native-review` |
| 穩定 JSON schema | `structured-review` |
| 精確檔案／range packet，禁止 child tools | `bounded-review` |
| 自訂 criteria、任意 range、規格、架構、安全或效能 | `custom`、`diff`、`focused` 或專用 generic type |
| 圖片或 live search | Generic only |
| Ultra / subagents | Generic only，且必須明確 opt-in |

已核對 `codex-cli 0.177.3` 原始碼：native review 不支援 output schema 與 images，並停用 web search、Collab 與 MultiAgentV2。Native scope 的 `--base`、`--commit`、`--uncommitted`、custom prompt 四者互斥；`--title` 只能搭配 `--commit`。Helper 同時指定 `model` 與 `review_model`，避免設定檔改變實際審查模型。

最低 stable CLI 為 0.177.3；歷史實際執行與本次驗證的範圍統一記錄於 [使用手冊的相容性與保護措施](usage-guide.md#相容性與保護措施)。

## Presets

模型、推理等級與 `max` 限制統一維護於 [README Presets](../README.zh-TW.md#presets)。預設為 `gpt-6.3-astra` + `high`；helper 以 catalog 驗證能力，指定其他模型會失敗。Generic ultra 才明確啟用模型分工，native／bounded 禁止 ultra。

## Run

先解析 skill path：

```bash
SKILL_DIR="${CODEX_REVIEWER_SKILL_DIR:-$HOME/.agents/skills/codex-reviewer}"
```

Native branch review：

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" native-review \
  --cd /path/to/repo \
  --base main \
  --preset standard
```

Structured deep review：

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" structured-review \
  --cd /path/to/repo \
  --base main \
  --preset deep \
  --result-json /tmp/codex-review-result.json
```

Bounded standard review（scope JSON 由 caller 建立，tests 由主 agent 先執行）：

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" bounded-review \
  --cd /path/to/repo \
  --bounded-scope /tmp/review-scope.json \
  --evidence-json /tmp/review-evidence.json \
  --preset standard \
  --enforce-gate
```

Binary 或 auth 不確定時，先跑不呼叫模型的診斷：

```bash
python3 "$SKILL_DIR/scripts/codex_review.py" doctor \
  --result-json /tmp/codex-review-doctor.json
```

使用 `--dry-run` 檢查最後命令。`doctor` 與審查預設只檢查版本。更新須透過旗標或環境設定啟用。使用 `--codex-bin /absolute/path/codex` 或 `CODEX_REVIEWER_CODEX_BIN` 選定並自行管理固定 binary；版本不足即失敗。需要附加 repo-specific criteria 時用 `--instructions`，不要把 scope 與 prompt 偷混進 native positional argument。

跨 repo 的 generic review 必須使用 `--scope-manifest <JSON>` 宣告每個 repo 的 `uncommitted`、`base`、`commit` 或 `range` scope。Deep custom review 必須提供 manifest 或 `--review-range`，避免未 sizing 的廣域審查。

所有 review 都停用 hooks；一般／bounded review 停用 V1、V2 並設定 `agents.enabled=false`，generic ultra 才允許委派，由目前模型／provider 選擇 V1 或 V2，代理並行上限為 2。預設 `--minimal-context` 另停用 plugins／apps；`--full-context` 只恢復 plugins／apps，不改變委派與 hooks 限制，也不代表停用一般 skill discovery 或所有 MCP。Bounded 另停用 Code Mode，並以 JSONL policy 強制零工具。只有非 bounded review 確定需要完整 context 時才用 `--full-context`。

Bounded 啟動前另確認 CLI 能停用命令工具與設定搜尋停用；檔案修改及未知事件均不得判定通過。這是啟動控制加事後偵測，不代表所有工具在發生副作用前都能被攔截。Ctrl+C／SIGTERM 會先清除子程序再釋放鎖，結果為 `interrupted`／`inconclusive`，退出碼分別是 130／143。

自訂 `--schema` 需在使用者選定的 Python 環境安裝 `requirements-schema.txt`；不得在執行中自動安裝。缺套件、規則無效或外部參照都要在模型啟動前失敗；回覆需通過本機格式驗證。內建 schema 保持零額外依賴。輸出路徑與輸入衝突時不得寫入任何結果檔。

Windows 使用 UTF-8、原生檔案鎖與 Job Object 程序管理；納管失敗不得繞過控制重試。Windows 檔案沿用目錄存取權限，不以 `chmod` 宣稱私人權限。Ctrl+Break 視為取消；強制結束時不保證有結果檔。Windows 驗證狀態與無模型測試方式見 [使用手冊](usage-guide.md#windows-執行相容性)，macOS 測試不代表 Windows 實機通過。

`--ignore-user-config` 只忽略 base user config，仍保留 project rules；`--isolated` 則等同 `--ignore-user-config --ignore-rules`，兩者都不保證停用 skill discovery。Bounded mode固定使用 `--ignore-user-config` 並拒絕 `--isolated` 和 `--ignore-rules`。

`--max-tool-calls` 與 `--max-jsonl-bytes` 對既有模式預設 unlimited；bounded 固定零工具並預設最多 262144 JSONL bytes。Policy violation、timeout 或缺少終態都不得視為 final success。Scope 不變時禁止只替換 mode／preset／隔離旗標重試 timeout；先縮小 packet 或由 caller 明確決定下一步。

Bounded review 預設 `--hard-timeout 600` 並停用 idle timeout（effective `--idle-timeout 0`）；零工具推理可能長時間沒有 JSONL event，不能把靜默本身當成 hang。Native／其他 generic mode 維持 hard 300／idle 180。Caller 顯式傳入的 timeout 仍優先。

## 進階選項

- `--output` 保存原始 JSONL，`--include-events` 另在結果檔保留已處理的事件。這些內容可能包含專案資訊，請用私人目錄。
- `--last-message-output` 只保留結論文字。判斷執行狀態請讀 `--result-json`。
- `--fast` 只在模型清單宣告支援時使用。`--profile`、`--strict-config`、`--context-window` 與 `--auto-compact-token-limit` 適用於需要明確設定的情況。
- 一般審查預設上限 40 個檔案、3,000 行。可用 `--max-changed-files` 和 `--max-diff-lines` 調整。先按模組拆分，確有需要才用 `--allow-large-diff`。
- 通用 `custom`、`diff` 等模式會把 `--review-range` 解析為固定提交，用於計算範圍並加入提示。跨專案可用 [範圍清單範例](codex_cli_reference.md#context-與大型-diff)。
