"""The data folder and config.toml."""

import os
import re
import tomllib
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from .models import BookError

DEFAULT_DIR = Path.home() / ".tw-auto-bookkeeping"

CONFIG_FILE = """\
# 這個檔案可能含有信箱的應用程式密碼，權限必須是 0600（只有自己能讀）

[general]
# 主旨含這些字的信才處理；.mbox 和 IMAP 裡的其他信會直接略過
subject_keywords = ["消費通知", "交易通知", "交易完成", "扣款通知", "請款通知", "退款通知"]
# true：每筆交易多存一段遮罩後的通知內容，方便日後核對
store_masked_raw = false

[classify]
# 用這台電腦上的 Ollama 猜規則認不得的商家。只能是本機位址
llm_local_enabled = false
llm_local_endpoint = "http://127.0.0.1:11434"
llm_local_model = ""

[imap]
# 從信箱抓通知信，只讀不改。請用「應用程式密碼」，不要用主密碼
enabled = false
confirmed = false
host = ""
username = ""
app_password = ""
# 或者把密碼放在環境變數，這裡只寫變數的名稱，例如 "TW_BOOK_IMAP_PASSWORD"。兩個只能填一個
app_password_env = ""
"""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class General(_Section):
    subject_keywords: list[str] = ["消費通知", "交易通知", "交易完成", "扣款通知", "請款通知", "退款通知"]
    store_masked_raw: bool = False


class Classify(_Section):
    llm_local_enabled: bool = False
    llm_local_endpoint: str = "http://127.0.0.1:11434"
    llm_local_model: str = ""


class Imap(_Section):
    enabled: bool = False
    confirmed: bool = False
    host: str = ""
    username: str = ""
    app_password: str = ""
    app_password_env: str = ""

    def password(self) -> str:
        """From the file or from the environment. Messages never repeat a value: it may be the password itself."""
        if self.app_password and self.app_password_env:
            raise BookError("config.toml 的 app_password 和 app_password_env 只能填一個")
        if not self.app_password_env:
            return self.app_password
        if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", self.app_password_env):
            raise BookError("app_password_env 要填環境變數的名稱（大寫英文、數字和底線），不是密碼本身")
        value = os.environ.get(self.app_password_env, "").strip()
        if not value:
            raise BookError(f"環境變數 {self.app_password_env} 沒有設定，讀不到信箱密碼")
        return value


class Config(_Section):
    general: General = General()
    classify: Classify = Classify()
    imap: Imap = Imap()


class DataDir:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.config = path / "config.toml"
        self.db = path / "bookkeeping.db"
        self.rules = path / "rules.toml"
        self.backups = path / "backups"
        self.part = path / "bookkeeping.db.part"

    @property
    def files(self) -> list[Path]:
        """Everything this program writes here."""
        beside = (Path(f"{db}{s}") for db in (self.db, self.part) for s in ("-journal", "-wal", "-shm"))
        backups = sorted(self.backups.glob("bookkeeping-*.db*"))
        return [self.config, self.rules, self.db, self.part, *beside, *backups]


def write_private(path: Path, text: str) -> None:
    """Creates a file only its owner can read. Raises FileExistsError rather than overwrite."""
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as f:
        f.write(text)


def load_config(data: DataDir) -> Config:
    if not data.config.exists():
        return Config()
    try:
        return Config.model_validate(tomllib.loads(data.config.read_text(encoding="utf-8")))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise BookError(f"{data.config} 讀不懂：{e}") from e
    except ValidationError as e:
        # only names the settings: the values may include the password
        where = "、".join(".".join(map(str, x["loc"])) for x in e.errors())
        raise BookError(f"{data.config} 的設定不正確：{where}") from None


def too_open(path: Path) -> bool:
    """Whether other users of this computer can read the file. Windows has no such bits."""
    return os.name == "posix" and bool(path.stat().st_mode & 0o077)


def remember_confirmation(data: DataDir) -> None:
    """Sets confirmed = true under [imap] and leaves the rest of the file as the user wrote it."""
    text = data.config.read_text(encoding="utf-8")
    head, section, rest = text.partition("[imap]")
    rest = re.sub(r"(?m)^\s*confirmed\s*=.*\n?", "", rest)
    data.config.write_text(f"{head}{section}\nconfirmed = true\n{rest.lstrip()}", encoding="utf-8")
