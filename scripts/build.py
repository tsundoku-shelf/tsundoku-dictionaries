#!/usr/bin/env python3
"""Build the release assets from the annotation files and the corrections."""

import argparse
import gzip
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path

LANGUAGES = ("de", "en")
LEVELS = (1, 2, 3, 4, 5)
MAX_HINT_BYTES = 60
LICENSE = "CC BY-SA 4.0"
SOURCE = "Wiktionary via kaikki.org; annotated with Claude Haiku"
NULL_PASS_SOURCE = ", null levels re-rated with Claude Sonnet"
CORRECTIONS_DIR = Path(__file__).resolve().parent.parent / "corrections"


class BuildError(Exception):
    pass


def read_jsonl(path):
    """Yield (location, object) for every non-blank line."""
    try:
        with open(path, encoding="utf-8") as handle:
            for number, line in enumerate(handle, 1):
                if not line.strip():
                    continue
                where = f"{path}:{number}"
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise BuildError(f"{where}: invalid JSON: {error.msg}") from None
                if not isinstance(record, dict):
                    raise BuildError(f"{where}: expected a JSON object")
                yield where, record
    except OSError as error:
        raise BuildError(f"cannot read {path}: {error.strerror}") from None
    except UnicodeDecodeError:
        raise BuildError(f"{path}: not valid UTF-8") from None


def sense_key(language, word, pos, gloss):
    text = f"{language}|{word}|{pos}|{' '.join(gloss.split())}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def require_key(where, record):
    key = record.get("key")
    if not isinstance(key, str) or not key:
        raise BuildError(f"{where}: missing key")
    return key


def check_annotation(where, record):
    if "level" not in record:
        raise BuildError(f"{where}: missing level")
    level = record["level"]
    # type() rather than isinstance(): true and 1.0 are not levels.
    if level is not None and (type(level) is not int or level not in LEVELS):
        raise BuildError(f"{where}: level must be null or 1..5, got {level!r}")
    hint = record.get("hint")
    if not isinstance(hint, str) or not hint:
        raise BuildError(f"{where}: hint must be a non-empty string")
    if hint != hint.strip():
        raise BuildError(f"{where}: hint has leading or trailing whitespace")
    if any(unicodedata.category(char) in ("Cc", "Cs") for char in hint):
        raise BuildError(f"{where}: hint contains control or surrogate characters")
    size = len(hint.encode("utf-8"))
    if size > MAX_HINT_BYTES:
        raise BuildError(f"{where}: hint is {size} bytes, at most {MAX_HINT_BYTES} allowed")


def load_senses(path, language):
    senses = {}
    for where, record in read_jsonl(path):
        key = require_key(where, record)
        for field in ("word", "pos", "gloss"):
            if not isinstance(record.get(field), str) or not record[field]:
                raise BuildError(f"{where}: missing {field}")
        expected = sense_key(language, record["word"], record["pos"], record["gloss"])
        if key != expected:
            raise BuildError(f"{where}: key {key} does not match its sense, expected {expected}")
        if key in senses:
            raise BuildError(f"{where}: duplicate key {key}")
        senses[key] = (record["word"], record["pos"])
    if not senses:
        raise BuildError(f"{path}: no senses")
    return senses


def load_annotations(directory, senses, unique, rerate=None):
    """Read all NNNN.jsonl files of a directory into {key: (level, hint)}.

    With rerate, every key must be one that has level null in those annotations.
    """
    annotations = {}
    for path in sorted(directory.glob("*.jsonl")):
        for where, record in read_jsonl(path):
            key = require_key(where, record)
            if key not in senses:
                raise BuildError(f"{where}: key {key} is not in senses.jsonl")
            if unique and key in annotations:
                raise BuildError(f"{where}: duplicate key {key}")
            check_annotation(where, record)
            if rerate is not None:
                if key not in rerate:
                    raise BuildError(f"{where}: key {key} has no Haiku annotation")
                if rerate[key][0] is not None:
                    raise BuildError(
                        f"{where}: key {key} has level {rerate[key][0]}, not null")
            annotations[key] = (record["level"], record["hint"])
    return annotations


def apply_corrections(path, senses, annotations):
    """Apply the corrections in place; return (replaced or added, dropped)."""
    seen = set()
    replaced = dropped = 0
    for where, record in read_jsonl(path):
        key = require_key(where, record)
        if key not in senses:
            raise BuildError(f"{where}: correction key {key} is not in senses.jsonl")
        if key in seen:
            raise BuildError(f"{where}: duplicate correction for key {key}")
        seen.add(key)
        if "word" in record and record["word"] != senses[key][0]:
            raise BuildError(
                f"{where}: word {record['word']!r} does not match {senses[key][0]!r}")
        if "drop" in record:
            if record["drop"] is not True:
                raise BuildError(f"{where}: drop must be true")
            if annotations.pop(key, None) is not None:
                dropped += 1
        else:
            check_annotation(where, record)
            annotations[key] = (record["level"], record["hint"])
            replaced += 1
    return replaced, dropped


def build_language(language, input_dir, corrections_dir):
    """Return the sorted entries and the statistics of one language."""
    base = input_dir / language
    senses = load_senses(base / "senses.jsonl", language)
    if not any((base / "out").glob("*.jsonl")):
        raise BuildError(f"{base / 'out'}: no annotation files")
    safe = load_annotations(base / "out-safe", senses, unique=False)
    primary = load_annotations(base / "out", senses, unique=True)
    annotations = {**safe, **primary}
    from_safe = len(annotations) - len(primary)
    # A sense can be null in out-safe/ and rated in out/; the second pass may have read either.
    nulls = {**annotations, **{key: value for key, value in safe.items() if value[0] is None}}
    rerated = load_annotations(base / "out-null", senses, unique=True, rerate=nulls)
    annotations.update(rerated)
    null_changed = {str(level): 0 for level in LEVELS}
    for level, _ in rerated.values():
        if level is not None:
            null_changed[str(level)] += 1
    replaced, dropped = apply_corrections(
        corrections_dir / f"{language}.jsonl", senses, annotations)

    entries = [
        {"key": key, "word": senses[key][0], "pos": senses[key][1],
         "level": level, "hint": hint}
        for key, (level, hint) in annotations.items()
    ]
    entries.sort(key=lambda e: (e["word"], e["pos"], e["key"]))

    levels = {str(level): 0 for level in LEVELS}
    levels["null"] = 0
    for entry in entries:
        levels["null" if entry["level"] is None else str(entry["level"])] += 1
    stats = {
        "senses": len(senses),
        "entries": len(entries),
        "missing": len(senses) - len(entries),
        "coverage": round(len(entries) / len(senses), 6),
        "from_out_safe": from_safe,
        "from_out_null": len(rerated),
        "null_changed": {"total": sum(null_changed.values()), "levels": null_changed},
        "corrections_applied": replaced,
        "corrections_dropped": dropped,
        "levels": levels,
    }
    return entries, stats


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def write_hints(path, language, version, source, entries):
    header = {"format": 1, "language": language, "version": version,
              "license": LICENSE, "source": source, "entries": len(entries)}
    with open(path, "wb") as raw:
        # Empty filename and mtime 0 keep the gzip header free of build details.
        with gzip.GzipFile(filename="", mode="wb", compresslevel=9,
                           fileobj=raw, mtime=0) as out:
            for record in (header, *entries):
                out.write((dump(record) + "\n").encode("utf-8"))


def build(input_dir, output_dir, version, corrections_dir=CORRECTIONS_DIR):
    if not re.fullmatch(r"v[0-9]+(\.[0-9]+)*", version):
        raise BuildError(f"version must look like v1 or v1.2, got {version!r}")
    input_dir, output_dir = Path(input_dir), Path(output_dir)
    # Validate every language before writing, so a failure leaves no partial build.
    built = {language: build_language(language, input_dir, Path(corrections_dir))
             for language in LANGUAGES}

    output_dir.mkdir(parents=True, exist_ok=True)
    stats = {"version": version,
             "languages": {language: built[language][1] for language in LANGUAGES}}
    names = []
    for language in LANGUAGES:
        names.append(f"hints-{language}.jsonl.gz")
        entries, language_stats = built[language]
        source = SOURCE + (NULL_PASS_SOURCE if language_stats["from_out_null"] else "")
        write_hints(output_dir / names[-1], language, version, source, entries)
    names.append("stats.json")
    (output_dir / names[-1]).write_bytes(
        (json.dumps(stats, indent=2) + "\n").encode("utf-8"))
    sums = "".join(
        f"{hashlib.sha256((output_dir / name).read_bytes()).hexdigest()}  {name}\n"
        for name in names)
    (output_dir / "SHA256SUMS").write_bytes(sums.encode("ascii"))
    return stats


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="annotation directory")
    parser.add_argument("--output", required=True, help="directory for the release assets")
    parser.add_argument("--version", required=True, help="release tag, e.g. v1")
    args = parser.parse_args(argv)
    try:
        stats = build(args.input, args.output, args.version)
    except BuildError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for language, s in stats["languages"].items():
        print(f"{language}: {s['entries']} of {s['senses']} senses "
              f"({s['coverage']:.2%}), {s['missing']} without entry, "
              f"{s['from_out_safe']} from out-safe, "
              f"{s['corrections_applied']} corrected, {s['corrections_dropped']} dropped")
        changed = s["null_changed"]
        print(f"    out-null: {s['from_out_null']} read, {changed['total']} changed from null ("
              + ", ".join(f"{k}={v}" for k, v in changed["levels"].items()) + ")")
        print("    levels: " + ", ".join(f"{k}={v}" for k, v in s["levels"].items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
