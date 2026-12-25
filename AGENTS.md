# AGENTS.md

開始工作時先讀本檔，不必等使用者提醒。

## 開工

- 做產品相關工作前，先讀根目錄 `App開發構想.md`。產品需求寫在該檔。
- 改任何東西之前，先檢查 `git status` 與目前分支。

## 在哪裡工作

- 使用者本機開著時，在本機開發並在本機提交。
- 只有電腦關著時才用雲端。本機回來後，由本機檢出拉取雲端變更。
- 已經在進行中的工作不要搬移。
- 只有使用者要求時才 push 或開 PR。

## 本機密鑰

- 本機密鑰只存在 Windows 檢出 `C:\Users\User\OneDrive\ng-den` 的 `backend/.env` 與 `backend/.onedrive-token.json`。
- 不要提交、不要推送、不要印出密鑰。
- 雲端 Agent 讀不到這些檔。需要本機值時在本機工作。
- Cloud Run 從 Google Secret Manager 讀取 Microsoft Client Secret 與 OneDrive Refresh Token，不讀上述本機檔。
- `backend/.env.example` 只列出變數名稱。
- 遵循 `.cursor/rules/local-secrets.mdc`。

## 後端與部署

- 後端執行環境是使用者本機或 Cloud Run。
- 服務：`ng-den`（完整閱讀器／後端）與 `ng-den-ingest`（投遞）。區域 `asia-east1`。
- 網址：`https://ng-den-1052788680516.asia-east1.run.app`、`https://ng-den-ingest-1052788680516.asia-east1.run.app`。
- 使用者未要求時不要部署。
- 部署後，本機檢出維持在 `main` 且與 `origin/main` 一致；未完成工作必須留在其分支時除外。

## OneDrive

- OneDrive 服務名稱是 `AI-E-BookBackend`，應用程式 ID 是 `547e1d04-1e7f-41fe-a1ae-d94ccd25b4c2`。
- 本機資料根目錄是 `C:\Users\User\OneDrive\ng-den`；雲端資料根目錄是 `/ng-den`。
- 上傳內容會自動歸檔。
- Cloud Run 從 Google Secret Manager 讀取 Microsoft Client Secret 與 OneDrive Refresh Token。不要寫入任何 Client Secret 或 Token 值。

## 前端

- 閱讀器 UI 以手機為主，平板直向與桌面也必須可用。
- 做前端工作時，遵循 `.cursor/rules/reader-ui-layout.mdc` 與 `.cursor/rules/angular-best-practices.mdc`。
