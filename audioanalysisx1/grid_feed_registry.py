"""Explicit, offline discovery of verified current-frequency feed adapters.

Availability here means a parser/preset exists, not that a remote feed is fresh.
Only a requested collection/probe performs network I/O.
"""

from importlib import import_module

from .grid_catalog import list_grid_regions


_PROVIDER_MODULES = ('grid_feeds_uk', 'grid_feeds_us', 'grid_feeds_israel')


def _providers():
    from .grid_feed import GridFeedSpec

    regions = {region['id']: region for region in list_grid_regions()['regions']}
    specs, notes, verification = {}, {}, []
    for name in _PROVIDER_MODULES:
        provider = import_module(f'audioanalysisx1.{name}')
        for spec in provider.FEEDS:
            if not isinstance(spec, GridFeedSpec) or spec.id in specs:
                raise ValueError('Invalid or duplicate grid feed preset')
            region = regions.get(spec.region_id)
            if region is None or region['nominal_hz'] != spec.nominal_hz:
                raise ValueError('Grid feed region/nominal frequency conflict')
            specs[spec.id] = spec
        for region_id, values in provider.NOTES.items():
            if region_id not in regions or not isinstance(values, (tuple, list)) or any(not isinstance(value, str) for value in values):
                raise ValueError('Invalid grid feed availability notes')
            notes.setdefault(region_id, []).extend(values)
        verification.extend(provider.VERIFICATION)
    return specs, notes, verification


def feed_metadata(spec):
    """JSON-safe source identity; receiving data does not certify its origin."""
    return {
        'id': spec.id, 'region_id': spec.region_id, 'nominal_hz': spec.nominal_hz,
        'url': spec.url, 'poll_seconds': spec.poll_seconds, 'max_age_seconds': spec.max_age_seconds,
        'timestamp_basis': spec.timestamp_basis, 'limitations': list(spec.limitations),
    }


def list_grid_feeds(country=None, state=None, region_id=None):
    catalogue = list_grid_regions(country, state)
    specs, notes, verification = _providers()
    regions = catalogue['regions']
    if region_id is not None:
        regions = [region for region in regions if region['id'] == region_id]
        if not regions:
            raise ValueError('Unknown grid region or conflicting country/state selection')
    result = []
    selected_ids = {region['id'] for region in regions}
    for region in regions:
        feeds = [feed_metadata(spec) for spec in specs.values() if spec.region_id == region['id']]
        result.append({
            'id': region['id'], 'name': region['name'], 'country_code': region['country_code'],
            'nominal_hz': region['nominal_hz'], 'feeds': feeds,
            'availability': 'preset_available_not_polled' if feeds else 'no_verified_current_feed',
            'notes': notes.get(region['id'], []),
        })
    return {
        'regions': result, 'state_selection': catalogue['state_selection'],
        'verification': [item for item in verification
                         if item.get('region_id') in selected_ids
                         or selected_ids.intersection(item.get('region_ids', []))],
        'limitations': catalogue['limitations'] + [
            'Freshness requires a successful current poll and publisher measurement timestamps; '
            'HTTP success, receipt time or a verified historical sample do not establish a live feed.'
        ],
    }


def select_grid_feed(selection, feed_id):
    if selection is None:
        raise ValueError('--grid-feed/--feed requires an explicit, unambiguous grid selection')
    specs, _, _ = _providers()
    spec = specs.get(feed_id)
    if spec is None:
        raise ValueError(f'Unknown/unverified current grid feed: {feed_id}; use --list-grid-feeds')
    if spec.region_id != selection['id'] or spec.nominal_hz != selection['nominal_hz']:
        raise ValueError('Current grid feed conflicts with the selected region')
    return spec
