#!/usr/bin/env python3
"""Repository-state checks. Standard library only."""
import argparse
import datetime as dt
import hashlib
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

import record_formats
import policy

ROOT = Path(__file__).resolve().parents[2]
INDEX = "docs/INDEX.md"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.PIPE)


metadata = record_formats.metadata


def date(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError("expected ISO date")
    return dt.date.fromisoformat(value)


def safe_path(root, name):
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name or ":" in name or "\n" in name:
        raise ValueError("invalid dependency path")
    p = PurePosixPath(name)
    if p.is_absolute() or ".." in p.parts or ".git" in p.parts or p.as_posix() != name or name in (".", INDEX):
        raise ValueError("invalid dependency path: " + name)
    local = root / name
    if not local.resolve().is_relative_to(root.resolve()) or any(x.is_symlink() for x in [local, *local.parents] if x != root and x.is_relative_to(root)):
        raise ValueError("symlink dependency: " + name)
    return local


def pin_changed(root, pin):
    if not isinstance(pin, dict) or set(pin) != {"path", "rev"}:
        raise ValueError("pin needs path and rev")
    path, rev = pin["path"], pin["rev"]
    local = safe_path(root, path)
    if not isinstance(rev, str):
        raise ValueError("invalid pin revision")
    if re.fullmatch(r"sha256:[0-9a-f]{64}", rev):
        expected = rev[7:]
    elif re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", rev):
        try:
            if git(root, "cat-file", "-t", rev).strip() != b"commit":
                raise ValueError("Git pin is not a commit")
            expected = hashlib.sha256(git(root, "show", f"{rev}:{path}")).hexdigest()
        except subprocess.CalledProcessError as e:
            raise ValueError("unreadable historical pin: " + path) from e
    else:
        raise ValueError("invalid pin revision: " + rev)
    return not local.is_file() or hashlib.sha256(local.read_bytes()).hexdigest() != expected


def load(root, definitions=None):
    records, errors, suspect = {}, [], {}
    try:
        if definitions is None:
            definitions = record_formats.load_definitions(root)
        discovered = list(record_formats.discover(root, definitions))
    except (ValueError, OSError, TypeError, KeyError) as e:
        return records, suspect, set(), [f"formats: {e}"]
    for file, names in discovered:
        path = file.relative_to(root).as_posix()
        try:
            safe_path(root, path)
            d, body = metadata(file.read_text(encoding="utf-8"))
            name = record_formats.select_format(definitions, names, d)
            definition = definitions[name]
            title = record_formats.validate_record(definition, d, body)
            kind = definition["kind"]
            ident = d["id"]
            if ident in records:
                raise ValueError("duplicate ID: " + ident)
            changed = []
            if kind == "claim":
                # Dependencies and support are both pinned, so a changed file in either marks the claim suspect.
                pins = [dict(path=p["path"], rev=p["rev"]) for p in d["depends_on"] + d["support"]]
                changed = [p["path"] for p in pins if pin_changed(root, p)]
                if d["status"] == "supported" and not any(s["rank"] <= 3 for s in d["support"]):
                    raise ValueError("supported claim needs support of rank 1-3 "
                                     "(observation, mechanical check or accountable human)")
            # Keep role-specific semantic requirements explicit; changing the shape
            # of a semantic role may also require a migration of its behaviour.
            records[ident] = dict(d, title=title, kind=kind, path=path, record_format=name)
            if changed:
                suspect[ident] = sorted(set(changed))
        except (ValueError, OSError, KeyError, TypeError) as e:
            errors.append(f"{path}: {e}")

    retired = set()
    def link(source, target, kind):
        if not isinstance(target, str) or target == source or target not in records or records[target]["kind"] != kind:
            errors.append(f"{source}: invalid {kind} link {target!r}")
            return False
        return True

    edges = {}
    for ident, d in records.items():
        if d["kind"] == "decision":
            for target in d["premises"]:
                link(ident, target, "claim")
            target = d["supersedes"]
            if target is not None and link(ident, target, "decision"):
                if target in retired:
                    errors.append(f"{ident}: multiple successors for {target}")
                retired.add(target)
                edges[target] = ident
        elif d["kind"] == "spec" and d["status"] == "superseded":
            if link(ident, d["successor"], "spec"):
                edges[ident] = d["successor"]
        elif d["kind"] == "claim":
            for target in d["dissent"]:
                link(ident, target, "claim")
            if d["status"] == "superseded" and link(ident, d["successor"], "claim"):
                edges[ident] = d["successor"]
        elif d["kind"] == "work" and d.get("brief") is not None:
            target = d["brief"]
            if target == ident or target not in records or records[target]["record_format"] != "brief":
                errors.append(f"{ident}: invalid brief link {target!r}")
    for start in edges:
        seen, node = set(), start
        while node in edges:
            if node in seen:
                errors.append(f"{start}: supersession cycle")
                break
            seen.add(node)
            node = edges[node]
    return records, suspect, retired, errors


def render_index(records, suspect, retired):
    out = ["# Project state index", "", "Generated by `python3 tools/state/state.py index --write`. Do not edit."]
    for kind in ("spec", "decision", "claim"):
        out += ["", "## " + kind.capitalize() + "s"]
        rows = [d for d in records.values() if d["kind"] == kind and d["status"] != "superseded" and d["id"] not in retired]
        for d in sorted(rows, key=lambda x: x["path"]):
            title = d["title"].replace("[", "\\[").replace("]", "\\]")
            flag = " · suspect" if d["id"] in suspect else ""
            out.append(f'- {d["id"]} [{title}]({d["path"][5:]}) — {d["status"]}{flag}')
        if not rows:
            out.append("- None.")
    return "\n".join(out) + "\n"


def check_changes(root, base):
    return policy.history_errors(root, base, policy.load(root))


def reconcile(root, records, suspect, retired, errors, expected, output=None):
    stale_days = policy.load(root)["budgets"]["stale_days"]
    lines = ["# State reconciliation", ""]
    for title, items in [
        ("Suspect claims", [f"{i}: {', '.join(p)}" for i, p in sorted(suspect.items()) if records[i]["status"] != "superseded"]),
        ("Decisions to revisit", [i + ": " + ", ".join(bad) for i,d in sorted(records.items()) if d["kind"] == "decision" and i not in retired
         for bad in [[p for p in d["premises"] if p in suspect or records.get(p, {}).get("status") != "supported"]] if bad]),
        ("Stale or blocked work", [i + ": " + d["status"] for i,d in sorted(records.items()) if d["kind"] == "work" and
         (d["status"] == "blocked" or (d["status"] == "open" and (dt.date.today() - date(d["updated"])).days >= stale_days))]),
        ("Open challenges", [i + ": " + d["title"] for i,d in sorted(records.items()) if d["kind"] == "claim" and d["status"] == "challenged"]),
        ("State divergence", errors + ([] if (root / INDEX).is_file() and (root / INDEX).read_text() == expected else ["Generated index differs"]))]:
        lines += ["## " + title, *["- " + s for s in items or ["None."]], ""]
    report = "\n".join(lines)
    print(report)
    if output:
        output.mkdir(parents=True, exist_ok=True)
        (output / "reconciliation.md").write_text(report, encoding="utf-8")
        for i, paths in sorted(suspect.items()):
            if records[i]["status"] != "superseded":
                (output / f"drift-{i}.md").write_text(
                    f"# Re-establish {i}\n\nClaim: {records[i]['path']}\n\nChanged pins: {', '.join(paths)}\n\n"
                    "Review evidence, re-establish or withdraw claim, inspect dependent decisions and claims.\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    index = sub.add_parser("index")
    index.add_argument("--write", action="store_true")
    template = sub.add_parser("templates")
    template.add_argument("--write", action="store_true")
    policy_command = sub.add_parser("policy")
    policy_command.add_argument("--write", action="store_true")
    check = sub.add_parser("check")
    check.add_argument("--base")
    report = sub.add_parser("reconcile")
    report.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        configuration = policy.load(ROOT)
        limits = configuration["budgets"]
        definitions = record_formats.load_definitions(ROOT)
        if args.command == "policy":
            errors = policy.owners_check(ROOT, configuration["authority"], args.write)
            for error in errors:
                print(error, file=sys.stderr)
            return int(bool(errors))
        if args.command == "templates":
            errors = record_formats.templates(ROOT, definitions, args.write)
            for error in errors:
                print(error, file=sys.stderr)
            return int(bool(errors))
        records, suspect, retired, errors = load(ROOT, definitions)
        errors.extend(record_formats.templates(ROOT, definitions))
        errors.extend(policy.owners_check(ROOT, configuration["authority"]))
    except (ValueError, OSError, TypeError, KeyError) as e:
        print(f"formats: {e}", file=sys.stderr)
        return 1
    expected = render_index(records, suspect, retired)
    bootstrap = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    if len(expected.split()) > limits["index_words"]:
        errors.append("index exceeds word budget")
    if len(bootstrap.split()) + len(expected.split()) > limits["bootstrap_words"]:
        errors.append("bootstrap plus index exceeds word budget")
    if args.command == "reconcile":
        reconcile(ROOT, records, suspect, retired, errors, expected, args.output)
    elif args.command == "index" and not errors:
        if args.write:
            (ROOT / INDEX).write_text(expected, encoding="utf-8")
        else:
            print(expected, end="")
    elif args.command == "check":
        if not (ROOT / INDEX).is_file() or (ROOT / INDEX).read_text(encoding="utf-8") != expected:
            errors.append("index differs; run index --write")
        if args.base:
            errors.extend(check_changes(ROOT, args.base))
        if not errors:
            print(f"State checks passed: {len(records)} records, {len(suspect)} suspect claims.")
    for error in errors:
        print(error, file=sys.stderr)
    return int(bool(errors))


if __name__ == "__main__":
    sys.exit(main())
