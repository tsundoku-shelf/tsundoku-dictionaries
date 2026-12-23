# tsundoku-dictionaries

Precomputed dictionary data for [Tsundoku](https://github.com/tsundoku-shelf/tsundoku): short word hints and a difficulty rating for each word.

## Sources

- Definitions are derived from [Wiktionary](https://www.wiktionary.org/), written by the Wiktionary contributors, using the [wiktextract](https://github.com/tatuylonen/wiktextract) extracts from [kaikki.org](https://kaikki.org/).
- Word frequencies come from [wordfreq](https://github.com/rspeer/wordfreq) by Robyn Speer.

## Release files

The data files are published as release assets, not committed to this repository.

| File | Content |
| --- | --- |
| `hints-de.jsonl.gz` | German word senses |
| `hints-en.jsonl.gz` | English word senses |
| `stats.json` | Coverage and level counts of the build |
| `SHA256SUMS` | Checksums of the three files above |

The hint files are gzip-compressed UTF-8 [JSON Lines](https://jsonlines.org/). The first line is a header:

```json
{"format":1,"language":"de","version":"v1","license":"CC BY-SA 4.0","source":"Wiktionary via kaikki.org; annotated with Claude Haiku","entries":123}
```

| Header field | Meaning |
| --- | --- |
| `format` | Version of the file format |
| `language` | `de` or `en` |
| `version` | Release tag the file belongs to |
| `license` | License of the data |
| `source` | Origin of the data: `Wiktionary via kaikki.org; annotated with Claude Haiku`, followed by `, null levels re-rated with Claude Sonnet` if the second pass was used for this language |
| `entries` | Number of lines after the header |

Every further line describes one word sense, not one word, so a word can appear several times. Lines are sorted by `word`, `pos`, `key`.

```json
{"key":"0123456789abcdef","word":"Weinlese","pos":"noun","level":null,"hint":"Traubenernte"}
```

| Field | Meaning |
| --- | --- |
| `key` | Identifier of the sense, see below |
| `word` | The word as listed in Wiktionary |
| `pos` | Part of speech: `noun`, `verb`, `adj` or `adv` |
| `level` | How hard this sense is, see below |
| `hint` | Short explanation in the language of the file, at most 60 UTF-8 bytes |

### Levels

| Level | Meaning |
| --- | --- |
| `1` | Very hard: many educated adults do not know it |
| `2` | Formal, old-fashioned or rare |
| `3` | Fairly rare, but known to many |
| `4` | Known, but maybe unclear to weaker readers |
| `5` | Almost everyone knows it |
| `null` | Never show a hint |

### Keys

The key is the first 16 hex characters of a SHA-1 hash over the UTF-8 string

```
language|word|pos|gloss
```

where `gloss` is the Wiktionary definition of the sense with every run of whitespace collapsed to one space and no whitespace at either end. In Python:

```python
hashlib.sha1(f"{language}|{word}|{pos}|{' '.join(gloss.split())}".encode()).hexdigest()[:16]
```

A sense keeps its key across releases as long as these four values do not change. An edited definition in Wiktionary therefore results in a new key.

## How the data was made

- The annotations are automatic: Claude Haiku rated each Wiktionary sense and wrote its hint.
- In a second pass, Claude Sonnet re-rated the senses that Haiku had given level `null`. It can give them a level from 1 to 5 or leave them at `null`, and its hint replaces the old one. It does not touch any other sense.
- Only words from the wordfreq list with a Zipf frequency of at most 4.6 are covered, with up to 4 senses per entry.
- About 580 English senses are not annotated and are missing from the English file.
- The entries have not all been reviewed by a person. Expect wrong levels and inaccurate hints.

## Corrections

`corrections/de.jsonl` and `corrections/en.jsonl` override the automatic annotations, one JSON object per line. To replace an annotation:

```json
{"key":"0123456789abcdef","word":"Beispiel","level":2,"hint":"neuer Hinweis","reason":"why it was changed"}
```

To remove a sense from the release:

```json
{"key":"0123456789abcdef","drop":true}
```

The key must exist in the senses of that language. Levels and hints follow the same rules as above.

## Building a release

The build needs Python 3 and no other packages. The annotation directory is not part of this repository. It has this layout for each of `de` and `en`:

```
<annotate>/<language>/senses.jsonl          the senses to annotate
<annotate>/<language>/out/NNNN.jsonl        annotations: {"key","level","hint"}
<annotate>/<language>/out-safe/NNNN.jsonl   optional, used where out/ has no entry
<annotate>/<language>/out-null/NNNN.jsonl   optional, second pass over the level null senses
```

Where a sense appears more than once, the later of these wins: `out-safe/`, `out/`, `out-null/`, `corrections/`. A key may appear only once in `out/` and only once in `out-null/`. Every key in `out-null/` must have level `null` in `out/` or `out-safe/`.

```sh
python3 scripts/build.py --input <annotate> --output dist --version v1
python3 -m unittest discover -s scripts
```

The build validates all input and writes nothing if a check fails. Building the same input twice with the same Python and zlib versions gives identical files.

Tsundoku pins a release tag. The assets of a published release are therefore never replaced: every data change gets a new tag.

## License

The data is licensed under [CC BY-SA 4.0](LICENSE), like the Wiktionary content it is derived from.
