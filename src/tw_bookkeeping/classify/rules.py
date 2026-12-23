"""The rule engine, and the user's own rules.toml."""

import tomllib
from collections.abc import Sequence
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from ..models import BookError, ParsedTransaction, TxType
from ..parsers.base import normalize_merchant
from .default_rules import CATEGORIES, FEES, FIXED, INCOME, OTHER, RULES
from .llm_local import LocalModel

Rules = Sequence[tuple[str, Sequence[str]]]

RULES_FILE = """\
# 自訂分類規則，優先於內建規則。改完後對之後匯入的交易生效。

# 增加或移除類別
# [categories]
# add = ["寵物"]
# remove = ["教育"]

# [[rule]]
# category = "寵物"
# keywords = ["動物醫院", "寵物"]
"""


class _Categories(BaseModel):
    model_config = ConfigDict(extra="forbid")
    add: list[str] = []
    remove: list[str] = []


class _Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str
    keywords: list[str]


class UserRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    categories: _Categories = _Categories()
    rule: list[_Rule] = []

    @property
    def names(self) -> list[str]:
        """Every category in use, with 其他 last."""
        names = [c for c in CATEGORIES if c != OTHER and c not in self.categories.remove]
        return [*names, *(c for c in self.categories.add if c not in names and c != OTHER), OTHER]


def load_rules(path: Path) -> UserRules:
    if not path.exists():
        return UserRules()
    try:
        rules = UserRules.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except (tomllib.TOMLDecodeError, ValidationError, UnicodeDecodeError) as e:
        raise BookError(f"{path} 讀不懂：{e}") from e
    if fixed := [c for c in rules.categories.remove if c in FIXED]:
        raise BookError(f"{path}：不能移除類別 {'、'.join(fixed)}")
    if unknown := [r.category for r in rules.rule if r.category not in rules.names]:
        raise BookError(f"{path}：沒有這個類別 {'、'.join(unknown)}，請先加到 [categories] 的 add")
    return rules


def match(merchant: str, rules: Rules) -> tuple[str, str] | None:
    """The first category with a matching keyword.

    A keyword that is only part of a longer matching one does not count: ubereats is food although it contains
    uber."""
    hits = [(c, k) for c, words in rules for w in words if (k := normalize_merchant(w)) and k in merchant]
    return next(((c, k) for c, k in hits if not any(k != other and k in other for _, other in hits)), None)


class Classifier:
    def __init__(self, user: UserRules, learned: Sequence[tuple[str, str]], model: LocalModel | None = None) -> None:
        self.user = user
        self.model = model
        # the most specific merchant the user taught comes first
        self.learned = [(c, (m,)) for m, c in sorted(learned, key=lambda r: -len(r[0])) if c in user.names]
        self.defaults = [(c, words) for c, words in RULES if c in user.names]

    def classify(self, p: ParsedTransaction) -> tuple[str, str]:
        """The category and where it comes from."""
        if p.tx_type == TxType.TRANSFER_IN:
            return INCOME, "rule:入帳"
        name = p.merchant_normalized
        if hit := match(name, self.learned):
            return hit[0], "manual"
        if hit := match(name, [(r.category, r.keywords) for r in self.user.rule]):
            return hit[0], f"rule:user:{hit[1]}"
        if hit := match(name, self.defaults):
            return hit[0], f"rule:{hit[0]}:{hit[1]}"
        if p.tx_type == TxType.FEE:
            return FEES, "rule:費用"
        if self.model:
            choices = [c for c in self.user.names if c not in (INCOME, OTHER)]
            if category := self.model.classify(name, p.amount if p.currency == "TWD" else p.amount_twd, choices):
                return category, "llm_local"
        return OTHER, "default"
