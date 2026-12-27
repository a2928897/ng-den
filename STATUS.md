# 目前進度

核對時間：2026-12-27 Asia/Taipei。

## 進行中

沒有。既有 15 篇文章已依「至少 5 個細標籤」規則更新。Meta Muse 投遞規則已在 `cursor/muse-tag-detail`。標籤篩選仍在 `cursor/tag-filter`，草稿 PR 為 #27。

## 等待中

等使用者把新的 Muse 標籤規則貼回 Meta Muse。標籤篩選草稿 PR #27 與 Muse 標籤規則都還待決定是否合併。

## 近期完成

既有 15 篇文章已重標。每篇至少 5 個標籤，大類只留「技術文章」，其餘改為可篩選的細主題。本機文章 Catalog 已讀到新標籤。

登入優化與登入頁標語已合併到 `main`（PR #25）。正式前端已換成新標語。

組圖開啟加速已上線。閱讀器後端修訂為 `ng-den-00014-c9k`。投遞服務仍為 `ng-den-ingest-00007-gn5`。閱讀器：https://a2928897.github.io/ng-den/

首次出圖加速已合併到 `main`。GitHub Pages 與 CI 在 `c87b88c` 都已成功。正式前端已換成新程式：同一分區 manifest 只讀一次；Catalog 依 item id 下載時不再另做 Graph metadata 請求；圖片 Catalog 到齊後先顯示首頁圖片。

正式閱讀器已用擁有者帳號重測。登入成功後，Catalog 約 2.8 到 4.6 秒，首頁第一張縮圖約再 0.7 到 1.1 秒。先前登入後要先等 Catalog 約 8 到 11 秒。從按下登入到首頁出現圖片，這次約 14 到 20 秒，其中登入本身約 9 到 17 秒。首頁 6 張圖片與圖片清單都已顯示。

登入慢的主因已查清：密碼驗證本身約 23 毫秒。成功登入會對 OneDrive 做多次循序讀寫。`members.json`、`credentials.json`、`refresh-sessions.json` 每次都先查路徑再下載；成功後又重寫 credentials 與 sessions，寫入前還會再確認資料夾。本機一次成功登入約 15.9 秒，其中 JSON 讀取約 11.0 秒，Graph metadata 約 8.1 秒，下載約 5.7 秒。成員快取命中也省不掉後面的重讀與寫入。

本機重啟後端後重測成功登入。第一次約 5.2 秒，Graph metadata 約 3.1 秒。同一執行個體接著兩次約 1.8 秒與 2.2 秒，這兩次沒有 Graph metadata，JSON 讀取約 0.6 到 1.0 秒。先前本機成功登入約 15.9 秒。

本機先前對 OneDrive 量到完整 Catalog 第一次約 4.9 秒。

## 未排程

- 主題色切換（後續）
- 冷啟動登入時間
- 聊天介面中的 agent 數量無法從聊天清除
- `App開發構想.md` 的後續規格階段，例如家人留言、搜尋、離線與管理頁

## 下一步

把 Muse 標籤更新說明貼回 Meta Muse。若要在畫面上篩這些新標籤，需先合併標籤篩選。
