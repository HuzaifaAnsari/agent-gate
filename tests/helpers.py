"""Tiny builders for unified-diff text used across rule tests."""


def new_file(path: str, lines: list[str]) -> str:
    body = "".join(f"+{line}\n" for line in lines)
    return f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n@@ -0,0 +1,{len(lines)} @@\n{body}"


def deleted_file(path: str, lines: list[str]) -> str:
    body = "".join(f"-{line}\n" for line in lines)
    return f"diff --git a/{path} b/{path}\ndeleted file mode 100644\n--- a/{path}\n+++ /dev/null\n@@ -1,{len(lines)} +0,0 @@\n{body}"


def modified(path: str, removed: list[str], added: list[str], start: int = 1, context: list[str] | None = None) -> str:
    ctx = context or []
    body = "".join(f" {c}\n" for c in ctx) + "".join(f"-{r}\n" for r in removed) + "".join(f"+{a}\n" for a in added)
    old_n, new_n = len(ctx) + len(removed), len(ctx) + len(added)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -{start},{old_n} +{start},{new_n} @@\n{body}"


class FakeSource:
    def __init__(self, base: dict[str, str] | None = None, head: dict[str, str] | None = None):
        self.files = {"base": base or {}, "head": head or {}}

    def read(self, ref: str, path: str) -> str | None:
        return self.files[ref].get(path)
