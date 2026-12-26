"""Validation shared by the HTTP, CLI and service boundaries."""
from dataclasses import dataclass, field
import hashlib
import json
import re


class Problem(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def checked(obj, fields):
    if not isinstance(obj, dict) or obj.keys() - set(fields.split()):
        raise Problem("请求字段无效。请检查接口约定。")
    return obj


def name(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", value):
        raise Problem("标识需以英文字母或数字开头，可含 . _ -，最多 64 字符。")
    return value


def integer(value, low=0, high=2**31 - 1):
    if type(value) is not int or not low <= value <= high:
        raise Problem(f"请输入 {low} 至 {high} 的整数。")
    return value


def text(value, limit):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", value)):
        raise Problem(f"文本不能为空，不能含非法字符，最多 {limit} 字符。")
    return value


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Actor:
    tenant: str
    name: str
    role: str
    token_hash: str = field(repr=False)

    def require_admin(self):
        if self.role != "admin":
            raise Problem("需要知识库管理员权限。", 403)


@dataclass(frozen=True)
class Document:
    key: str
    title: str
    text: str
    collection: str
    readers: tuple[str, ...]
    expected: int

    @classmethod
    def parse(cls, obj):
        checked(obj, "key title text collection readers expected_version")
        readers = obj.get("readers")
        if not isinstance(readers, list) or not 1 <= len(readers) <= 32:
            raise Problem("请显式指定 1 至 32 位读者，或使用 * 对租户内所有人开放。")
        if readers != ["*"]:
            for reader in readers:
                name(reader)
        return cls(name(obj.get("key")), text(obj.get("title"), 140).strip(),
                   text(obj.get("text"), 100_000), name(obj.get("collection", "general")),
                   tuple(sorted(set(readers))), integer(obj.get("expected_version")))

    def fingerprint(self):
        return digest(json.dumps([self.title, self.text, self.collection, self.readers], ensure_ascii=False))
