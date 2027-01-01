"""Filling the patterns in schema.yml, e.g. `{parent.folder}/VIDEO/{day}/{session?}`."""

import json
import re
import unicodedata
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from wah_server.models import CatalogAsset, CatalogLinkKind

TOKEN = re.compile(r"\{([a-z0-9_]+(?:\.[a-z0-9_]+)?)(\?)?(?::(\d+))?\}")


class BlankTokenError(ValueError):
    """A pattern needs a value that isn't there."""

    def __init__(self, token: str) -> None:
        super().__init__(token)
        self.token = token


@dataclass(frozen=True)
class Subject:
    """The asset a pattern is filled for; it may not exist yet."""

    name: str | None
    home: CatalogAsset | None
    sources: list[CatalogAsset]
    fields: dict[str, Any] = field(default_factory=dict)
    used_in: list[CatalogAsset] = field(default_factory=list)
    numbers: dict[str, int] = field(default_factory=dict)  # from counters, e.g. its version
    path_name: str | None = None  # a path people made, instead of the schema's
    location: str | None = None  # where someone wants it, instead of where the schema says

    @classmethod
    def of(cls, asset: CatalogAsset) -> Subject:
        """An asset that already exists."""
        numbers = {}
        if asset.count_key is not None and asset.number is not None:
            numbers = {json.loads(asset.count_key)[0]: asset.number}
        return cls(
            name=asset.name,
            home=asset.home,
            sources=asset.linked(CatalogLinkKind.MADE_FROM),
            fields=asset.fields,
            used_in=asset.linked(CatalogLinkKind.USED_IN),
            numbers=numbers,
            path_name=asset.path_name,
        )

    @property
    def known(self) -> dict[str, Any]:
        """Its name and fields."""
        return {"name": self.name, **self.fields}

    def value(self, token: str) -> Any:
        """What a token stands for, or None."""
        if token == "today":  # noqa: S105 — a pattern token, not a password
            return date.today().isoformat()
        head, _, rest = token.partition(".")
        other = self._other(head) if rest else None
        if other is not None:
            return _of(other, rest)
        if rest == "year":
            return (self.fields.get(head) or "")[:4]
        return self.numbers.get(token, self.known.get(token))

    def _other(self, head: str) -> CatalogAsset | None:
        """The asset a token is about: `parent`, `source`, or the type of one it sits under."""
        if head == "parent":
            return self.home
        if head == "source":
            return self.sources[0] if len(self.sources) == 1 else None
        return next((home for home in homes_of(self.home) if home.type == head), None)


def homes_of(asset: CatalogAsset | None) -> Iterator[CatalogAsset]:
    """The asset, and everything it sits under, closest first."""
    while asset is not None:
        yield asset
        asset = asset.home


def _of(asset: CatalogAsset, key: str) -> Any:
    return getattr(asset, key) if key in {"name", "folder"} else asset.fields.get(key)


def tokens(pattern: str) -> list[str]:
    """Every token in a pattern."""
    return [match[1] for match in TOKEN.finditer(pattern)]


def needed_tokens(pattern: str) -> set[str]:
    """The tokens that can't be blank."""
    return {match[1] for match in TOKEN.finditer(pattern) if not match[2]}


def fill(pattern: str, value: Callable[[str], Any]) -> str:
    """The pattern with every token replaced. A blank `{token?}` leaves its folder out."""

    def replace(match: re.Match[str]) -> str:
        token, optional, digits = match.groups()
        found = value(token)
        if found in (None, ""):
            if optional:
                return ""
            raise BlankTokenError(token)
        text = str(found)
        if "/" in text and not token.endswith(".folder"):
            raise ValueError(f"'{text}' can't be used in a path because of the /")
        return text.zfill(int(digits or 0))

    return re.sub(r"/{2,}", "/", TOKEN.sub(replace, pattern)).strip("/")


def path_safe(name: str) -> str:
    """A name as it is used in codes: "Men's Retreat" becomes "Mens-Retreat"."""
    kept = re.sub(r"['\u2019]", "", unicodedata.normalize("NFC", name))
    return re.sub(r"[^\w-]+", "-", kept).strip("-")


def compare_key(text: str) -> str:
    """The way the drives compare: ignoring case and how accents are stored."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())
