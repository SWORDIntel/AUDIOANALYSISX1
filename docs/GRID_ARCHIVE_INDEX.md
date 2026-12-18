# Large ENF archive indexing and window extraction

The archive tool reads a large local reference once, creates a compact hourly
byte/quality index, then seeks to only the hours needed for a requested window.
It makes **no network requests**, opens no audio device and never changes the raw
archive. The existing `GridReference` limits remain **128 MiB / 2 million rows**.

This first profile deliberately supports only **unquoted ASCII, line-delimited
`Time;f60;QI`**: canonical `YYYY-MM-DD HH:MM:SS` timestamps explicitly interpreted
as UTC, `60 + raw f60/1000` absolute Hz, and quality `0` as valid. QI1, QI2 and
unknown nonempty quality values remain excluded. Other publisher formats require
an explicit future profile; the tool does not guess units, timezone or columns.
LF, CRLF, a UTF-8 header BOM and a complete final record without a newline are
supported. Timestamps must strictly increase; empty/quoted/multiline records,
malformed dates and invalid QI0 frequencies are rejected.

## Build once

The verified Colorado source is outside the repository:

```bash
BASE="$HOME/.local/state/hax/artifacts/audioanalysisx1-state-fingerprints/colorado-2024"
python -m audioanalysisx1.cli.grid_archive build \
  --source "$BASE/US_CO01.csv" --index "$BASE/date-quality.index.json" \
  --source-url 'https://osf.io/download/kbxh3/' \
  --expected-sha256 42b558632b2be6fc9e61e4b47fceef8ab2800cd0c76bd0d5f35b6c942f0e740d
```

After installation, `audioanalysisx1-grid-archive` is equivalent to the module
command. The expected hash is optional for other operator-supplied archives;
without one, the index records a self-computed hash, **not a publisher-verified
identity**. `--source-url` is recorded provenance and is never fetched.

Build hashes every source byte, validates the profile/order/QI0 values, and
records hourly offsets, first/last measurement times, row/quality counts and
per-hour SHA-256. It fails if the file changes during scanning or does not match
the supplied expected hash. Progress uses actual row counts on stderr; final
metadata is JSON on stdout. Existing index or `.part` staging files are never
overwritten. A record is at most 4096 bytes; indexes are bounded to 100,000 hourly
blocks / 16 MiB. Partition larger archives rather than removing these safeguards.

The full Colorado build produced **7,359 hourly blocks** in a **1,612,639-byte**
index, with row/quality totals matching the independent full campaign audit.
An observed clean one-hour extraction took approximately **0.14 seconds** on the
operator's machine; this is a local measurement, not a latency guarantee.

## Inspect dates and quality

```bash
python -m audioanalysisx1.cli.grid_archive summary --index "$BASE/date-quality.index.json"
python -m audioanalysisx1.cli.grid_archive list \
  --index "$BASE/date-quality.index.json" --date 2024-01-17
python -m audioanalysisx1.cli.grid_archive list \
  --index "$BASE/date-quality.index.json" --date 2024-01-17 --quality clean
```

`summary` and `list` inspect index metadata only; they do **not** establish that
the source still exists, is unchanged or is current. An absent date returns no
blocks. `clean` filters the displayed blocks, not the underlying measurements:
all observed rows must be QI0 with no missing one-second slots within that block's
observed span. First/last boundary blocks can be partial: check `complete_hour`.
A clean block need not contain enough points for a statistical comparison.

The Colorado source has continuous timestamps but **13.30% interpolated QI2**,
including a 29.54-day excluded run. The index does not relabel those rows as
measured data. See the [full campaign audit](US_STATE_ENF_FINGERPRINTS.md#full-colorado-campaign-audit).

## Extract an exact UTC interval

```bash
python -m audioanalysisx1.cli.grid_archive extract \
  --index "$BASE/date-quality.index.json" \
  --start 2024-01-17T00:00:00Z --duration 3600 --require-clean \
  --output-dir "$BASE/windows/2024-01-17-00-clean"
```

Use `--end` instead of `--duration` for an explicit exclusive end. UTC epoch
seconds or ISO8601 with an offset are accepted; naive query times are errors.
Selection is **`start <= measurement_time < end`**, including fractional query
boundaries. Requests beyond the indexed first/last source coverage fail; no
extrapolated rows are generated. Within coverage, absent slots are counted.

Every selected raw line and the original header are copied **byte-for-byte**,
including CRLF/BOM and excluded quality flags. Rows are not normalized,
interpolated, dropped or time-compressed. Default extraction can preserve a
partially/entirely masked interval for diagnostics; `reference_usable` is false
if fewer than two QI0 values remain. `--require-clean` rejects any excluded or
missing requested slot rather than silently filtering them away.

The output directory must be new. A completed extraction contains:

- `reference.csv`: the bounded raw-format window.
- `provenance.json`: completion marker, parent index/source SHA-256, child-file
  hash, requested/observed times, coverage/QI counts, validation mode and loader
  options.

Do not treat an interrupted/error directory with only `.part` files, or without
`provenance.json` status `complete`, as a completed export. Partial artifacts are
retained for inspection, never overwritten or passed off as valid output. Large
requests stop at the existing 128 MiB / 2M-row output ceilings; partition them.
All-bad windows remain diagnostic exports, not usable numerical references.

### Integrity and speed

By default extraction compares source size, inode/device, mtime and ctime to the
index, then hashes **every selected hourly byte block**, even when exporting only
part of an hour. It validates those blocks' record counts, times and quality
against the index and checks source metadata again before publication.

```bash
# Optional full-source cryptographic recheck, slower than the default seek path:
python -m audioanalysisx1.cli.grid_archive extract \
  --index "$BASE/date-quality.index.json" \
  --start 2024-01-17T00:00:00Z --end 2024-01-17T01:00:00Z \
  --verify-source --require-clean --output-dir "$BASE/windows/2024-01-17-00-rehashed"
```

A metadata-only touch causes the fast check to reject an old signature. Rebuild
the index or explicitly recheck the full checksum; the tool never silently
refreshes the index. `--verify-source` checks the complete source against its
recorded hash but does not update the old signature. Source relocation is not an
automatic fallback. Index self-digests detect accidental corruption, not hostile
re-signing or publisher authentication. Use an index you built/trust, and verify
the expected parent hash independently when stronger assurance is required.

## Existing analysis integration

The receipt's `csv_options` feed the unchanged reference loader. For the Colorado
profile, the equivalent manual CLI options are:

```bash
python -m audioanalysisx1.cli.live --source aax_call.monitor \
  --grid-region us-western --us-state CO \
  --reference "$BASE/windows/2024-01-17-00-clean/reference.csv" \
  --source-url 'https://osf.io/download/kbxh3/' \
  --delimiter ';' --timestamp-column Time --frequency-column f60 \
  --frequency-unit mHz_deviation --timezone UTC \
  --quality-column QI --valid-quality-value 0
```

This is a **2024 historical reference**, not a current-call feed. Ordinary live
capture times in another year are out of range unless comparing playback of a
known older recording with an explicitly supplied historical time offset. No
offset, date, state or caller identity is inferred by indexing. All statistics
and matches remain subject to [ENF interpretation limits](LIVE_CALL_ANALYSIS.md#interpretation-limits).
