"""Explicit operator-provided current-feed format; no public coverage is implied."""

import json
import math
from urllib.parse import urlsplit

from .grid_reference import _timestamp


def operator_grid_feed(selection, url):
    """Use a trusted operator endpoint only when the caller explicitly supplies it."""
    from .grid_feed import GridFeedSpec

    if selection is None:
        raise ValueError('An operator feed requires an explicit, unambiguous grid selection')
    if not isinstance(url, str):
        raise ValueError('Operator feed URL must be HTTPS')
    parsed = urlsplit(url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.fragment:
        raise ValueError('Operator feed URL must be HTTPS without credentials or fragments')
    region_id, nominal = selection['id'], selection['nominal_hz']

    def decode(body):
        if len(body) > 1024 * 1024:
            raise ValueError('Operator JSON exceeds 1MiB')
        document = json.loads(body)
        if not isinstance(document, dict) or not isinstance(document.get('samples'), list):
            raise ValueError('Operator feed requires a samples list')
        if len(document['samples']) > 10000:
            raise ValueError('Operator feed exceeds 10000 samples per response')
        if document.get('region_id', region_id) != region_id or document.get('nominal_hz', nominal) != nominal:
            raise ValueError('Operator feed region/nominal frequency conflicts with selection')
        if document.get('frequency_unit', 'Hz') != 'Hz':
            raise ValueError('Operator feed requires absolute Hz')
        samples = []
        for record in document['samples']:
            if not isinstance(record, dict) or 'timestamp' not in record or isinstance(record['timestamp'], bool):
                raise ValueError('Every operator record requires a publisher measurement timestamp')
            timestamp = _timestamp(record['timestamp'])
            valid = record.get('valid', True)
            if not isinstance(valid, bool):
                raise ValueError('Operator valid flag must be boolean')
            frequency = record.get('frequency_hz')
            if valid:
                if (isinstance(frequency, bool) or not isinstance(frequency, (int, float))
                        or not math.isfinite(frequency) or abs(frequency - nominal) > 5):
                    raise ValueError('Operator frequency must be finite absolute Hz near selected nominal')
                frequency = float(frequency)
            else:
                frequency = None
            samples.append((timestamp, frequency))
        return sorted(samples)

    return GridFeedSpec(
        id='operator-json', region_id=region_id, nominal_hz=nominal, url=url,
        poll_seconds=5, max_age_seconds=30, decode=decode,
        timestamp_basis='operator-supplied measurement UTC; not independently verified',
        limitations=(
            'Operator-provided endpoint, not verified published regional coverage.',
            'Region, clock accuracy, source identity and measurement quality require independent validation.',
            'Receipt time is never substituted for missing measurement timestamps.',
        ),
    )
