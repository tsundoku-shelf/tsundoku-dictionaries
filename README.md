# tsundoku-dictionaries

Precomputed dictionary data for [Tsundoku](https://github.com/tsundoku-shelf/tsundoku): short word hints and a difficulty rating for each word.

## Sources

- Definitions are derived from [Wiktionary](https://www.wiktionary.org/), using the extracts from [kaikki.org](https://kaikki.org/).
- Word frequencies come from [wordfreq](https://github.com/rspeer/wordfreq).

## Data

- Entries are generated per word sense, not per word.
- Every entry has a stable key, so Tsundoku can reference it across releases.
- The data files are published as release assets, not committed to this repository.

## License

The data is licensed under [CC BY-SA 4.0](LICENSE), like the Wiktionary content it is derived from.
