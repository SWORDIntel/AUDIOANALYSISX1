# UK frequency references

Checked 2026-12-17. Catalogue IDs: `uk-gb` and `uk-ni`, both nominal 50 Hz.
These are distinct synchronous grids: UK coverage must not mean GB-only.
Nominal 50 Hz / 100 Hz harmonic detection is not historical matching or proof of location.

## Great Britain — verified public historical frequency

Source ID: `neso-gb-historical-frequency`.
[NESO system frequency dataset](https://api.neso.energy/api/3/action/package_show?id=system-frequency-data)
contains monthly GB frequency resources. The
[January 2014 resource metadata](https://api.neso.energy/api/3/action/resource_show?id=0cd6ff2e-62ca-4fbf-8417-18b3539530e6)
explicitly describes one-second historical GB frequency. A bounded
[12-row API sample](https://api.neso.energy/api/3/action/datastore_search?resource_id=0cd6ff2e-62ca-4fbf-8417-18b3539530e6&fields=dtm,f&include_total=false&limit=12)
returned consecutive samples from `2014-01-01T00:00:00` through `00:00:11`.
Schema: timestamp `dtm`, frequency `f`, unit Hz. **Timezone is undocumented in the
inspected values/metadata**: catalogue timezone is null, not an assumed UTC or
Europe/London. Obtain a verified timestamp convention before matching. Completeness,
continuity and the latest available archive month were not audited. The source URL
is a specific monthly CSV, not an automatically updated full-history download.
A 512-byte HTTP 206 range request confirmed its `dtm,f` header, but the raw CSV
uses non-ISO timestamps such as `01/01/2014 00:00:00`, unlike the API's ISO values.
A further final-512-byte HTTP 206 sample verified `31/01/2014 23:59:42` through
`23:59:59`, establishing day-first order for this resource. Selecting this source
now supplies `%d/%m/%Y %H:%M:%S` to the shared importer; timezone still requires an
explicit verified interpretation. For API-normalized ISO/epoch exports, use
`--timestamp-format iso` to override the raw publisher format.

## Northern Ireland — historical sample not verified

Source ID: `eirgrid-soni-all-island-frequency`.
The [EirGrid/SONI All Island frequency dashboard](https://www.smartgriddashboard.com/all/frequency/)
says frequency is shown at **five-second intervals**, with nominal 50 Hz.
Its [about page](https://www.smartgriddashboard.com/all/about/) describes Ireland,
Northern Ireland and All Island views, date controls and CSV downloads. These
features do not establish a verified historical frequency export, archive depth,
CSV schema or timezone. No such sample was obtained in this bounded audit; a
legacy service candidate returned HTTP 503. This is **no verified public historical
data**, not a claim that none exists. Contact SONI/EirGrid for a suitable archive.
Demand, generation and fuel-mix series are not frequency reference substitutes.

SONI's [North South Interconnector page](https://www.soni.ltd.uk/community/projects-in-your-area/north-south-interconnector)
describes the existing Northern Ireland/Ireland interconnector. NI belongs to the
Ireland synchronous grid, not the GB NESO frequency area. Never silently substitute
GB history for NI. Neither national labels nor a correlated grid trace establish a
recording's precise location, and independent/backup/islanded supplies can differ.

Research was bounded; no monthly archive bulk download, capture/model change or new
service was needed. Evidence, sample responses and access limitations are retained
under `~/.local/state/hax/artifacts/audioanalysisx1-regions/uk/`.
