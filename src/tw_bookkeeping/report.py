"""The monthly report: one HTML file that loads nothing from anywhere."""

from collections.abc import Sequence
from html import escape

from .models import Transaction, TxType, money
from .stats import Month, percent

TOP = 10

STYLE = """
:root { color-scheme: light dark; --page: #f6f6f4; --card: #ffffff; --ink: #191919; --soft: #666666;
  --line: #e4e4e1; --bar: #257de0; }
@media (prefers-color-scheme: dark) { :root { --page: #111111; --card: #191919; --ink: #efefef; --soft: #9c9c9c;
  --line: #333333; --bar: #338ced; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink); line-height: 1.6;
  font-family: system-ui, -apple-system, "PingFang TC", "Microsoft JhengHei", "Noto Sans TC", sans-serif; }
main { max-width: 60rem; margin: 0 auto; padding: 2rem 1rem 3rem; display: grid; gap: 1rem; }
h1 { font-size: 1.5rem; margin: 0; } h2 { font-size: 1.05rem; margin: 0 0 .75rem; }
section { background: var(--card); border: 1px solid var(--line); border-radius: 10px; padding: 1.25rem; min-width: 0; }
.figures { display: grid; grid-template-columns: repeat(auto-fit, minmax(10rem, 1fr)); gap: 1rem; }
.figures b { display: block; font-size: 1.6rem; font-weight: 600; line-height: 1.3; }
.figures span, .soft, th { color: var(--soft); font-size: .875rem; }
.scroll { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: .925rem; }
th { font-weight: 500; text-align: left; } th, td { padding: .4rem .5rem; border-bottom: 1px solid var(--line); }
tr:last-child td { border-bottom: 0; }
.n { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
td:first-child { min-width: 5.5em; } td:has(.track) { width: 34%; }
.track { min-width: 7rem; } @media (max-width: 30rem) { .track { min-width: 3rem; } }
.track i { display: block; height: 14px; background: var(--bar); border-radius: 0 4px 4px 0; }
svg { display: block; width: 100%; min-width: 34rem; height: auto; }
svg text { fill: var(--soft); font-size: 11px; } svg line { stroke: var(--line); }
svg path { fill: var(--bar); } svg .hit { fill: transparent; } svg g:hover path { opacity: .7; }
svg text.top { fill: var(--ink); }
summary { cursor: pointer; } ul { margin: 0; padding-left: 1.2rem; }
@media print { body { background: none; } section { break-inside: avoid; } }
"""


def _table(heads: Sequence[tuple[str, bool]], rows: Sequence[Sequence[str]]) -> str:
    """Cells are ready-made HTML; the flag marks a column of numbers."""
    head = "".join(f'<th class="n">{h}</th>' if n else f"<th>{h}</th>" for h, n in heads)
    body = "".join(
        "<tr>"
        + "".join(f'<td class="n">{c}</td>' if n else f"<td>{c}</td>" for c, (_, n) in zip(r, heads, strict=True))
        + "</tr>"
        for r in rows
    )
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def _bar(cents: int, most: int) -> str:
    width = max(0, cents) * 1000 // most / 10 if most > 0 else 0
    return f'<div class="track"><i style="width:{width}%"></i></div>'


def _change(now: int, before: int) -> str:
    diff = now - before
    sign = "+" if diff > 0 else ""
    share = f"（{sign}{diff * 100 // before if diff >= 0 else -(-diff * 100 // before)}%）" if before > 0 else ""
    return f"{sign}{money(diff)}{share}" if diff else "持平"


def _categories(now: Month, before: Month | None) -> str:
    most = max((c for _, c in now.categories), default=0)
    earlier = dict(before.categories) if before else {}
    names = [n for n, _ in now.categories] + [n for n in earlier if n not in dict(now.categories)]
    current = dict(now.categories)
    rows = [
        [
            escape(n),
            _bar(current.get(n, 0), most),
            money(current.get(n, 0)),
            percent(current.get(n, 0), now.spent),
            _change(current.get(n, 0), earlier.get(n, 0)) if before else "—",
        ]
        for n in names
    ]
    heads = [("類別", False), ("", False), ("金額", True), ("佔比", True), ("和上月比", True)]
    note = "" if before else '<p class="soft">上個月沒有資料，無法比較。</p>'
    return _table(heads, rows) + note


def _step(most: int) -> int:
    """A round distance, in cents, between at most four grid lines."""
    size = 100
    while True:
        for factor in (1, 2, 5):
            if size * factor * 4 >= most:
                return size * factor
        size *= 10


def _days(m: Month) -> str:
    """One column a day. A day with more refunds than spending has no column; the table shows the figure."""
    left, top, height, slot = 64, 22, 170, 21
    most = max(m.days)
    if most <= 0:
        return '<p class="soft">這個月沒有支出。</p>'
    step = _step(most)
    lines = range(0, (most + step - 1) // step * step + 1, step)
    ceiling = lines[-1]
    right = left + slot * len(m.days)
    bottom = top + height
    out = [f'<svg viewBox="0 0 {right + 8} {bottom + 24}" role="img" aria-label="每日支出長條圖">']
    for value in lines:
        y = bottom - height * value // ceiling
        out.append(f'<line x1="{left}" x2="{right}" y1="{y}" y2="{y}"/>')
        out.append(f'<text x="{left - 8}" y="{y + 4}" text-anchor="end">{value // 100:,}</text>')
    peak = m.days.index(most)
    for i, cents in enumerate(m.days):
        x, day = left + slot * i + 3, i + 1
        out.append(f"<g><title>{int(m.month[5:])} 月 {day} 日：{money(cents)}</title>")
        out.append(f'<rect class="hit" x="{x - 3}" y="{top}" width="{slot}" height="{height}"/>')
        if cents > 0:
            h = max(2, height * cents // ceiling)
            r = min(4, h)
            out.append(f'<path d="M{x} {bottom}v{r - h}q0 -{r} {r} -{r}h{15 - 2 * r}q{r} 0 {r} {r}v{h - r}z"/>')
            if i == peak:
                anchor = "start" if i < 3 else "end" if i > len(m.days) - 4 else "middle"
                at = x + {"start": 0, "middle": 7, "end": 15}[anchor]
                out.append(
                    f'<text class="top" x="{at}" y="{bottom - h - 6}" text-anchor="{anchor}">{money(cents)}</text>'
                )
        out.append("</g>")
        if day == 1 or day % 5 == 0:
            out.append(f'<text x="{x + 7}" y="{bottom + 17}" text-anchor="middle">{day}</text>')
    out.append("</svg>")
    figures = _table(
        [("日期", False), ("支出", True)],
        [[f"{int(m.month[5:])} 月 {d} 日", money(c)] for d, c in enumerate(m.days, 1) if c],
    )
    return (
        f'<div class="scroll">{"".join(out)}</div>'
        f'<details><summary class="soft">看每日數字</summary>{figures}</details>'
    )


def _merchants(m: Month) -> str:
    top = m.merchants[:TOP]
    if not top:
        return '<p class="soft">這個月沒有支出。</p>'
    rows = [[escape(name), _bar(c, top[0][1]), str(times), money(c)] for name, c, times in top]
    return _table([("商家", False), ("", False), ("筆數", True), ("金額", True)], rows)


def _details(rows: Sequence[Transaction]) -> str:
    def name(t: Transaction) -> str:
        return escape(t.merchant_raw) + (" <span class=soft>退款</span>" if t.tx_type == TxType.REFUND else "")

    def amount(t: Transaction) -> str:
        shown = -t.amount_cents if t.tx_type == TxType.TRANSFER_IN else t.amount_cents
        converted = "" if t.currency == "TWD" or t.twd is None else f"（{money(t.twd)}）"
        return money(shown, t.currency) + converted

    lines = [[f"{t.occurred_at:%m/%d}", name(t), escape(t.category), t.last4, amount(t)] for t in rows]
    heads = [("日期", False), ("商家", False), ("類別", False), ("末四碼", False), ("金額", True)]
    return f"<details><summary>全部 {len(rows)} 筆</summary>{_table(heads, lines)}</details>"


def render(now: Month, before: Month | None, rows: Sequence[Transaction], waiting: int) -> str:
    notes = []
    if waiting:
        notes.append(f"有 {waiting} 筆待確認，還沒算進這份月報；執行 tw-book review 處理。")
    if now.internal:
        notes.append(f"帳務互轉（例如繳信用卡費）{money(now.internal)} 沒有算進支出，避免和刷卡重複計算。")
    if now.foreign:
        amounts = "、".join(money(c, currency) for currency, c in now.foreign.items())
        notes.append(f"外幣交易沒有台幣金額，沒有算進總額：{amounts}。")
    listed = (
        f"<section><h2>注意</h2><ul>{''.join(f'<li>{escape(n)}</li>' for n in notes)}</ul></section>" if notes else ""
    )
    title = f"{now.month[:4]} 年 {int(now.month[5:])} 月月報"
    figures = "".join(
        f"<div><span>{label}</span><b>{money(value)}</b></div>"
        for label, value in (("總支出", now.spent), ("總收入", now.income), ("淨額", now.net))
    )
    return f"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>{title}</title>
<style>{STYLE}</style>
</head>
<body><main>
<h1>{title}</h1>
<section class="figures">{figures}</section>
{listed}
<section><h2>類別</h2>{_categories(now, before)}</section>
<section><h2>每日支出（元）</h2>{_days(now)}</section>
<section><h2>商家前 {TOP} 名</h2>{_merchants(now)}</section>
<section><h2>明細</h2>{_details(rows)}</section>
</main></body>
</html>
"""
