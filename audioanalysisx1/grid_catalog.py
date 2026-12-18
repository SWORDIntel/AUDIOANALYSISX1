"""Published-source discovery and explicit grid selection, not ENF geolocation.

The catalogue contains source metadata, not bundled historical measurements.
No network calls are made when listing regions or resolving a US state.
"""

from importlib.resources import files
import json
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


_COUNTRIES = {'UK': 50, 'US': 60, 'IL': 50}
_COUNTRY_ALIASES = {
    'UK': 'UK', 'GB': 'UK', 'UNITED KINGDOM': 'UK',
    'US': 'US', 'USA': 'US', 'UNITED STATES': 'US',
    'IL': 'IL', 'ISRAEL': 'IL',
}
_STATUSES = {'verified_public_historical', 'restricted_or_request', 'no_verified_public_historical'}
_KINDS = {'historical_frequency', 'live_frequency', 'grid_topology',
          'nominal_frequency', 'generation_or_load', 'research_frequency'}
_FREQUENCY_KINDS = {'historical_frequency', 'live_frequency', 'research_frequency'}
_DISCLAIMER = (
    'Explicit region/state selection is not inferred location. States can span synchronous grids; '
    'a shared grid-frequency series does not identify a US state. Catalogue entries do not bundle '
    'measurements or guarantee historical data availability.'
)


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Grid catalogue requires nonempty {field}')


def _url(value):
    _text(value, 'URL')
    parsed = urlsplit(value)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('Grid catalogue URLs must use HTTP(S) with a hostname')


def _load_catalog():
    regions, states = {}, {}
    for filename, country in (('uk.json', 'UK'), ('us.json', 'US'), ('israel.json', 'IL')):
        resource = files('audioanalysisx1').joinpath('data', 'grid_sources', filename)
        try:
            document = json.loads(resource.read_text(encoding='utf-8'))
        except (OSError, ValueError) as exc:
            raise ValueError(f'Cannot load grid catalogue {filename}: {exc}') from exc
        if not isinstance(document, dict) or document.get('schema_version') != 1 or document.get('country_code') != country:
            raise ValueError(f'Invalid grid catalogue header: {filename}')
        if not isinstance(document.get('regions'), list) or not document['regions']:
            raise ValueError(f'Missing regions: {filename}')
        for region in document['regions']:
            if not isinstance(region, dict):
                raise ValueError('Invalid grid region record')
            for field in ('id', 'name', 'synchronous_scope'):
                _text(region.get(field), field)
            if region['id'] in regions:
                raise ValueError(f'Duplicate grid region: {region["id"]}')
            if region.get('country_code') != country or region.get('nominal_hz') != _COUNTRIES[country]:
                raise ValueError('Region country/frequency mismatch')
            if region.get('status') not in _STATUSES:
                raise ValueError('Invalid historical-reference availability status')
            if not isinstance(region.get('limitations'), list) or not isinstance(region.get('topology_urls'), list):
                raise ValueError('Regions require limitations and topology URLs')
            for limitation in region['limitations']:
                _text(limitation, 'limitation')
            for url in region['topology_urls']:
                _url(url)
            if not isinstance(region.get('sources'), list):
                raise ValueError('Region sources must be a list')
            source_ids = set()
            for source in region['sources']:
                if not isinstance(source, dict):
                    raise ValueError('Invalid source record')
                for field in ('id', 'title', 'publisher', 'checked_on', 'coverage'):
                    _text(source.get(field), field)
                if source['id'] in source_ids:
                    raise ValueError('Duplicate source ID within region')
                source_ids.add(source['id'])
                _url(source.get('url'))
                if source.get('kind') not in _KINDS or source.get('access') not in {'public', 'request', 'restricted', 'not_verified'}:
                    raise ValueError('Invalid source kind/access')
                if source.get('verification') not in {'sample_verified', 'metadata_verified', 'not_verified'}:
                    raise ValueError('Invalid source verification status')
                cadence = source.get('cadence_seconds')
                if cadence is not None and (isinstance(cadence, bool) or not isinstance(cadence, (int, float)) or not 0 < cadence < float('inf')):
                    raise ValueError('Source cadence must be positive and finite, or null')
                schema = source.get('csv')
                if schema is not None:
                    if (not isinstance(schema, dict) or schema.get('frequency_unit') not in ('Hz', 'mHz_deviation')
                            or source['verification'] != 'sample_verified' or source['kind'] not in _FREQUENCY_KINDS):
                        raise ValueError('Only sample-verified frequency CSV schemas are supported')
                    for field in ('timestamp_column', 'frequency_column'):
                        _text(schema.get(field), field)
                    if schema['timestamp_column'] == schema['frequency_column']:
                        raise ValueError('Reference CSV columns must differ')
                    delimiter = schema.get('delimiter', ',')
                    if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in '\r\n\0':
                        raise ValueError('Invalid source CSV delimiter')
                    date_format = schema.get('timestamp_format')
                    if date_format is not None and (not isinstance(date_format, str) or not date_format):
                        raise ValueError('Invalid source timestamp format')
                    quality = schema.get('quality_column')
                    if quality is not None:
                        _text(quality, 'quality_column')
                        allowed = schema.get('valid_quality_values')
                        if (quality in (schema['timestamp_column'], schema['frequency_column'])
                                or not isinstance(allowed, list) or not allowed
                                or any(not isinstance(value, str) or not value for value in allowed)):
                            raise ValueError('Invalid source quality mask')
                    zone = schema.get('timezone')
                    if zone is not None:
                        try:
                            ZoneInfo(zone)
                        except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
                            raise ValueError('Invalid source timezone') from exc
            if region['status'] == 'verified_public_historical' and not any(
                source['kind'] in {'historical_frequency', 'research_frequency'}
                and source['access'] == 'public' and source['verification'] == 'sample_verified'
                for source in region['sources']
            ):
                raise ValueError('Verified historical coverage requires an observed public frequency sample')
            regions[region['id']] = region
        if country == 'US':
            if not isinstance(document.get('us_states'), list):
                raise ValueError('US catalogue requires a state mapping')
            for state in document['us_states']:
                if not isinstance(state, dict):
                    raise ValueError('Invalid state record')
                for field in ('code', 'name', 'notes'):
                    _text(state.get(field), field)
                code = state['code']
                if len(code) != 2 or not code.isalpha() or code != code.upper() or code in states:
                    raise ValueError('Invalid or duplicate state code')
                candidates = state.get('candidate_region_ids')
                if not isinstance(candidates, list) or not candidates or len(candidates) != len(set(candidates)):
                    raise ValueError('State requires distinct candidate regions')
                if any(candidate not in regions or regions[candidate]['country_code'] != 'US' for candidate in candidates):
                    raise ValueError('State candidate must reference a known US grid')
                if not isinstance(state.get('ambiguous'), bool) or (len(candidates) > 1 and not state['ambiguous']):
                    raise ValueError('Split-state selections must disclose ambiguity')
                if not isinstance(state.get('source_urls'), list) or not state['source_urls']:
                    raise ValueError('State mapping requires topology citations')
                for url in state['source_urls']:
                    _url(url)
                states[code] = state
    return regions, states


def _country(value):
    if value is None:
        return None
    try:
        return _COUNTRY_ALIASES[value.strip().upper()]
    except (KeyError, AttributeError) as exc:
        raise ValueError('Country must be UK, US or IL (Israel)') from exc


def list_grid_regions(country=None, state=None):
    """Return source availability and candidate grids without fetching measurements."""
    country = _country(country)
    regions, states = _load_catalog()
    state_record = None
    if state is not None:
        if country not in (None, 'US'):
            raise ValueError('US state selection conflicts with country')
        country = 'US'
        value = state.strip().casefold()
        state_record = next((record for code, record in states.items()
                             if value in (code.casefold(), record['name'].casefold())), None)
        if state_record is None:
            raise ValueError(f'Unknown US state: {state}')
    selected = [region for region in regions.values()
                if (country is None or region['country_code'] == country)
                and (state_record is None or region['id'] in state_record['candidate_region_ids'])]
    return {'regions': selected, 'state_selection': state_record, 'limitations': [_DISCLAIMER]}


def select_grid_region(region_id=None, country=None, state=None):
    """Resolve an explicit selector; never guess between candidate grids."""
    if region_id is None and country is None and state is None:
        return None
    result = list_grid_regions(country, state)
    candidates = result['regions']
    if region_id is not None:
        candidates = [region for region in candidates if region['id'] == region_id]
        if not candidates:
            raise ValueError(f'Unknown grid region or conflicting country/state: {region_id}')
    if len(candidates) != 1:
        names = ', '.join(region['id'] for region in candidates)
        raise ValueError(f'Select --grid-region explicitly from: {names}')
    selection = dict(candidates[0])
    selection['state_selection'] = result['state_selection']
    selection['selection_basis'] = 'operator_supplied_not_inferred_from_audio'
    return selection


def reference_source(selection, source_id):
    """Look up an actual frequency-data source, never load/generation/topology."""
    if selection is None:
        raise ValueError('--reference-source requires a selected grid region')
    source = next((item for item in selection['sources'] if item['id'] == source_id), None)
    if source is None:
        raise ValueError(f'Unknown source {source_id!r} for {selection["id"]}')
    if source['kind'] not in _FREQUENCY_KINDS:
        raise ValueError('Selected source is not a measured frequency reference')
    if source['verification'] != 'sample_verified':
        raise ValueError('No frequency sample verified for this source; supply a custom CSV and --source-url instead')
    return source
