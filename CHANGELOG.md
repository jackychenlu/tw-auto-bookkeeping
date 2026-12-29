# 變更紀錄

## 未發布

- 新增 `tw-book backup` 和 `tw-book restore`；`purge --all` 會一起刪除資料目錄裡的備份
- IMAP 密碼可以改從環境變數讀取（`app_password_env`）
- 新增參與開發、安全性回報與新通知格式的說明；移除 `ISSUE.md`，進度改看 GitHub issue
- 改寫 README：加上月報的畫面（虛構資料）、流程圖、環境需求與常見問題
- 新增英文版 README（`README.en.md`），兩個版本互相連結

## 1.0.0

第一個版本。

- 匯入 `.eml`、`.mbox`、貼上的文字，以及選用的 IMAP
- 三種虛構示範格式：信用卡、帳戶扣款、電子支付
- 關鍵字分類、自訂規則、記住商家，以及選用的本地 LLM
- 合併重複通知，可能重複的交給使用者決定
- 離線 HTML 月報、CSV／JSON 匯出與還原、完整刪除
