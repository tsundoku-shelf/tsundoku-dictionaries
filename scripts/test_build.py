import contextlib
import gzip
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import build

VALID = {"level": 3, "hint": "a hint"}


def jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


class BuildTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.anno = self.root / "anno"
        self.corrections = self.root / "corrections"
        self.dist = self.root / "dist"
        self.keys = {}
        for lang in build.LANGUAGES:
            senses = []
            for word in ("Zebra", "apple", "mango"):
                gloss = f"gloss  of {word}"
                key = build.sense_key(lang, word, "noun", gloss)
                self.keys[lang, word] = key
                senses.append({"key": key, "word": word, "pos": "noun", "gloss": gloss})
            jsonl(self.anno / lang / "senses.jsonl", senses)
            self.out(lang, [self.annotation(lang, w) for w in ("Zebra", "apple")])
            jsonl(self.corrections / f"{lang}.jsonl", [])

    def annotation(self, lang, word, **fields):
        return {"key": self.keys[lang, word], **VALID, **fields}

    def out(self, lang, records, directory="out", name="0001.jsonl"):
        jsonl(self.anno / lang / directory / name, records)

    def correct(self, records):
        jsonl(self.corrections / "de.jsonl", records)

    def run_build(self, dist=None):
        return build.build(self.anno, dist or self.dist, "v1", self.corrections)

    def entries(self, lang="de"):
        with gzip.open(self.dist / f"hints-{lang}.jsonl.gz", "rt", encoding="utf-8") as f:
            header, *rest = [json.loads(line) for line in f]
        self.assertEqual(header["entries"], len(rest))
        return header, {e["word"]: e for e in rest}

    def assert_fails(self, message):
        with self.assertRaisesRegex(build.BuildError, message):
            self.run_build()
        self.assertFalse(self.dist.exists())

    def test_key_normalizes_whitespace(self):
        expected = hashlib.sha1(b"de|a|noun|b c").hexdigest()[:16]
        self.assertEqual(build.sense_key("de", "a", "noun", " b \n c "), expected)

    def test_happy_path(self):
        self.out("de", [self.annotation("de", "Zebra", level=None, hint="Streifentier ü"),
                        self.annotation("de", "apple")])
        stats = self.run_build()
        header, entries = self.entries()
        self.assertEqual(header, {
            "format": 1, "language": "de", "version": "v1", "license": "CC BY-SA 4.0",
            "source": "Wiktionary via kaikki.org; annotated with Claude Haiku",
            "entries": 2})
        self.assertEqual(list(entries), ["Zebra", "apple"])
        raw = gzip.decompress((self.dist / "hints-de.jsonl.gz").read_bytes()).decode()
        self.assertIn('"pos":"noun","level":null,"hint":"Streifentier ü"}', raw)
        de = stats["languages"]["de"]
        self.assertEqual((de["senses"], de["entries"], de["missing"]), (3, 2, 1))
        self.assertEqual(de["levels"], {"1": 0, "2": 0, "3": 1, "4": 0, "5": 0, "null": 1})
        self.assertEqual(json.loads((self.dist / "stats.json").read_text()), stats)
        for line in (self.dist / "SHA256SUMS").read_text().splitlines():
            digest, name = line.split("  ")
            self.assertEqual(hashlib.sha256((self.dist / name).read_bytes()).hexdigest(), digest)

    def test_out_wins_over_out_safe(self):
        self.out("de", [self.annotation("de", "Zebra", hint="safe"),
                        self.annotation("de", "mango", hint="only safe")], "out-safe")
        stats = self.run_build()
        _, entries = self.entries()
        self.assertEqual(entries["Zebra"]["hint"], "a hint")
        self.assertEqual(entries["mango"]["hint"], "only safe")
        self.assertEqual(stats["languages"]["de"]["from_out_safe"], 1)

    def test_out_null_precedence(self):
        self.out("de", [self.annotation("de", "mango", level=None, hint="safe")], "out-safe")
        self.out("de", [self.annotation("de", "Zebra", level=None),
                        self.annotation("de", "apple", level=None)])
        self.out("de", [self.annotation("de", "Zebra", level=2, hint="rerated"),
                        self.annotation("de", "apple", level=None, hint="still null"),
                        self.annotation("de", "mango", level=4, hint="from null")], "out-null")
        self.correct([self.annotation("de", "mango", level=5, hint="corrected")])
        stats = self.run_build()
        _, entries = self.entries()
        self.assertEqual({w: (e["level"], e["hint"]) for w, e in entries.items()},
                         {"Zebra": (2, "rerated"), "apple": (None, "still null"),
                          "mango": (5, "corrected")})
        de = stats["languages"]["de"]
        self.assertEqual(de["from_out_null"], 3)
        self.assertEqual(de["null_changed"], {
            "total": 2, "levels": {"1": 0, "2": 1, "3": 0, "4": 1, "5": 0}})

    def test_out_null_header_source_per_language(self):
        self.out("de", [self.annotation("de", "Zebra", level=None)])
        self.out("de", [self.annotation("de", "Zebra", level=None)], "out-null")
        self.run_build()
        haiku = "Wiktionary via kaikki.org; annotated with Claude Haiku"
        self.assertEqual(self.entries("de")[0]["source"],
                         haiku + ", null levels re-rated with Claude Sonnet")
        self.assertEqual(self.entries("en")[0]["source"], haiku)

    def test_missing_out_null_directory(self):
        self.assertFalse((self.anno / "de" / "out-null").exists())
        de = self.run_build()["languages"]["de"]
        self.assertEqual((de["from_out_null"], de["null_changed"]["total"]), (0, 0))

    def test_out_null_without_haiku_annotation(self):
        self.out("de", [self.annotation("de", "mango")], "out-null")
        self.assert_fails("has no Haiku annotation")

    def test_out_null_for_level_that_is_not_null(self):
        self.out("de", [self.annotation("de", "Zebra", level=None)], "out-null")
        self.assert_fails("has level 3, not null")

    def test_duplicate_key_in_out_null(self):
        self.out("de", [self.annotation("de", "Zebra", level=None)])
        for name in ("0001.jsonl", "0002.jsonl"):
            self.out("de", [self.annotation("de", "Zebra")], "out-null", name)
        self.assert_fails(r"0002\.jsonl:1: duplicate key")

    def test_corrections(self):
        self.correct([
            {**self.annotation("de", "Zebra", level=1, hint="fixed"), "word": "Zebra", "reason": "x"},
            {"key": self.keys["de", "apple"], "drop": True},
            self.annotation("de", "mango", hint="added"),
        ])
        stats = self.run_build()
        _, entries = self.entries()
        self.assertEqual(list(entries), ["Zebra", "mango"])
        self.assertEqual((entries["Zebra"]["level"], entries["Zebra"]["hint"]), (1, "fixed"))
        self.assertEqual(stats["languages"]["de"]["corrections_applied"], 2)
        self.assertEqual(stats["languages"]["de"]["corrections_dropped"], 1)

    def test_hint_of_exactly_60_bytes(self):
        self.out("de", [self.annotation("de", "Zebra", hint="ü" * 30)])
        self.run_build()

    def test_invalid_annotations(self):
        cases = [
            ({"level": 0}, "level"), ({"level": 6}, "level"), ({"level": True}, "level"),
            ({"level": "3"}, "level"), ({"level": 2.0}, "level"),
            ({"hint": ""}, "non-empty"), ({"hint": None}, "non-empty"),
            ({"hint": " x"}, "whitespace"), ({"hint": "x "}, "whitespace"),
            ({"hint": "a\tb"}, "control"), ({"hint": "a\x7fb"}, "control"),
            ({"hint": "ü" * 31}, "62 bytes"), ({"key": "0" * 16}, "not in senses"),
            ({"key": None}, "missing key"),
        ]
        for fields, message in cases:
            for directory in ("out", "out-safe", "out-null"):
                with self.subTest(fields=fields, directory=directory):
                    self.out("en", [self.annotation("en", "Zebra", **fields)], directory)
                    self.assert_fails(message)
                    self.out("en", [self.annotation("en", "Zebra")], directory)
                    (self.anno / "en" / "out-null" / "0001.jsonl").unlink(missing_ok=True)

    def test_missing_level(self):
        self.out("de", [{"key": self.keys["de", "Zebra"], "hint": "x"}])
        self.assert_fails("missing level")

    def test_duplicate_key_across_out_files(self):
        self.out("de", [self.annotation("de", "Zebra")], name="0002.jsonl")
        self.assert_fails(r"0002\.jsonl:1: duplicate key")

    def test_invalid_json(self):
        (self.anno / "de" / "out" / "0001.jsonl").write_text("{broken\n")
        self.assert_fails(r"0001\.jsonl:1: invalid JSON")

    def test_no_annotation_files(self):
        (self.anno / "de" / "out" / "0001.jsonl").unlink()
        self.assert_fails("no annotation files")

    def test_wrong_sense_key(self):
        path = self.anno / "de" / "senses.jsonl"
        path.write_text(path.read_text().replace("gloss  of mango", "changed"))
        self.assert_fails("does not match its sense")

    def test_duplicate_sense(self):
        path = self.anno / "de" / "senses.jsonl"
        path.write_text(path.read_text() * 2)
        self.assert_fails("duplicate key")

    def test_invalid_corrections(self):
        zebra = self.annotation("de", "Zebra")
        cases = [
            ([{"key": "0" * 16, "drop": True}], "not in senses"),
            ([zebra, zebra], "duplicate correction"),
            ([{**zebra, "word": "apple"}], "does not match"),
            ([{**zebra, "level": 9}], "level"),
            ([{**zebra, "hint": "x" * 61}], "61 bytes"),
            ([{**zebra, "drop": False}], "drop must be true"),
        ]
        for records, message in cases:
            with self.subTest(message=message):
                self.correct(records)
                self.assert_fails(message)

    def test_missing_corrections_file(self):
        (self.corrections / "en.jsonl").unlink()
        self.assert_fails("cannot read")

    def test_invalid_version(self):
        with self.assertRaisesRegex(build.BuildError, "version"):
            build.build(self.anno, self.dist, "latest", self.corrections)

    def test_command_line_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = build.main(["--input", str(self.root / "nowhere"),
                               "--output", str(self.dist), "--version", "v1"])
        self.assertEqual(code, 1)
        self.assertIn("error: cannot read", err.getvalue())

    def test_deterministic(self):
        self.run_build()
        second = self.root / "second"
        self.run_build(second)
        for name in ("hints-de.jsonl.gz", "hints-en.jsonl.gz", "stats.json", "SHA256SUMS"):
            self.assertEqual((self.dist / name).read_bytes(), (second / name).read_bytes())
        # gzip header: no flags (so no filename) and a zero mtime.
        self.assertEqual((self.dist / "hints-de.jsonl.gz").read_bytes()[3:8], bytes(5))


if __name__ == "__main__":
    unittest.main()
