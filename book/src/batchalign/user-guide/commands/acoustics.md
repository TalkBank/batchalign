# Measure AVQI and GeMAPS

These commands analyze recordings directly. They do not require CHAT files.
They write new CSV files and leave the recordings unchanged.

## Install the audio libraries

For a wheel installation, use:

```sh
pip install 'batchalign[acoustics]'
```

The extra pins Parselmouth 0.4.6 and openSMILE 2.6.0.
It records the analysis versions in each successful CSV row.
For source development, the Bazel runtime group includes both libraries.
The repository wrapper updates the dependency locks when `pyproject.toml` changes.

## AVQI 03.01

AVQI requires two recordings from the same speaker:

- Connected speech from an appropriate reading passage.
- A sustained vowel /a/ with at least three seconds of usable voice.

Both recordings must share a native sample rate of at least 44.1 kHz.
Select speech material using the protocol for the language and population.
The command does not select a syllable count or infer the speaker.
It uses the last three seconds of the vowel.
Stereo recordings are averaged to mono in memory.
The command rejects silent, empty, non-finite, low-rate, and mismatched-rate audio.
Do not upsample a low-rate recording to pass this check.

For one pair:

```sh
batchalign avqi speaker.cs.wav speaker.sv.wav --out avqi.csv
```

For a folder of pairs:

```sh
batchalign avqi recordings/ --out avqi.csv
```

The folder scan is recursive. Pairs must share a stem, folder, and extension.
For example, `speaker.cs.wav` pairs with `speaker.sv.wav`.
WAV, FLAC, AIF, and AIFF inputs are accepted.
An unmatched file produces an error row.

Successful rows contain AVQI, CPPS, HNR, shimmer local, shimmer dB, LTAS slope, and LTAS tilt.
Shimmer local uses percent. Shimmer dB, HNR, slope, and tilt use decibels.
The export also records the voiced-speech duration and vowel duration.
Review these durations against the collection protocol.
Scores are not clipped, and no diagnostic label is assigned.
Undefined component values cause an error, with no substitute score.

The implementation follows the numeric steps of the AVQI 03.01 Praat script.
It uses the returned LTAS trend object to measure tilt.
It applies both energy and zero-crossing checks to speech windows.

## GeMAPS and eGeMAPS

```sh
batchalign gemaps recording.wav --out gemaps.csv
batchalign gemaps recordings/ --feature-set eGeMAPSv02 --out egemaps.csv
```

The default, `GeMAPSv01b`, exports 62 recording-level functionals.
`eGeMAPSv01b` and `eGeMAPSv02` each export 88 functionals.
The CSV preserves the openSMILE feature names.
Inputs need at least one second of audio at 16 kHz or higher.
openSMILE resamples higher-rate audio to 16 kHz for analysis.
The export records both sample rates.
The command analyzes the whole recording. Select the target speaker first for conversations.

## Error handling

Each command processes all inputs and records each failure in the CSV.
Error rows contain `status=error`, an explanation, and blank numeric fields.
Any failed input makes the command exit with code 1.
An existing output path is rejected. Choose a new CSV path for another run.

## Source development

Use the repository entrypoints:

```sh
just batchalign cli avqi speaker.cs.wav speaker.sv.wav --out avqi.csv
just batchalign cli gemaps recordings/ --out gemaps.csv
just batchalign pytest -k acoustics
```

The acoustics tests use generated audio. They include a Praat reference result.
They do not establish parity on clinical recordings or validate a language-specific collection protocol.

## References

- [AVQI validation, Barsties and Maryn](https://pubmed.ncbi.nlm.nih.gov/26951063/)
- [AVQI numeric reference script](https://github.com/felixbur/nkululeko/blob/28cc11ac1f924f591439e16a1ac3f4d4feab2be0/nkululeko/avqi.py)
- [openSMILE feature sets and license](https://audeering.github.io/opensmile-python/)
- [Parselmouth source and license](https://github.com/YannickJadoul/Parselmouth)

The audio libraries retain their own licenses. They are installed as dependencies, not copied into Batchalign.
