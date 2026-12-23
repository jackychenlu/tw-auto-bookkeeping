# 參與開發

**真實的通知不能進 repo，也不要貼到 issue 或 PR。** 金額、卡號、姓名、商家、日期都要換成自己編的。

需要 Python 3.12 以上和 [uv](https://docs.astral.sh/uv/)。

```bash
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy
uv run pytest
```

測試全部離線。

## 新增銀行或支付的格式

最需要幫忙的就是這個。步驟和虛構化檢查清單在 [docs/adding-a-parser.md](docs/adding-a-parser.md)。不會寫程式也可以用「新的通知格式」範本，提供虛構化之後的內容。

## 隱私是硬性要求

[SPEC.md](SPEC.md) 第 9 節不能放寬：資料不離開這台電腦、信件原文不保存、錯誤訊息和待確認的片段都要先遮罩、沒有遙測。

## 送 PR

- 先開 issue 談一下比較大的改動，免得白做。
- 一個 PR 做一件事，行為有變就要有測試。
- 和 [SPEC.md](SPEC.md) 不同時，兩邊一起改。
- 使用者看得到的改動，在 [CHANGELOG.md](CHANGELOG.md) 的「未發布」加一行。
- 說明文件用繁體中文，程式碼註解用英文。

## 更新相依套件

開發工具的版本鎖在 `uv.lock`，GitHub Actions 鎖在 commit SHA。Dependabot 每週檢查一次，發布未滿 7 天的版本會先等等。

安全性問題請看 [SECURITY.md](SECURITY.md)。
