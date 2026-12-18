"""Bounded public checks: no current frequency measurement feed verified.

No network I/O on import. HTTP metadata/receipt clocks are not measurement time.
Historical campaigns are never promoted to current coverage.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .grid_feed import GridFeedSpec


FEEDS: tuple[GridFeedSpec, ...] = ()

NOTES: dict[str, list[str]] = {'il-national': ['No verified official public current 50 Hz feed in this bounded check. Noga '
                 'English portal returned 403; IEC HTTP 200 was an application shell, not a '
                 'timestamped frequency payload. This is not a finding that no feed exists.']}


VERIFICATION: list[dict] = [{'region_id': 'il-national',
  'url': 'https://www.noga-iso.co.il/en/',
  'checked_utc': '2026-12-17T10:07:06.059005+00:00',
  'http_status': 403,
  'latency_seconds': 0.312,
  'schema': 'blocked',
  'observation': 'The request is blocked; no measurement schema.',
  'measurement_timestamp_utc': None,
  'frequency_hz': None,
  'freshness_seconds': None,
  'timestamp_basis': 'unverified', 'limitations': ['No verified publisher measurement/time pair.'],
  'quality': 'unverified',
  'timezone': 'unverified',
  'current_feed_verified': False,
  'evidence_file': 'noga-en.json'},
 {'region_id': 'il-national',
  'url': 'https://www.iec.co.il/',
  'checked_utc': '2026-12-17T10:07:06.494503+00:00',
  'http_status': 200,
  'latency_seconds': 0.86,
  'schema': 'application_shell_excerpt',
  'observation': 'Angular application shell, no timestamped frequency observed. No authenticated '
                 'app endpoints probed.',
  'measurement_timestamp_utc': None,
  'frequency_hz': None,
  'freshness_seconds': None,
  'timestamp_basis': 'unverified', 'limitations': ['No verified publisher measurement/time pair.'],
  'quality': 'unverified',
  'timezone': 'unverified',
  'current_feed_verified': False,
  'evidence_file': 'iec-home.json'}]
