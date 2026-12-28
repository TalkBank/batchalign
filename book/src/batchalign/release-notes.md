# Release notes

## 0.10.18

`phonetic` now keeps Phon annotations when adding an acoustic `%pho`.
On timed utterances with Phon coding, the original `%pho` becomes `%xpho`
so you can [compare the two transcriptions](user-guide/commands/phonetic.md#compare-with-a-hand-transcription-from-phon).
You can also start with an existing `%xpho`. The command skips checks that
compare the original Phon annotations with the acoustic transcription.
CHATTER may still report these differences.

## 0.10.17

`morphotag` now corrects common Kazakh verb analyses on the `%mor` tier.
For example, when Stanza analyzes `алып` as an infinitive of `ал` with
perfective aspect, Batchalign writes `verb|ал-Conv`. The corrections also
cover selected participles, verbal nouns, agreement, negation, requests,
conditionals, evidential `екен` and constructions such as `көргім келеді`.

These changes use the existing Kazakh model. Batchalign preserves the
distinction between verbs and auxiliaries and carries through explicit voice
features. It leaves derived stems intact when the model supplies no voice.
Rerun `morphotag` on transcripts with `kaz` in the language header to
regenerate the tiers.

## 0.10.13

`morphotag --retokenize` now writes Japanese word boundaries to the speaker
tier before attaching the matching `%mor` and `%gra` tiers. For example,
`ボールを` can become `ボール を`, with one analysis for the noun and one for
the particle. Timing bullets and transcription marks stay with the utterance.
If a proposed split would invalidate an existing word-aligned tier, Batchalign
skips that utterance.

To retag a transcript into a separate folder:

```bash
batchalign morphotag input.cha --retokenize -o tagged/
```

The Windows desktop download remains on the signed 0.10.11 installers.
The CLI is available for Windows, macOS, and Linux.

[Download Batchalign 0.10.13](https://github.com/TalkBank/batchalign/releases/tag/v0.10.13)
or [install the Python package](https://pypi.org/project/batchalign/0.10.13/).

## 0.10.10

This release includes the latest desktop runtime fixes and aligns the application
and Python package versions.

- Intel macOS runtime validation no longer mistakes Cryptography’s own library
  name for an external dependency. Runtime build errors retain their diagnostic output.
- macOS worker cleanup handles process groups that have already exited.
- Desktop validation covers Windows x86-64, macOS on Apple silicon and Intel,
  and Linux x86-64 and ARM64, including installed application checks.

The application installers are available from the [homepage](../index.md) and
[GitHub releases](https://github.com/TalkBank/batchalign/releases). Update the
Python package with:

```bash
pip install --upgrade batchalign
```

## Included from 0.10.9

- Optional [AVQI analysis](user-guide/commands/avqi.md) with
  `pip install 'batchalign[avqi]'`, paired vowel and speech inputs, mirrored
  directory matching, and CSV output.
- Pasketti engine options for [word transcription](user-guide/commands/transcribe.md)
  and [phonetic transcription](user-guide/commands/phonetic.md).
- Plain CLI headers compatible with legacy Windows output encodings.
- Clean-install AVQI checks for all five wheel platforms.
