"""Rules. Each rule is a pure function: (files, config[, source, ...]) -> list[Finding]."""

from typing import Literal, Protocol

Ref = Literal["base", "head"]


class FileSource(Protocol):
    """Reads full file text at the base or head ref; None when the file does not exist there."""

    def read(self, ref: Ref, path: str) -> str | None: ...
