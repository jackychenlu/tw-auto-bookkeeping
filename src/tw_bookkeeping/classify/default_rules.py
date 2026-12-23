"""The categories and keywords everyone starts with. Shop names are only keywords; nobody here is a partner."""

INCOME = "收入"
FEES = "金融費用"
OTHER = "其他"
# moving your own money: paying the card bill would count every card purchase a second time
INTERNAL = "帳務互轉"

CATEGORIES = (
    "餐飲", "交通", "購物", "訂閱", "醫療", "居家", "娛樂", "教育", "人情/禮金", FEES, INCOME, INTERNAL, OTHER,
)  # fmt: skip
FIXED = (FEES, INCOME, INTERNAL, OTHER)

# the first category that has a matching keyword wins
RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    (INTERNAL, ("信用卡費", "信用卡款", "信用卡帳單", "卡費", "電子支付儲值", "帳戶儲值")),
    ("醫療", ("醫院", "診所", "藥局", "牙醫", "眼科", "健保", "掛號")),
    ("訂閱", ("netflix", "spotify", "youtube premium", "icloud", "google one", "訂閱", "月費方案")),
    ("交通", (
        "加油站", "中油", "台塑石油", "停車場", "悠遊卡", "一卡通", "高鐵", "台鐵", "臺鐵", "捷運", "計程車", "uber",
        "租車", "etag",
    )),
    ("餐飲", (
        "餐廳", "咖啡", "早餐", "便當", "飲料", "手搖", "超商", "便利商店", "7-eleven", "全家", "萊爾富", "ok超商",
        "foodpanda", "ubereats", "麵店", "小吃", "烘焙", "麵包",
    )),
    ("居家", (
        "台電", "台水", "電費", "水費", "瓦斯", "電信", "中華電信", "台灣大哥大", "遠傳", "房租", "管理費", "網路費",
    )),
    ("購物", (
        "百貨", "商城", "momo", "pchome", "蝦皮", "shopee", "屈臣氏", "康是美", "全聯", "家樂福", "好市多", "costco",
        "藥妝",
    )),
    ("娛樂", ("電影", "影城", "steam", "遊戲", "ktv", "演唱會", "展覽", "門票")),
    ("教育", ("書店", "課程", "補習", "學費", "udemy", "coursera")),
    ("人情/禮金", ("紅包", "禮金", "捐款", "公益")),
    (FEES, ("手續費", "利息", "年費", "匯費")),
)  # fmt: skip
