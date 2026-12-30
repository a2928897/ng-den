# AGENTS.md

開始工作時先讀本檔，不必等使用者提醒。

## 開源與機密

- 本專案是開源產品，授權為 MIT。授權全文見根目錄 `LICENSE`。
- 任何機密都不可寫入版本控制。倉庫、規則、範例檔、提交說明、公開文件與提示詞範本都只能放佔位符或變數名稱。
- 機密包含密碼、投遞 Bearer Key、JWT、`OWNER_API_KEY`、Microsoft Client Secret、OneDrive Refresh Token，以及 `backend/.env` 與 `backend/.onedrive-token.json` 裡的實值。
- 實際閘道網址、Cloud 專案、服務名、家人代號與成員識別碼也只留在本機或私下交給對應 Agent，不提交。
- 遵循 `.cursor/rules/local-secrets.mdc`。

## 開工

- 開工先讀根目錄 `STATUS.md`，再讀 `App開發構想.md`。`STATUS.md` 寫目前進度與下一步。產品需求仍寫在 `App開發構想.md`。
- 改任何東西之前，先檢查 `git status` 與目前分支。
- 進行中的工作、等待中的工作或下一步有變時，必須在同一次變更裡更新 `STATUS.md`。

## 在哪裡工作

- 使用者本機開著時，在本機開發並在本機提交。
- 只有電腦關著時才用雲端。本機回來後，由本機檢出拉取雲端變更。
- 已經在進行中的工作不要搬移。
- 只有使用者要求時才 push 或開 PR。

## 本機參數與密鑰

- 需要本機路徑、Microsoft 應用程式 ID、應用程式服務名稱、Cloud 專案、Cloud Run 服務名、區域、專案編號或服務網址時，讀取本機 `backend/.env`。
- 不要把 `backend/.env` 裡的實值寫回倉庫、規則、範例檔、提交說明、對話或日誌。
- `backend/.env` 與 `backend/.onedrive-token.json` 只存在本機檢出，不可提交或推送。
- 雲端 Agent 讀不到這些本機檔。需要實值的工作在本機做。
- Cloud Run 從 Google Secret Manager 讀取 Microsoft Client Secret 與 OneDrive Refresh Token，不讀上述本機檔。
- `backend/.env.example` 只列出變數名稱。

## 後端與部署

- 後端執行環境是使用者本機或 Cloud Run。
- 完整閱讀器／後端與投遞閘道的服務名、區域與網址，從 `backend/.env` 的 `CLOUD_RUN_SERVICE`、`CLOUD_RUN_INGEST_SERVICE`、`GCP_REGION`、`CLOUD_RUN_URL`、`CLOUD_RUN_INGEST_URL` 讀取。
- 使用者未要求時不要部署。
- 部署後，本機檢出維持在 `main` 且與 `origin/main` 一致；未完成工作必須留在其分支時除外。

## Secret Manager 版本上限

- 適用於每一個會存入新版本的 Secret Manager 密鑰，不論由程式寫入或人工更換。
- 每次成功存入新版本後，必須銷毀（destroy）所有較舊的版本，確保該密鑰只留最新 1 個版本。
- 停用（disable）的版本仍會計費，只有銷毀的版本免費。不可用停用代替銷毀。
- 程式寫入新版本一律使用 `backend/src/ng_den/secret_versions.py` 的 `add_secret_version`，不可直接呼叫 Secret Manager 新增版本。人工更換時，先確認服務用新值運作正常，再手動銷毀所有舊版本。
- 多個執行個體同時寫入時，清理完成後仍須只剩最新 1 個。清理失敗只記錄警告，不可讓當次請求失敗。
- 執行身分需要該密鑰的列出與銷毀權限（`roles/secretmanager.secretVersionManager`），只授予該密鑰，不授予整個專案。
- 服務一律讀取 `latest`，不可固定引用某個版本編號，否則該版本被銷毀後服務會失敗。

## OneDrive

- Microsoft 應用程式 ID 與服務名稱從 `backend/.env` 的 `MS_CLIENT_ID` 與 `MS_APP_SERVICE_NAME` 讀取。
- 本機程式碼庫路徑從 `LOCAL_REPO_PATH` 讀取；本機資料根目錄從 `LOCAL_ONEDRIVE_ROOT` 讀取；雲端資料根目錄由 `ONEDRIVE_ROOT` 指定。
- 上傳內容會自動歸檔。
- Cloud Run 從 Google Secret Manager 讀取 Microsoft Client Secret 與 OneDrive Refresh Token。不要寫入任何 Client Secret 或 Token 值。

## 前端

- 閱讀器 UI 以手機為主，平板直向與桌面也必須可用。
- 做前端工作時，遵循 `.cursor/rules/reader-ui-layout.mdc` 與 `.cursor/rules/angular-best-practices.mdc`。
