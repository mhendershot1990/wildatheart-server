"""Checks that the parts of a schema.yml fit together."""

from collections.abc import Iterator

from wah_server.services.catalog.patterns import TOKEN, needed_tokens, tokens
from wah_server.services.catalog.schema_file import PathRule, Schema, TypeRule

RELATIONS = ("belongs_to", "made_from", "used_in")


def problems(schema: Schema) -> list[str]:
    """Every mistake, in everyday words; empty when the schema can be used."""
    found = ["roles: 'admin' is built in, so leave it out"] if "admin" in schema.roles else []
    for key, rule in schema.types.items():
        found += [f"{key}: {p}" for p in _type_problems(schema, key, rule)]
    for key, rules in schema.paths.items():
        if key not in schema.types:
            found.append(f"paths: there is no type '{key}'")
            continue
        for rule in rules:
            found += [f"{key} path: {p}" for p in path_problems(schema, key, rule)]
            if rule.folder and not _starts_at_home(schema, key, rule):
                found.append(f"{key} path: the folder must be inside what it belongs to")
    return found


def _type_problems(schema: Schema, key: str, rule: TypeRule) -> Iterator[str]:
    yield from _relation_problems(schema, rule)
    yield from _required_problems(schema, key, rule)
    for name in rule.fields:
        if name not in schema.fields:
            yield f"'{name}' isn't in fields"
    if rule.create and rule.create != "admin" and rule.create not in schema.roles:
        yield f"create names '{rule.create}', which isn't a role"
    for name in [*rule.defaults, *(u for u in rule.unique if u != "parent")]:
        if not _has(schema, key, name):
            yield f"it has no '{name}'"
    for pattern in rule.defaults.values():
        yield from _token_problems(schema, key, pattern)


def _required_problems(schema: Schema, key: str, rule: TypeRule) -> Iterator[str]:
    for name in rule.required:
        if name not in rule.fields:
            yield f"required names '{name}', which isn't one of its fields"
        elif name in schema.fields and schema.fields[name].kind == "yes_no":
            yield f"'{name}' is yes or no, so it can't be required"
    for name in rule.fields:
        if name in rule.required or name in rule.defaults:
            continue
        paths = schema.paths.get(key, [])
        if paths and all(name in _needed(path) for path in paths):
            yield f"its folder needs '{name}', so list it under required"


def _needed(path: PathRule) -> set[str]:
    return {token.partition(".")[0] for token in needed_tokens(path.folder or "")}


def _relation_problems(schema: Schema, rule: TypeRule) -> Iterator[str]:
    for relation in RELATIONS:
        for other in getattr(rule, relation):
            if other not in schema.types:
                yield f"{relation} names '{other}', which isn't a type"


def path_problems(schema: Schema, key: str, rule: PathRule) -> Iterator[str]:
    """What is wrong with one path of a type."""
    if rule.location not in {*schema.locations, "parent", "source"}:
        yield f"there is no location '{rule.location}'"
    for name in rule.when:
        if not _has(schema, key, name):
            yield f"'when' uses '{name}', which it doesn't have"
    for pattern in (rule.folder, rule.file):
        yield from _token_problems(schema, key, pattern or "")
    yield from _counter_problems(schema, key, rule)


def _counter_problems(schema: Schema, key: str, rule: PathRule) -> Iterator[str]:
    counters = [t for t in schema.counters if t in tokens(f"{rule.folder}/{rule.file}")]
    if len(counters) > 1:
        yield f"it can use only one counter, not {' and '.join(counters)}"
    for part in schema.counters[counters[0]].within if counters else []:
        if part not in {"type", "parent"} and not _has(schema, key, part):
            yield f"the counter '{counters[0]}' counts within '{part}', which it doesn't have"


def _token_problems(schema: Schema, key: str, pattern: str) -> Iterator[str]:
    if "{" in TOKEN.sub("", pattern) or "}" in TOKEN.sub("", pattern):
        yield f"'{pattern}' has a token that can't be read"
    rule = schema.types[key]
    for token in tokens(pattern):
        head, _, rest = token.partition(".")
        if head in {"parent", "source"}:
            others = rule.belongs_to if head == "parent" else rule.made_from
            missing = [o for o in others if o in schema.types and not _has(schema, o, rest)]
            if missing or not others:
                yield f"{{{token}}} doesn't exist on {', '.join(missing) or 'anything'}"
        elif rest and head in types_above(schema, key):
            if not _has(schema, head, rest):
                yield f"{{{token}}} doesn't exist on {head}"
        elif not _own_token(schema, key, head, rest):
            yield f"{{{token}}} isn't one of its fields"


def types_above(schema: Schema, key: str) -> set[str]:
    """Every type this one can sit under."""
    found: set[str] = set()
    todo = set(schema.types[key].belongs_to)
    while todo:
        found |= todo
        todo = {h for t in todo if t in schema.types for h in schema.types[t].belongs_to} - found
    return found & schema.types.keys()


def _own_token(schema: Schema, key: str, head: str, rest: str) -> bool:
    if rest:
        return rest == "year" and _has(schema, key, head) and schema.fields[head].kind == "date"
    return head in {"today", *schema.counters} or _has(schema, key, head)


def _has(schema: Schema, key: str, name: str) -> bool:
    if name == "folder":
        return any(rule.folder for rule in schema.paths.get(key, []))
    return name == "name" or name in schema.types[key].fields


def _starts_at_home(schema: Schema, key: str, rule: PathRule) -> bool:
    homes = [h for h in schema.types[key].belongs_to if h in schema.types]
    if not homes or rule.location == "source":
        return True
    if not any(_has(schema, home, "folder") for home in homes):
        return "{parent." in (rule.folder or "")
    if rule.location == "parent":
        return (rule.folder or "").startswith("{parent.folder}")
    return "{parent.folder}" in (rule.folder or "")
