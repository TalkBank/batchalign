# Coreference and cohesion

`batchalign coref` finds mentions of the same entity across a CHAT transcript.
`batchalign cohesion` measures lexical overlap between nearby English utterances.
Either command accepts files, directories, or an input list. Use `-o` to
write a copy. Running the commands in succession keeps both analyses.

```bash
python -m pip install 'batchalign[coref,cohesion]'
python -m nltk.downloader averaged_perceptron_tagger_eng wordnet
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

`batchalign cohesion` and `batchalign coref --engine taaco` select the same
cohesion task. This implementation adapts the paper's local lemma, POS and
synonym overlap measures to CHAT utterances. It uses NLTK's English POS tagger
and WordNet. [Crossley, Kyle and McNamara (2016)](https://doi.org/10.3758/s13428-015-0651-7)

- `%xolp` marks both occurrences of a repeated noun or pronoun lemma, including
  proper nouns. Matching requires the same category and lemma within one or
  two utterances. For example, *dog* and *dogs* can share an ID. A gap longer
  than two utterances starts a new group.
- `%xcoh` gives scores for the current utterance against the previous utterance
  (`w2`) and the previous two together (`w3`). Each score is the fraction of
  distinct current lemmas in its category that occur in that context.
  For example, `w2_noun=0.500` with `w2_noun_any=1` means that half the current
  noun lemmas occurred in the preceding utterance. Only categories with at
  least one match appear. An utterance with no matches in either window has
  no `%xcoh` tier.
- Categories cover all lemmas, content words, arguments (nouns and pronouns),
  individual parts of speech, and WordNet noun and verb synonyms. Synonym scores
  compare current lemmas against the union of the preceding lemmas' WordNet
  synonym sets. These per-utterance scores cover the local lexical component
  of TAACO. Paragraph and whole-text indices are outside this command's scope.

Both TAACO commands automatically write `NAME.cohesion.csv` beside each output
transcript, in the output folder specified by `-o` or alongside the input when
working in place. Each row gives the window size, category, number of
complete windows, mean of the reported overlap scores, and fraction of windows
with a match. Missing scores count as zero. If a transcript is too short for
a window size, both averages are blank.

The Python recipes are `ba.recipes.coref(coref_backend=ba.StanzaCorefBackend())`
and `ba.recipes.cohesion(cohesion_backend=ba.TaacoBackend())`.
