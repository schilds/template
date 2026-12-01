"""Interpret the repository's small declarative record-format language.

No record-specific field or section requirements belong in this module.
"""
import datetime as dt
import json
from pathlib import PurePosixPath
import re


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key: " + key)
        result[key] = value
    return result


def parse_json(raw):
    def invalid_constant(value):
        raise ValueError("invalid JSON constant: " + value)
    return json.loads(raw, object_pairs_hook=unique_object, parse_constant=invalid_constant)


def metadata(raw):
    lines = raw.splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError("missing JSON front matter")
    end = lines.index("---", 1)
    data = parse_json("\n".join(lines[1:end]))
    if not isinstance(data, dict):
        raise ValueError("metadata must be an object")
    return data, "\n".join(lines[end + 1:])


def keys(obj, required, optional=()):
    if not isinstance(obj, dict):
        raise ValueError("expected object")
    missing = set(required) - obj.keys()
    unknown = obj.keys() - set(required) - set(optional)
    if missing or unknown:
        raise ValueError(f"missing keys {sorted(missing)}; unknown keys {sorted(unknown)}")


PLACEHOLDER = re.compile(r"<[^<>\r\n]*>")


def text(value):
    """Nonblank text that is not a bare template placeholder such as <hint>."""
    return isinstance(value, str) and bool(value.strip()) and not PLACEHOLDER.fullmatch(value.strip())


def count(value):
    return type(value) is int and value >= 0


def check_field(field):
    keys(field, ["type"], ["example", "required", "nullable", "enum", "pattern",
                          "format", "single_line", "items", "min_items", "fields"])
    typ = field["type"]
    if typ not in ("string", "array", "object", "integer", "boolean"):
        raise ValueError("unknown field type")
    for flag in ("required", "nullable", "single_line"):
        if flag in field and type(field[flag]) is not bool:
            raise ValueError("invalid flag " + flag)
    if "enum" in field and (not isinstance(field["enum"], list) or not field["enum"]):
        raise ValueError("enum must be a nonempty array")
    for option in ("pattern", "format", "single_line"):
        if option in field and typ != "string":
            raise ValueError(option + " requires string")
    if "pattern" in field:
        if not isinstance(field["pattern"], str):
            raise ValueError("pattern must be a string")
        re.compile(field["pattern"])
    if "format" in field and field["format"] != "date":
        raise ValueError("unknown string format")
    if typ == "array":
        if "items" not in field or not count(field.get("min_items", 0)):
            raise ValueError("array requires items and nonnegative min_items")
        check_field(field["items"])
    elif "items" in field or "min_items" in field:
        raise ValueError("items/min_items require array")
    if typ == "object":
        check_fields(field.get("fields"))
    elif "fields" in field:
        raise ValueError("fields requires object")


def check_fields(fields):
    if not isinstance(fields, dict) or not fields:
        raise ValueError("fields must be a nonempty object")
    for name, field in fields.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name):
            raise ValueError("invalid field name: " + name)
        check_field(field)


def check_definition(name, definition):
    keys(definition, ["directory", "kind", "fields", "sections"],
         ["selector", "title_field", "title_section", "heading", "rules"])
    directory = definition["directory"]
    if not isinstance(directory, str):
        raise ValueError("directory must be a relative path")
    p = PurePosixPath(directory)
    if (p.is_absolute() or p.as_posix() != directory or directory == "." or
            any(part.startswith(".") for part in p.parts) or
            p.parts[0] in ("formats", "templates", "tools")):
        raise ValueError("invalid record directory")
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", name) or not text(definition["kind"]):
        raise ValueError("invalid format name or kind")
    fields = definition["fields"]
    check_fields(fields)
    if "id" not in fields or fields["id"]["type"] != "string" or not fields["id"].get("required", True):
        raise ValueError("each format needs a required string id")
    if any(n in fields for n in ("kind", "path", "record_format")):
        raise ValueError("reserved metadata field")
    for field in fields.values():
        if field.get("required", True) and "example" not in field:
            raise ValueError("required metadata needs a template example")
    selector = definition.get("selector", {})
    if not isinstance(selector, dict) or not selector.keys() <= fields.keys():
        raise ValueError("invalid selector")
    for key, value in selector.items():
        validate_field(value, fields[key], key)
        if fields[key].get("example") != value or not fields[key].get("required", True):
            raise ValueError("selector must match its required template example")
    sections = definition["sections"]
    if not isinstance(sections, list):
        raise ValueError("sections must be an array")
    labels = []
    for section in sections:
        keys(section, ["label", "hint"])
        if not text(section["label"]) or not text(section["hint"]) or any(c in section["label"] for c in ":\r\n"):
            raise ValueError("invalid section label/hint")
        labels.append(section["label"])
    if len(set(labels)) != len(labels):
        raise ValueError("duplicate section label")
    if ("title_field" in definition) == ("title_section" in definition):
        raise ValueError("choose exactly one title source")
    if "title_field" in definition:
        field = fields.get(definition["title_field"], {})
        if field.get("type") != "string" or not field.get("required", True):
            raise ValueError("title source must be a required string")
    elif definition["title_section"] not in labels:
        raise ValueError("unknown title section")
    if type(definition.get("heading", False)) is not bool:
        raise ValueError("heading must be boolean")
    rules = definition.get("rules", [])
    if not isinstance(rules, list):
        raise ValueError("rules must be an array")
    for rule in rules:
        keys(rule, ["when"], ["require", "min_items"])
        when = rule["when"]
        if not isinstance(when, dict) or not when or not when.keys() <= fields.keys():
            raise ValueError("invalid rule condition")
        for key, value in when.items():
            validate_field(value, fields[key], key)
        required = rule.get("require", [])
        if not isinstance(required, list) or any(not isinstance(k, str) or k not in fields for k in required):
            raise ValueError("invalid conditional required fields")
        minimum = rule.get("min_items", {})
        if not isinstance(minimum, dict) or any(k not in fields or fields[k]["type"] != "array" or not count(v) for k, v in minimum.items()):
            raise ValueError("invalid conditional array minimum")
        if not required and not minimum:
            raise ValueError("empty conditional rule")


def load_definitions(root):
    directory = root / "formats"
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError("missing or unsafe formats directory")
    definitions = {}
    for path in sorted(directory.glob("*.json")):
        try:
            if path.is_symlink() or not path.is_file():
                raise ValueError("format must be a regular file")
            definition = parse_json(path.read_text(encoding="utf-8"))
            check_definition(path.stem, definition)
            definitions[path.stem] = definition
        except (ValueError, TypeError, KeyError, re.error) as e:
            raise ValueError(f"{path.name}: {e}") from e
    if not definitions:
        raise ValueError("no format definitions")
    groups = {}
    for name, definition in definitions.items():
        groups.setdefault(definition["directory"], []).append(name)
    directories = [PurePosixPath(d) for d in groups]
    for i, p in enumerate(directories):
        if any(p in q.parents or q in p.parents for q in directories[i+1:]):
            raise ValueError("overlapping format directories")
    for names in groups.values():
        for i, name in enumerate(names):
            left = definitions[name].get("selector", {})
            for other in names[i+1:]:
                right = definitions[other].get("selector", {})
                if not any(left[k] != right[k] for k in left.keys() & right.keys()):
                    raise ValueError(f"ambiguous selectors: {name}, {other}")
    return definitions


def validate_field(value, field, path):
    if value is None and field.get("nullable", False):
        return
    typ = field["type"]
    valid = {"string": text, "array": lambda v: isinstance(v, list),
             "object": lambda v: isinstance(v, dict), "integer": lambda v: type(v) is int,
             "boolean": lambda v: type(v) is bool}[typ]
    if not valid(value):
        raise ValueError(f"{path}: expected {typ}, not empty or placeholder")
    if "enum" in field and value not in field["enum"]:
        raise ValueError(f"{path}: value not in enum")
    if typ == "string":
        if "pattern" in field and not re.fullmatch(field["pattern"], value):
            raise ValueError(f"{path}: pattern mismatch")
        if field.get("single_line") and ("\n" in value or "\r" in value):
            raise ValueError(f"{path}: expected one line")
        if field.get("format") == "date":
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError(f"{path}: expected ISO date")
            dt.date.fromisoformat(value)
    elif typ == "array":
        if len(value) < field.get("min_items", 0):
            raise ValueError(f"{path}: too few items")
        for i, item in enumerate(value):
            validate_field(item, field["items"], f"{path}[{i}]")
    elif typ == "object":
        validate_fields(value, field["fields"], path)


def validate_fields(data, fields, path="metadata"):
    keys(data, [k for k, f in fields.items() if f.get("required", True)],
         [k for k, f in fields.items() if not f.get("required", True)])
    for key, value in data.items():
        validate_field(value, fields[key], f"{path}.{key}")


def validate_record(definition, data, body):
    validate_fields(data, definition["fields"])
    for rule in definition.get("rules", []):
        if all(k in data and data[k] == v for k, v in rule["when"].items()):
            for key in rule.get("require", []):
                if key not in data or data[key] is None:
                    raise ValueError("conditionally required: " + key)
            for key, minimum in rule.get("min_items", {}).items():
                if not isinstance(data.get(key), list) or len(data[key]) < minimum:
                    raise ValueError(f"{key}: requires at least {minimum} items")
    # Ignore fenced code examples so labels printed as examples do not count.
    visible = []
    fence = None
    for line in body.splitlines():
        marker = re.match(r"^ {0,3}(\x60{3,}|~{3,})(.*)$", line)
        if marker:
            run = marker[1]
            if fence is None:
                fence = run
            elif run[0] == fence[0] and len(run) >= len(fence) and not marker[2].strip():
                fence = None
        elif fence is None:
            visible.append(line)
    if fence is not None:
        raise ValueError("unclosed fenced code block")
    if definition.get("heading") and not any(re.fullmatch(r"# [^\s<].*", line) for line in visible):
        raise ValueError("missing level-one heading")
    sections = {}
    for section in definition["sections"]:
        label = section["label"]
        matches = [line[len(label)+1:].strip() for line in visible if line.startswith(label + ":")]
        if len(matches) != 1 or not text(matches[0]):
            raise ValueError(f"expected exactly one non-placeholder {label}: section")
        sections[label] = matches[0]
    title = data[definition["title_field"]] if "title_field" in definition else sections[definition["title_section"]]
    if not text(title) or "\n" in title or "\r" in title:
        raise ValueError("record title must be one nonempty line")
    return title


def discover(root, definitions):
    groups = {}
    for name, definition in definitions.items():
        groups.setdefault(definition["directory"], []).append(name)
    for directory, names in sorted(groups.items()):
        base = root / directory
        if any(p.is_symlink() for p in (base, *base.parents) if p.is_relative_to(root) and p != root):
            raise ValueError("unsafe record directory: " + directory)
        for file in sorted(base.rglob("*.md")):
            yield file, names


def select_format(definitions, names, data):
    matches = [n for n in names if all(k in data and data[k] == v for k, v in definitions[n].get("selector", {}).items())]
    if len(matches) != 1:
        raise ValueError("expected exactly one matching format; candidates: " + ", ".join(names))
    return matches[0]


def render_template(name, definition):
    data = {k: f["example"] for k, f in definition["fields"].items() if f.get("required", True)}
    lines = ["---", json.dumps(data, ensure_ascii=False, separators=(",", ":")), "---",
             f"<!-- Generated from formats/{name}.json; do not edit this template. -->"]
    if definition.get("heading"):
        lines.extend(["# <Title>", ""])
    for section in definition["sections"]:
        lines.append(f'{section["label"]}: <{section["hint"]}>')
    if definition.get("rules"):
        lines.extend(["", "<!-- Conditional rules: " + json.dumps(definition["rules"], ensure_ascii=False, separators=(",", ":")) + " -->"])
    return "\n".join(lines) + "\n"


def templates(root, definitions, write=False):
    errors = []
    directory = root / "templates"
    if directory.is_symlink():
        return ["unsafe templates directory"]
    if write:
        directory.mkdir(exist_ok=True)
    for name, definition in definitions.items():
        path = directory / (name + ".md")
        expected = render_template(name, definition)
        if path.is_symlink():
            errors.append(f"unsafe template: {path.name}")
        elif write:
            path.write_text(expected, encoding="utf-8")
        elif not path.is_file() or path.read_text(encoding="utf-8") != expected:
            errors.append(f"template differs: {path.name}; run templates --write")
    for path in sorted(directory.glob("*.md")):
        if path.stem not in definitions:
            errors.append(f"orphan template: {path.name}")
    return errors
