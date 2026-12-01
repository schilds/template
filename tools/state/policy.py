"""Declarative policy: authority, budgets, lifecycle rules and history checks."""
from pathlib import PurePosixPath
import re
import subprocess

import record_formats as rf


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE)


def pattern(value):
    if not isinstance(value, str) or not value:
        raise ValueError("path pattern must be nonempty")
    raw = value[:-3] if value.endswith("/**") else value
    path = PurePosixPath(raw)
    if (path.is_absolute() or path.as_posix() != raw or raw == "." or
            any(part in (".", "..", ".git") for part in path.parts) or
            any(c in raw for c in "*?[]\\\r\n\t\x00:#! ")):
        raise ValueError("invalid path pattern: " + value)
    return value


def patterns(values):
    if not isinstance(values, list):
        raise ValueError("expected path pattern array")
    for value in values:
        pattern(value)
    if len(values) != len(set(values)):
        raise ValueError("duplicate path pattern")
    return values


def matches(path, rules):
    return any(path.startswith(rule[:-2]) if rule.endswith("/**") else path == rule for rule in rules)


def read(root, name):
    folder = root / "policy"
    file = folder / (name + ".json")
    if folder.is_symlink() or file.is_symlink() or not file.is_file():
        raise ValueError("missing or unsafe policy: " + name)
    return rf.parse_json(file.read_text(encoding="utf-8"))


def load(root):
    a, b, l = (read(root, name) for name in ("authority", "budgets", "lifecycle"))
    rf.keys(a, ["owner", "gated_paths"])
    if not isinstance(a["owner"], str) or not re.fullmatch(r"@[A-Za-z0-9-]+(?:/[A-Za-z0-9_-]+)?", a["owner"]):
        raise ValueError("invalid CODEOWNERS owner")
    patterns(a["gated_paths"])
    rf.keys(b, ["bootstrap_words", "index_words", "stale_days", "max_commit_files", "max_commit_lines"])
    if any(type(v) is not int or v <= 0 for v in b.values()) or b["index_words"] > b["bootstrap_words"]:
        raise ValueError("invalid budgets")
    rf.keys(l, ["append_only", "no_delete", "immutable", "transitions", "grow_only"])
    patterns(l["append_only"])
    patterns(l["no_delete"])
    for group in ("immutable", "transitions", "grow_only"):
        if not isinstance(l[group], list):
            raise ValueError("invalid lifecycle rules")
    for rule in l["immutable"]:
        rf.keys(rule, ["paths", "metadata"])
        patterns(rule["paths"])
        if not isinstance(rule["metadata"], dict) or not rule["metadata"]:
            raise ValueError("immutable rule requires metadata predicates")
    for rule in l["transitions"]:
        rf.keys(rule, ["paths", "field", "allowed"])
        patterns(rule["paths"])
        if not rf.text(rule["field"]) or not isinstance(rule["allowed"], dict) or not rule["allowed"]:
            raise ValueError("invalid transition rule")
        for values in rule["allowed"].values():
            if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                raise ValueError("transition destinations must be strings")
    for rule in l["grow_only"]:
        rf.keys(rule, ["paths", "field"])
        patterns(rule["paths"])
        if not rf.text(rule["field"]):
            raise ValueError("invalid grow-only rule")
    return dict(authority=a, budgets=b, lifecycle=l)


def render_owners(authority):
    return ("# Generated from policy/authority.json; do not edit.\n" +
            "".join("/" + (p[:-2] if p.endswith("/**") else p) + " " + authority["owner"] + "\n"
                    for p in authority["gated_paths"]))


def owners_check(root, authority, write=False):
    path = root / ".github/CODEOWNERS"
    if path.is_symlink() or path.parent.is_symlink():
        return ["unsafe CODEOWNERS"]
    expected = render_owners(authority)
    if write:
        path.parent.mkdir(exist_ok=True)
        path.write_text(expected, encoding="utf-8")
        return []
    return [] if path.is_file() and path.read_text(encoding="utf-8") == expected else ["CODEOWNERS differs; run policy --write"]


def changes(root, base):
    """Every touched path, including changes later reverted. Linear PRs only."""
    ancestor = git(root, "merge-base", base, "HEAD").decode().strip()
    commits = git(root, "rev-list", "--reverse", ancestor + "..HEAD").decode().splitlines()
    for commit in commits:
        parents = git(root, "rev-list", "--parents", "-n", "1", commit).decode().split()[1:]
        if len(parents) != 1:
            raise ValueError("merge/root commit in change range; rebase onto base")
        parent = parents[0]
        raw = git(root, "diff", "--no-renames", "--no-ext-diff", "--no-textconv",
                  "--name-status", "-z", parent, commit).decode().split("\0")
        entries = list(zip(raw[0::2], raw[1::2]))
        # NUL format handles filenames containing whitespace and newlines.
        stats = git(root, "diff", "--no-renames", "--no-ext-diff", "--no-textconv",
                    "--numstat", "-z", parent, commit).decode().split("\0")
        lines = sum(int(n) for row in stats if row for n in row.split("\t", 2)[:2] if n.isdigit())
        yield commit, parent, entries, lines


def history_errors(root, base, policy):
    errors = []
    limits, life = policy["budgets"], policy["lifecycle"]
    try:
        for commit, parent, entries, lines in changes(root, base):
            for status, path in entries:
                prefix = f"{commit[:12]}: "
                if matches(path, life["append_only"]) and status != "A":
                    errors.append(prefix + "evidence is append-only: " + path)
                if matches(path, life["no_delete"]) and status == "D":
                    errors.append(prefix + "record deletion forbidden: " + path)
                if status == "A" or not path.endswith(".md"):
                    continue
                for rule in life["immutable"]:
                    if matches(path, rule["paths"]):
                        old, _ = rf.metadata(git(root, "show", f"{parent}:{path}").decode())
                        if all(old.get(k) == v for k, v in rule["metadata"].items()):
                            errors.append(prefix + "accepted decision is immutable: " + path)
                if status == "D":
                    continue
                for rule in life["transitions"]:
                    if matches(path, rule["paths"]):
                        old, _ = rf.metadata(git(root, "show", f"{parent}:{path}").decode())
                        new, _ = rf.metadata(git(root, "show", f"{commit}:{path}").decode())
                        before, after = old.get(rule["field"]), new.get(rule["field"])
                        if after not in rule["allowed"].get(before, []):
                            errors.append(prefix + f"forbidden lifecycle transition {before!r} -> {after!r}: " + path)
                for rule in life["grow_only"]:
                    if matches(path, rule["paths"]):
                        old, _ = rf.metadata(git(root, "show", f"{parent}:{path}").decode())
                        new, _ = rf.metadata(git(root, "show", f"{commit}:{path}").decode())
                        before, after = old.get(rule["field"], []), new.get(rule["field"], [])
                        if (not isinstance(before, list) or not isinstance(after, list)
                                or any(v not in after for v in before)):
                            errors.append(prefix + f"{rule['field']} entries may only be added: " + path)
            if len(entries) > limits["max_commit_files"] or lines > limits["max_commit_lines"]:
                errors.append(f"{commit[:12]}: change budget exceeded ({len(entries)} files, {lines} lines)")
    except (ValueError, OSError, UnicodeError, TypeError, subprocess.CalledProcessError) as e:
        errors.append(f"cannot inspect history: {e}")
    return errors
