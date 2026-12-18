# US state ENF fingerprints: evidence and collection plan

Checked **2026-12-17**. **No independently validated state-specific fingerprint was
established.** Nine states have measured-site research leads; the other 41 states
and DC have explicit evidence gaps in this bounded source review. This does not
mean that finer-than-interconnection ENF localization is impossible or that no
other datasets exist. It means there is not yet a reproducible 51-jurisdiction
classifier in this project.

Machine-readable inventory:
`audioanalysisx1/data/grid_sources/us_state_fingerprints.json`, schema version 1,
`scope: research_not_validated_classifier`. The runtime catalogue loader explicitly
loads only UK/US/Israel catalogues; this extra file is research metadata, not a new
live provider or classification API. No recordings, probabilities, learned models,
new dependencies or state frequency constants are bundled.

## What is actually spatial in ENF?

Dominant low-frequency ENF variation is shared across a synchronous grid, but
instantaneous local frequency, disturbances and phase are not necessarily identical
everywhere. Political borders do not generate electrical discontinuities. Three
problems must be kept separate:

1. **Grid-of-recording:** identify independent synchronous systems from a frequency
   trace/statistical features. Several US states can share that result.
2. **Within-grid localization:** compare a query with simultaneous, time-aligned,
   geographically labelled reference stations, exploiting small spatial residuals
   or event propagation. This can yield a feasible region, not necessarily a state.
3. **A state classifier from one voice trace:** establish stable, discriminative
   features that transfer across dates, devices, buildings and same-grid states.
   Neither a nominal 60 Hz tone nor one state-labelled reference establishes this.

A 120 Hz harmonic may carry mains variation; its nominal value is not a location
fingerprint. Local harmonic amplitudes/phase and distribution power-quality traits
are worth testing, but can identify an appliance, feeder, coupling path or recorder
instead of geography. Unknown audio sample clocks and codec paths can contaminate
precisely the small differences needed for localization.

## Evidence-backed methods

### 1. Direct US within-grid measurements and anchor matching

Garg, Hajj-Ahmad and Wu, **Geo-location estimation from Electrical Network Frequency
signals**, ICASSP 2013 ([DOI](https://doi.org/10.1109/ICASSP.2013.6638180),
[author-hosted paper](https://www.ece.umd.edu/~minwu/public_paper/Conf13/1305_ENFLocalize_icassp13.pdf)).
The full author PDF was inspected, not just its abstract.

- Section 3.2 reports **10 hours of simultaneous mains recordings** in College
  Park, Maryland; Princeton, New Jersey; and Atlanta, Georgia.
- Section 3.3 expands to **five locations over four hours**, adding Champaign,
  Illinois and Raleigh, North Carolina. The text says Raleigh, while the Fig. 5(b)
  caption says Chapel Hill. Preserve this discrepancy; no exact NC sensor address
  or city correction is justified here.
- ENF estimates every **one second** are high-pass filtered by subtracting a
  smoothed sequence; correlations are compared over non-overlapping **10-minute**
  segments. Sections 3.4/4 use anchor comparisons and half-plane intersections.
- The evaluation measures the fraction of feasible-region estimates containing
  the actual query city, not 51-state classification or recording-location proof.
  Its headline accuracy must not be presented as this application's accuracy.
- The paper explicitly studies favorable high-SNR **power/mains** signals and
  identifies noisy multimedia and reliable one-second ENF extraction as challenges.
  The five sites are not five independently validated state fingerprints.
- No calendar measurement dates or downloadable raw campaigns were established
  from the paper. **2013 is the publication year**, not a fabricated capture date.

This is concrete evidence for finer-than-interconnection research. It does **not**
justify reusing the existing `GridReference` Pearson/RMSE comparison as the paper's
localizer: that importer compares one supplied reference at supplied UTC times;
it has no multi-anchor spatial residual, phase, topology or uncertainty model.
No localizer was implemented because no suitable synchronized local sample set
was found for reproduction and independent validation.

### 2. Disturbance propagation and phase

The primary [FNET/GridEye description](https://fnetpublic.utk.edu/) describes
GPS-synchronized frequency, phase angle and voltage measurements at ordinary 120 V
outlets, including event location, local inertia and electromechanical propagation
research. Its [sample events](https://fnetpublic.utk.edu/sample_events.html) include
2011 events with plots/location estimates, not a continuous open state archive.

**Disturbance location determination based on electromechanical wave propagation in
FNET/GridEye: a distribution-level wide-area measurement system**
([DOI](https://doi.org/10.1049/iet-gtd.2016.1851)) explicitly uses wide-area
synchrophasor measurements to locate disturbances and estimate propagation-speed
distribution. The publisher-deposited abstract was checked via Crossref; full
experimental event/sensor records were not verified here.

Locating a disturbance source is not automatically locating a recorder sensing it.
A recording-origin method needs known stations, simultaneous arrivals, adequate
clock precision, an event/propagation model and independent tests of query location.
Absolute synchronized mains phase is different from frequency or arbitrary phase
in an audio file. A voice recording need not preserve either observable.

The FNET page's **cities where FDR hosts are needed** are explicitly planning lists
for new/replacement hosts. They are not evidence that active sensors, labelled
archives, historical dates or state-specific fingerprints exist at those cities.
Consortium event-site access is described; continuous per-site raw history must be
requested and its permissions, retention, coordinates and calibration verified.

### 3. Short-timescale spatial statistics

**Spatio-temporal complexity of power-grid frequency fluctuations**
([DOI](https://doi.org/10.1088/1367-2630/ac08b3)) reports measured synchronous
**Nordic-grid** locations with distinct fluctuation/superstatistical behavior,
including timescales below two seconds. The publisher-deposited abstract was
checked via Crossref. This supports spatial research, but supplies neither US-state
labels nor evidence that the same statistics remain discriminative across seasons,
recorders or local control changes. One-second average metadata alone cannot
establish subsecond arrival-time or phase precision.

### 4. Grid classification, local harmonics and confounds

- **ENF-Based Region-of-Recording Identification for Media Signals**
  ([DOI](https://doi.org/10.1109/TIFS.2015.2398367)): the indexed abstract explicitly
  describes identifying the **power grid** without concurrent references, including
  adaptation to noise conditions. It does not establish a US-state classifier.
- **Application of Electrical Network Frequency of Digital Recordings for
  Location-Stamp Verification** ([DOI](https://doi.org/10.3390/app9153135)) describes
  statistical/signal features and SVMs on power/audio from grid locations across
  the world. Crossref abstract checked; publisher returned HTTP 403. Full-paper
  state-level results were not inspected or inferred from the title.
- **Location Identification Using Power and Audio Data Based on Temporal Variation
  of Electric Network Frequency and Its Harmonics**
  ([DOI](https://doi.org/10.1109/WIECON-ECE.2018.8783110)): indexed abstract describes
  spectro-temporal ENF/harmonic features and **nine grids in different countries**.
  Grid-level results cannot be relabelled as state-level validation.
- **Recording device identification by ENF harmonics power analysis**
  ([DOI](https://doi.org/10.1016/j.forsciint.2019.110100)) was verified bibliographically
  only: its title identifies device discrimination as a relevant confound. No
  detailed method/result is claimed without its full text or abstract.

## Actual US reference-site leads and dates

The [Power-grid frequency database](https://power-grid-frequency.org/database/)
[metadata](https://power-grid-frequency.org/assets/files/example_metadata_various_campaigns_python.json)
was inspected using bounded HTTP ranges. Its campaign identifiers are not proof
of unique sensors or state-exclusive behavior. Metadata publication **2026-08-24**
is distinct from the measurement dates below.

| State / measurement ID | Locality in metadata | Measurement range (UTC) | Existing catalogue source / public file |
| --- | --- | --- | --- |
| CO / `US_CO01` | Boulder, Colorado | 2024-01-16 23:38:35–2024-11-18 13:25:34 | Not in runtime catalogue; [US_CO01.csv](https://osf.io/download/kbxh3/) |
| FL / `US_FL01` | Florida; city not supplied | 2023-06-18 02:31:20–2023-07-06 15:26:08 | `us-pgf-florida-2023`; [CSV](https://osf.io/download/w8x9b/) |
| UT / `US_UT01` | Salt Lake City, Utah | 2019-05-19 02:54:06–2019-05-25 11:58:16 | `us-pgf-utah-2019`; [CSV](https://osf.io/8rp4v/download) |
| TX / `US_TX01` | College Station, Texas | 2019-05-15 04:35:36–2019-05-16 15:03:56 | `us-pgf-texas-2019-01`; [CSV](https://osf.io/t5wxz/download) |
| TX / `US_TX02` | College Station, Texas | 2019-05-20 07:21:15–2019-05-23 23:59:58 | `us-pgf-texas-2019-02`; [CSV](https://osf.io/zngy8/download) |

**New lead beyond the existing three-state campaigns:** the Colorado
[file manifest](https://api.osf.io/v2/files/6a011a15d2b21bda96790083/) identifies
`US_CO01.csv`, OSF GUID `kbxh3`, **1,110,495,125 bytes**. The initial survey
retrieved a **2048-byte HTTP 206 sample**. After explicit operator approval, the
complete file was downloaded and audited on **2026-12-17**. It begins:

```text
Time;f60;QI
2024-01-16 23:38:35;-22.203218999997887;0
2024-01-16 23:38:36;-25.560452999997096;0
```

Values are mHz deviations, not absolute Hz: use `60 + value/1000`, UTC and quality
0 only, preserving masks/provenance. The metadata's misleading “Frequency derivative
in mHz” wording is addressed by the database descriptor and the existing
[US sources document](GRID_US_SOURCES.md). The complete file's byte count and
SHA-256 **match the fresh OSF manifest**:
`42b558632b2be6fc9e61e4b47fceef8ab2800cd0c76bd0d5f35b6c942f0e740d`.
This verifies bytes against publisher metadata, not measurement authenticity,
exact coordinates, sensor calibration or state specificity.

### Full Colorado campaign audit

The streaming audit processed **26,488,020 rows**, confirming the published UTC
start/end and uninterrupted one-second timestamp spacing, with no duplicate,
backward or unparseable timestamps. Data quality is not uninterrupted:

- **22,964,360 QI0 rows (86.6972%)** are eligible measured observations.
- **3,523,660 QI2 rows (13.3028%)** were already interpolated and remain excluded.
- The longest excluded run is **2,552,058 consecutive one-second rows**, about
  **29.54 days**. Continuous timestamps must not be mistaken for independent data.
- No QI0 nonfinite/out-of-range frequency values were found. QI0 absolute frequency
  ranges from **59.835881882 to 60.089570823 Hz**, with sample-weighted mean
  **59.9998279812 Hz** and population standard deviation **0.0181471919 Hz**.
  These are campaign statistics, not validated state fingerprints.

The full file, manifest, native checksum receipt, transfer headers/log, streaming
audit (`full-audit/audit.json`) and per-day quality summary (`daily-quality.csv`)
are retained under
`~/.local/state/hax/artifacts/audioanalysisx1-state-fingerprints/colorado-2024/`.
The first complete UTC hour, **2024-01-17 00:00:00–01:00:00 (exclusive)**, was
exported to `full-audit/US_CO01_first_complete_hour.csv` and all **3,600** points
successfully imported using the existing `GridReference` loader. It is a derived
CSV (LF reserialization), not a byte-identical slice; its SHA-256 is
`5fe099bc406a4fa9742588a4e4b9df345e157fb017fe69aefc98ff7338bd7e57`.
Import parameters: `delimiter=';'`, `timestamp_column='Time'`,
`frequency_column='f60'`, `frequency_unit='mHz_deviation'`, `timezone='UTC'`,
`quality_column='QI'`, `valid_quality_values=['0']`, `nominal_hz=60`.
The importer ceilings were not weakened to load a gigabyte at once. A self-check
against that same reference verifies plumbing only, not an independent match.
The 2024 archive is not a current-call reference.

A [date/quality index and bounded extraction CLI](GRID_ARCHIVE_INDEX.md) now covers
all **7,359 hourly blocks** in a **1,612,639-byte** local index
(`colorado-2024/date-quality.index.json`). It checks selected block hashes and
preserves QI masks; optional full-source rehashing is available. Indexing does not
change the state-fingerprint evidence status.

CO 2024 and UT 2019 are different-date Western-grid sites, not a simultaneous
within-grid pair. FL 2023 supplies no overlapping Eastern peer in this inventory.
The two TX campaigns do not overlap and share a city label; neither establishes
coverage of Texas's Eastern/Western portions. Their overlap in time with UT would
compare different interconnections, not identify within-grid state geography.
No campaign covers current calls or arbitrary past dates.

## All 50 states and DC: explicit evidence/gap inventory

`research_candidate` means measured site evidence, **not state discrimination**.
`not_established` means no state-labelled measured evidence verified in the bounded
shared source set, **not evidence of nonexistence**. There are zero
`verified_state_specific` entries. These are not 51 exhaustive individual literature
searches. Existing `us.json` names/candidate IDs are copied unchanged; same-grid
states remain confusable, and local/isolated systems need actual utility provenance.

The five `garg2013-*` identifiers below are local bibliography keys, not invented
physical sensor IDs; actual paper recorder identifiers and calendar dates are null.
`pgf-*` keys refer to the published measurement campaign IDs in the table above.

| Code | Jurisdiction | Existing candidate grids | Status | Measured-site leads |
| --- | --- | --- | --- | --- |
| AL | Alabama | `us-eastern` | `not_established` | No verified labelled lead |
| AK | Alaska | `us-alaska` | `not_established` | No verified labelled lead |
| AZ | Arizona | `us-western` | `not_established` | No verified labelled lead |
| AR | Arkansas | `us-eastern` | `not_established` | No verified labelled lead |
| CA | California | `us-western` | `not_established` | No verified labelled lead |
| CO | Colorado | `us-western` | `research_candidate` | `pgf-us_co01` |
| CT | Connecticut | `us-eastern` | `not_established` | No verified labelled lead |
| DE | Delaware | `us-eastern` | `not_established` | No verified labelled lead |
| DC | District of Columbia | `us-eastern` | `not_established` | No verified labelled lead |
| FL | Florida | `us-eastern` | `research_candidate` | `pgf-us_fl01` |
| GA | Georgia | `us-eastern` | `research_candidate` | `garg2013-ga` |
| HI | Hawaii | `us-hawaii` | `not_established` | No verified labelled lead |
| ID | Idaho | `us-western` | `not_established` | No verified labelled lead |
| IL | Illinois | `us-eastern` | `research_candidate` | `garg2013-il` |
| IN | Indiana | `us-eastern` | `not_established` | No verified labelled lead |
| IA | Iowa | `us-eastern` | `not_established` | No verified labelled lead |
| KS | Kansas | `us-eastern` | `not_established` | No verified labelled lead |
| KY | Kentucky | `us-eastern` | `not_established` | No verified labelled lead |
| LA | Louisiana | `us-eastern` | `not_established` | No verified labelled lead |
| ME | Maine | `us-eastern` | `not_established` | No verified labelled lead |
| MD | Maryland | `us-eastern` | `research_candidate` | `garg2013-md` |
| MA | Massachusetts | `us-eastern` | `not_established` | No verified labelled lead |
| MI | Michigan | `us-eastern` | `not_established` | No verified labelled lead |
| MN | Minnesota | `us-eastern` | `not_established` | No verified labelled lead |
| MS | Mississippi | `us-eastern` | `not_established` | No verified labelled lead |
| MO | Missouri | `us-eastern` | `not_established` | No verified labelled lead |
| MT | Montana | `us-eastern`, `us-western` | `not_established` | No verified labelled lead |
| NE | Nebraska | `us-eastern`, `us-western` | `not_established` | No verified labelled lead |
| NV | Nevada | `us-western` | `not_established` | No verified labelled lead |
| NH | New Hampshire | `us-eastern` | `not_established` | No verified labelled lead |
| NJ | New Jersey | `us-eastern` | `research_candidate` | `garg2013-nj` |
| NM | New Mexico | `us-eastern`, `us-western` | `not_established` | No verified labelled lead |
| NY | New York | `us-eastern` | `not_established` | No verified labelled lead |
| NC | North Carolina | `us-eastern` | `research_candidate` | `garg2013-nc` |
| ND | North Dakota | `us-eastern` | `not_established` | No verified labelled lead |
| OH | Ohio | `us-eastern` | `not_established` | No verified labelled lead |
| OK | Oklahoma | `us-eastern` | `not_established` | No verified labelled lead |
| OR | Oregon | `us-western` | `not_established` | No verified labelled lead |
| PA | Pennsylvania | `us-eastern` | `not_established` | No verified labelled lead |
| RI | Rhode Island | `us-eastern` | `not_established` | No verified labelled lead |
| SC | South Carolina | `us-eastern` | `not_established` | No verified labelled lead |
| SD | South Dakota | `us-eastern`, `us-western` | `not_established` | No verified labelled lead |
| TN | Tennessee | `us-eastern` | `not_established` | No verified labelled lead |
| TX | Texas | `us-eastern`, `us-western`, `us-texas` | `research_candidate` | `pgf-us_tx01`, `pgf-us_tx02` |
| UT | Utah | `us-western` | `research_candidate` | `pgf-us_ut01` |
| VT | Vermont | `us-eastern` | `not_established` | No verified labelled lead |
| VA | Virginia | `us-eastern` | `not_established` | No verified labelled lead |
| WA | Washington | `us-western` | `not_established` | No verified labelled lead |
| WV | West Virginia | `us-eastern` | `not_established` | No verified labelled lead |
| WI | Wisconsin | `us-eastern` | `not_established` | No verified labelled lead |
| WY | Wyoming | `us-western` | `not_established` | No verified labelled lead |


MT, NE, SD and NM retain Eastern/Western candidates; TX retains Eastern, Western
and ERCOT. AK and HI IDs are **area umbrellas** over independent local/island
systems, not statewide synchronous references. DC is not electrically separated
from neighboring Eastern-grid states. See [topology caveats](GRID_US_SOURCES.md).

## Practical plan to fill the gaps and test state specificity

1. **Obtain a real sensor manifest and legal data access.** Ask FNET/GridEye for
   active/historical station IDs, locality/subgrid, date ranges, clock/phase
   accuracy, cadence, quality flags, calibration and permitted raw-history access.
   The contact route is a lead, not guaranteed archive access. Confirm open-dataset
   coordinates, licenses and sensor provenance; never infer active sites from hosts
   needed or researchers' institutional affiliations.
2. **Collect simultaneous spatial controls, not one logger per state.** Multiple
   towns, buildings/feeders and devices in every candidate state, including DC and
   same-grid cross-border pairs, are necessary to separate within-state from
   between-state variation. Add actual utility/subgrid labels for boundary states,
   AK and each HI island. Include load/season/topology changes and negative controls
   for local appliance/inverter contamination. No actual user calls are required.
3. **Preserve the observable needed by the method.** Synchronized frequency traces
   can test the published residual method; propagation/phase work additionally
   needs timing precision suited to measured delays and calibrated phase/waveform
   metadata. Keep raw data/quality and averaging details, not only smoothed means.
   Validate clocks independently; one-second timestamp strings do not imply phase
   synchronization. Known-origin test recordings must measure the complete
   device, coupling, sample-clock and codec transfer path.
4. **Reproduce before proposing production APIs.** First implement the published
   mains residual comparison on legitimately available simultaneous labelled data,
   preserving its filter, window and anchor assumptions. Then evaluate sufficient
   audio ENF and the deployed short-window/voice path separately. Existing isolated
   sample rows can test import/normalization but cannot validate spatial inference.
5. **Use grouped independent validation.** Hold out whole sites, devices, days and
   seasons; no overlap of training/test windows or shared audio copies. Evaluate
   against same-grid states and clock/device/appliance controls. Learn any spatial
   distance relationship only from training data; topology and electrical distance
   need not equal straight-line distance. Report per-state confusion and unknowns,
   timing uncertainty, localization-region coverage and area; never treat a large
   region containing the true city as precise geolocation.
6. **Only then assess the state-specific label.** A reproducible discriminative
   model/reference must survive independent times/devices/sites and competing
   states. If the feasible region straddles a border, ENF is absent/contaminated or
   controls fail, abstain. A validated local station match is still not evidence
   that a political state has one unique, stable frequency signature.

## Evidence retention and validation boundaries

`~/.local/state/hax/artifacts/audioanalysisx1-state-fingerprints/` contains bounded
HTTP evidence, campaign ranges, Colorado folder/file/sample manifests, deposited
abstract records, the author paper/text and `VERIFICATION.md`. The 159,899-byte PDF
SHA-256 is `8d1170e1d3b0d57c6bcefd5663937dc7c6b4f357cb4984a485671eced9125d65`.
Other FL/UT/TX sample evidence is retained under
`~/.local/state/hax/artifacts/audioanalysisx1-regions/us/` from the existing catalogue
investigation. Those leading samples are not whole-campaign audits.

Public search returned a DuckDuckGo 403 challenge; direct primary URLs and scholarly
metadata were used without access bypass. Crossref/OpenAlex provide deposited or
indexed abstracts, not independent replication. An initially guessed Nature DOI
resolved to an unrelated physics article and was excluded; failed/partial probes
are explicitly not research evidence. The initial survey did not bulk-download
campaigns; the subsequent explicitly approved full Colorado download/audit is
recorded above. No user audio was captured.

`tests/test_us_state_fingerprints.py` checks packaged JSON coverage, candidate-map
consistency, statuses, site/date provenance and the new observed Colorado importer
sample offline. These are deterministic **consistency/import tests**, not real-world
classification accuracy, phase preservation or localization validation.
