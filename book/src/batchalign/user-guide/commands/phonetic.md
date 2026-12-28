# Add acoustic phonetic transcription

Use `phonetic` to add observed IPA to the `%pho` tier of a timed CHAT transcript.
Place matching audio beside the transcript, or pass a separate media directory
with `--media`. Batchalign skips utterances without timing bullets.

```bash
batchalign phonetic transcripts/ -o phonetic/
```

The default engine is PhoneticXeus. Adjacent utterances share approximately
20-second inference windows. Reference pronunciations help assign the recognized
phones to transcript words; they do not replace observed speech with a canonical
pronunciation. Unresolved words receive `…`.

## Compare with a hand transcription from Phon

Use `-o` as shown above to keep the original files in a separate folder.
On a timed utterance with `%xmodsyl`, `%xphosyl`, `%xphoaln` or `%xphoint`,
Batchalign moves the original `%pho` to `%xpho` when the acoustic transcription
is ready. For example, the output for one word might contain both lines.

```chat
%xpho:	tep
%pho:	tap
```

If you already renamed the hand transcription to `%xpho`, Batchalign keeps it
and fills in the missing `%pho`. It leaves existing `%pho` lines alone when
the utterance has both tiers, has no Phon annotations, or the file already
has a Batchalign `phonetic` processing comment.

The original syllable, alignment and interval tiers still describe the hand
transcription. Only `phonetic` skips checks that compare those tiers with
the new `%pho` (E738, E741, E745 and E746). CHATTER and other commands can
still flag these differences. Checks on the `%mod` side and on interval
timing remain active.

## Pasketti for English speech

```bash
batchalign phonetic transcripts/ -o phonetic/ --engine pasketti
```

This selects
[pasketti-phonetic](https://huggingface.co/drivendata/pasketti-phonetic), an
English child-speech WavLM CTC model. It processes utterances separately,
resamples audio to 16 kHz, and runs in full precision. Install
`batchalign[phonetic]` for local inference dependencies. Model weights download
on first use.

This is separate from `transcribe --engine pasketti`, which selects
[pasketti-word](https://huggingface.co/drivendata/pasketti-word) to produce a
word transcript. Review both models' output against the recording.

## Pronunciation overrides and memory

```bash
batchalign phonetic transcripts/ -o phonetic/ --pronunciations words.csv --force-cpu --batch-size 1
```

The optional UTF-8 CSV has a `word,ipa` header, followed by overrides such as
`wug,wʌɡ`. Overrides affect the reference used for phone ownership, not the
recognized phones. The default model batch size is 1 on CPU and 2 on CUDA.
Reduce `--batch-size` if model batches exceed available memory.

See [CLI reference](../cli-reference.md#phonetic) for options.
