"""Read TAACO 2.1.3's English lexicons from a verified local cache.

Data by LCR-ADS-Lab, CC BY-NC-SA 4.0, https://github.com/LCR-ADS-Lab/TAACO.
The data files are downloaded unmodified, separately from the Batchalign wheel.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen

REVISION = "ae5340c5385be849095f840004d70509d4732749"
_HASHES = {
    "adj_lem_list.txt": "1b1e9063dc0490606064e7ff11c8c289daa43b8c7261462cbbdfafd361458035",
    "wn_noun_2.txt": "653b904229d5660650025e42eefd6226a740da704a6191091df3f671d9a7b329",
    "wn_verb_2.txt": "13ef1be55221b5697b024c28d56479337051b717f5dc838b416f9611b7e86c52",
}


def _read(directory: Path, name: str) -> str:
    path = directory / name
    if path.is_file():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == _HASHES[name]:
            return data.decode(errors="ignore")
    url = f"https://raw.githubusercontent.com/LCR-ADS-Lab/TAACO/{REVISION}/{name}"
    try:
        with urlopen(url, timeout=30) as response:
            data = response.read()
    except OSError as exc:
        raise RuntimeError(f"Could not fetch {url}. For offline use, place it in {directory}") from exc
    if hashlib.sha256(data).hexdigest() != _HASHES[name]:
        raise ValueError(f"Invalid TAACO lexicon checksum for {url}")
    directory.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=directory, delete=False) as temp:
        temp.write(data)
    Path(temp.name).replace(path)
    return data.decode(errors="ignore")


@dataclass(frozen=True)
class Lexicons:
    adjectives: set[str]
    nouns: dict[str, list[str]]
    verbs: dict[str, list[str]]


@lru_cache(maxsize=1)
def load_lexicons() -> Lexicons:
    from platformdirs import user_cache_dir

    directory = Path(user_cache_dir("batchalign")) / "taaco" / REVISION

    def synonyms(name: str) -> dict[str, list[str]]:
        lookup = {}
        for line in _read(directory, name).splitlines():
            if "\t" in line and not line.startswith("#"):
                lemma, *terms = line.split("\t")
                lookup[lemma] = terms
        return lookup

    return Lexicons(
        set(_read(directory, "adj_lem_list.txt").splitlines()),
        synonyms("wn_noun_2.txt"),
        synonyms("wn_verb_2.txt"),
    )
