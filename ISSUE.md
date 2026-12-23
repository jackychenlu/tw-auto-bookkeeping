# 實作進度：tw-auto-bookkeeping v1.0

依 [SPEC.md](https://github.com/jackychenlu/tw-auto-bookkeeping/blob/main/SPEC.md) 的里程碑實作。

- [x] v0.1 — 遮罩、儲存、虛構格式、規則分類、去重、匯出
- [x] v0.2 — `.mbox`、待確認與 review、記住商家、月報
- [x] v0.3 — 授權和請款合併、可能重複提示、退款沖銷、本地 LLM
- [x] v1.0 — IMAP、purge、貢獻指南、`pipx install`

還沒驗證或還沒做的：

- **沒有任何真實銀行的格式**，需要有人提供虛構化的範例
- IMAP 用模擬的伺服器測試，還沒連過真實信箱
- PyPI 還沒上架

實作時修正的規格寫在 SPEC 第 0 節。

本地 LLM 用 Ollama 的 `qwen2.5:7b` 實測過：10 個虛構商家有 8 個符合預期，另外兩個歸在相近的類別；看不懂的名稱和夾帶指示的名稱都歸「其他」。
