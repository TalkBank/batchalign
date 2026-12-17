# Coreference and cohesion

`batchalign coref` finds mentions of the same entity across a CHAT transcript.
`batchalign cohesion` measures lexical overlap between nearby English utterances.
Either command accepts files, directories, or an input list. Use `-o` to
write a copy. Running the commands in succession keeps both analyses.

```bash
python -m pip install 'batchalign[coref,cohesion]'
batchalign coref interviews/ -o with-chains/
batchalign cohesion with-chains/ -o with-both/
```

## Stanza coreference

The default `--engine ud` uses the primary CHAT language and the corresponding
Stanza coreference model. Stanza downloads its model on first use. It processes
each file as a single document, with one sentence per nonempty utterance and
the original speaker codes. See [Stanza coreference and supported languages](https://stanfordnlp.github.io/stanza/coref.html).

`%xcor` has one comma-separated slot per input word. The chain ID is local to
the file. A mention can span one word, such as `(0)`, or several, such as
`(0, 0, 0)`. A dash marks a word outside any mention. An utterance with no
mentions has no `%xcor` tier.

## TAACO lexical cohesion

`batchalign cohesion` measures
[TAACO 2.1.3 sentence overlap](https://github.com/LCR-ADS-Lab/TAACO/blob/ae5340c5385be849095f840004d70509d4732749/TAACOnoGUI.py#L294-L419).
Each nonempty CHAT utterance is one sentence, across speaker changes. Empty
utterances keep their position in CHAT but do not consume a window. Stanza
tags and lemmatizes the cleaned CHAT words. Token boundaries, sentence breaks
and tags can differ from TAACO's spaCy analysis of plain text.

On first use, Batchalign downloads the English Stanza models and three
unmodified [TAACO data files](https://github.com/LCR-ADS-Lab/TAACO/tree/ae5340c5385be849095f840004d70509d4732749)
from LCR-ADS-Lab (`adj_lem_list.txt`, `wn_noun_2.txt`, `wn_verb_2.txt`,
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)).
It verifies their checksums and caches them under the user cache directory
for `batchalign/taaco`. Subsequent runs can use these files offline.

### Reading a line

- `%xcon` lists distinct content lemmas in order of appearance, including
  those that never recur. These concepts are nouns, adjectives, lexical
  verbs and adverbs recognized by TAACO's adjective list. Auxiliaries are
  function words. A line with no concepts has no `%xcon`.
- `%xolp` marks both occurrences of repeated nouns or personal or possessive
  pronouns. The same lemma and category within two utterances share an ID.
  A dash marks an unmatched word. IDs restart after a gap of more than two
  utterances.
- `%xcoh` scores the **source line** against the next line (`w2`) or the
  union of the next two lines (`w3`). Only complete windows are scored.
  A source noun list of *dog, dog, cat* followed by *dogs* gives
  `w2_noun=0.500 w2_noun_any=1 w2_noun_count=1/2 w2_noun_lemmas=dog`.
  Each source lemma counts once even if both following lines contain it.
  Zero matches are omitted. The last line can still have concepts and IDs.
- Synonym overlap uses only `w2`. Each distinct source noun or lexical verb
  earns one hit **per following token** whose TAACO synonym list contains it.
  An unknown token matches itself. The denominator is one window, so a score
  can exceed one. The lemma list shows distinct source lemmas.

### Reading the CSV

`batchalign cohesion` writes `NAME.cohesion.csv` alongside the output transcript.
Each row represents one category and window size. Use `overlap` for TAACO's
pooled score. For example, two noun windows with counts 1/3 and 1/1 give
2/4 = 0.5. The older `mean_overlap` column gives the unweighted mean of the
line ratios, here 2/3. Computation uses integer counts before CHAT rounding.
Empty denominators and missing windows yield zero.

| CSV column | TAACO sentence index or interpretation |
| --- | --- |
| `overlap` | `adjacent_overlap_*_sent`, sum of hits divided by sum of distinct source lemmas |
| `overlap_div_seg` | `adjacent_overlap_*_sent_div_seg`, hits per complete window |
| `fraction_with_match` | `adjacent_overlap_binary_*_sent`, fraction of windows with a hit |
| `windows`, `matched`, `total` | Complete windows, hits and pooled denominator |
| `matched_lemmas` | Distinct matching source lemmas for this category and window size |
| `concepts` | Transcript-wide content lemmas in first-use order, on both `content` rows |

For `w3`, TAACO adds `2_` before the category. The categories are all,
content (`cw`), function (`fw`), noun, verb, adjective (`adj`), adverb (`adv`),
pronoun and argument (nouns plus personal and possessive pronouns).
Unattached demonstratives also count as pronouns. On the two synonym rows,
`overlap_div_seg` and `overlap` both give `syn_overlap_sent_noun` or
`syn_overlap_sent_verb`. TAACO's paragraph and whole-text analyses are
outside this command's local lexical scope.

The Python recipes are `ba.recipes.coref(coref_backend=ba.StanzaCorefBackend())`
and `ba.recipes.cohesion(cohesion_backend=ba.TaacoBackend())`.
