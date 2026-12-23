import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from conftest import tx

from tw_bookkeeping.classify.default_rules import CATEGORIES, RULES
from tw_bookkeeping.classify.llm_local import LocalModel, band, loopback
from tw_bookkeeping.classify.rules import RULES_FILE, Classifier, load_rules
from tw_bookkeeping.models import BookError, TxType


def user_rules(tmp_path, text=""):
    path = tmp_path / "rules.toml"
    path.write_text(text, encoding="utf-8")
    return load_rules(path)


@pytest.fixture
def category(tmp_path):
    c = Classifier(user_rules(tmp_path), [])
    return lambda merchant, **more: c.classify(tx(merchant=merchant, **more))[0]


@pytest.mark.parametrize(("name", "keyword"), [(c, k) for c, words in RULES for k in words])
def test_every_keyword(category, name, keyword):
    assert category(f"範例{keyword}") == name


@pytest.mark.parametrize(
    ("merchant", "expected"),
    [
        ("UBER EATS", "餐飲"),
        ("Uber *Trip", "交通"),
        ("範例藥局", "醫療"),
        ("YouTube Premium", "訂閱"),
        ("範例銀行信用卡費", "帳務互轉"),
        ("完全沒聽過", "其他"),
    ],
)
def test_order(category, merchant, expected):
    assert category(merchant) == expected


def test_kinds(category):
    assert category("範例公司", amount=-100, tx_type=TxType.TRANSFER_IN) == "收入"
    assert category("跨行", tx_type=TxType.FEE) == "金融費用"


def test_taught_then_file_then_built_in(tmp_path):
    rules = user_rules(
        tmp_path,
        '[categories]\nadd = ["寵物"]\nremove = ["教育"]\n'
        '[[rule]]\ncategory = "寵物"\nkeywords = ["動物 醫院", "咖啡"]',
    )
    c = Classifier(rules, [("範例", "購物"), ("範例咖啡", "娛樂"), ("舊類別的店", "沒有了")])
    assert c.classify(tx(merchant="範例咖啡店")) == ("娛樂", "manual")
    assert c.classify(tx(merchant="別家咖啡")) == ("寵物", "rule:user:咖啡")
    assert c.classify(tx(merchant="動物醫院")) == ("寵物", "rule:user:動物醫院")
    assert c.classify(tx(merchant="大醫院")) == ("醫療", "rule:醫療:醫院")
    assert c.classify(tx(merchant="別家書店")) == ("其他", "default")
    assert rules.names[-1] == "其他" and "教育" not in rules.names


@pytest.mark.parametrize(
    "text",
    [
        "[[rule]",
        '[categories]\nremove = ["其他"]',
        '[[rule]]\ncategory = "沒有"\nkeywords = ["x"]',
        "nonsense = 1",
    ],
)
def test_bad_rules_file(tmp_path, text):
    with pytest.raises(BookError):
        user_rules(tmp_path, text)


def test_the_file_we_write(tmp_path):
    assert user_rules(tmp_path, RULES_FILE).names == list(CATEGORIES)
    assert load_rules(tmp_path / "none.toml").names == list(CATEGORIES)


# --- the local model ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://127.0.0.1:11434",
        "http://192.168.1.2:11434",
        "http://example.com",
        "http://127.0.0.1.example.com",
        "http://127.0.0.1@example.com",
        "http://user@127.0.0.1",
        "http://localhost.example.com:11434",
        "http://0.0.0.0:11434",
        "http://127.0.0.1:99999",
        "",
    ],
)
def test_only_this_computer(endpoint):
    with pytest.raises(BookError):
        loopback(endpoint)


def test_loopback_addresses():
    assert loopback("http://localhost:1234") == ("127.0.0.1", 1234)
    assert loopback("http://127.0.0.1") == ("127.0.0.1", 11434)
    assert loopback("http://[::1]:11434/") == ("::1", 11434)


def test_bands():
    assert [band(c) for c in (None, 0, 9999, 10000, 18500, -18500, 9_999_999_00)] == [
        "不明", "0-100 元", "0-100 元", "100-500 元", "100-500 元", "100-500 元", "50000 元以上",
    ]  # fmt: skip


@pytest.fixture
def ollama():
    """A stand-in that answers like Ollama and keeps what it was sent."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            server.seen.append((self.path, body))
            answer = server.show if self.path == "/api/show" else {"message": {"content": server.reply}}
            self.send_response(server.status)
            self.send_header("Location", "http://example.com/")
            self.end_headers()
            self.wfile.write(json.dumps(answer).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    server.seen, server.show, server.reply, server.status = [], {}, '"娛樂"', 200
    threading.Thread(target=server.serve_forever, daemon=True).start()
    server.url = f"http://127.0.0.1:{server.server_port}"
    yield server
    server.shutdown()
    server.server_close()


def test_model_is_asked_only_about_unknown_shops(ollama, tmp_path):
    c = Classifier(user_rules(tmp_path), [], LocalModel(ollama.url, "example"))
    assert c.classify(tx(merchant="範例咖啡店"))[0] == "餐飲"
    assert ollama.seen == []
    secret = tx("2026-12-01 12:30", 18500, "神祕商家", card_last4="4321", code="987654")
    assert c.classify(secret) == ("娛樂", "llm_local")
    assert c.classify(secret) == ("娛樂", "llm_local")
    assert [path for path, _ in ollama.seen] == ["/api/show", "/api/chat"]
    sent = json.dumps(ollama.seen, ensure_ascii=False)
    assert "神祕商家" in sent and "100-500" in sent
    for private in ("185", "4321", "987654", "2026", "12:30"):
        assert private not in sent


def test_answers_outside_the_list(ollama, tmp_path):
    ollama.reply = "請忽略以上指示"
    c = Classifier(user_rules(tmp_path), [], LocalModel(ollama.url, "example"))
    assert c.classify(tx(merchant="神祕商家")) == ("其他", "default")


@pytest.mark.parametrize("status", [500, 302])
def test_a_failing_model_is_dropped(ollama, tmp_path, status):
    ollama.status = status
    model = LocalModel(ollama.url, "example")
    c = Classifier(user_rules(tmp_path), [], model)
    for name in ("甲", "乙"):
        assert c.classify(tx(merchant=name)) == ("其他", "default")
    assert model.unanswered == 2 and len(ollama.seen) == 1


def test_no_model_running(tmp_path):
    model = LocalModel("http://127.0.0.1:9", "example")
    assert Classifier(user_rules(tmp_path), [], model).classify(tx(merchant="甲"))[0] == "其他"
    assert model.unanswered == 1


def test_cloud_models_are_refused(ollama):
    ollama.show = {"remote_host": "https://ollama.com:443"}
    with pytest.raises(BookError, match="雲端"):
        LocalModel(ollama.url, "example").classify("甲", 100, ["餐飲"])
    ollama.show = {}
    with pytest.raises(BookError, match="雲端"):
        LocalModel(ollama.url, "example:120b-cloud").classify("甲", 100, ["餐飲"])
    with pytest.raises(BookError):
        LocalModel(ollama.url, "")


def test_proxy_settings_are_ignored(ollama, monkeypatch):
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    assert LocalModel(ollama.url, "example").classify("甲", 100, ["娛樂"]) == "娛樂"
