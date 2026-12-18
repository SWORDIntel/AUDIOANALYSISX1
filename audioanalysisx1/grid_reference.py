"""Bounded, provenance-bearing historical grid-frequency comparisons.

CSV data is operator-supplied; no download, offset search, probability, location
inference or proof of recording time is performed. A correlation is only a
comparison at the supplied UTC window-center times. Codec distortion and speech
peaks can invalidate the measured series even when a correlation is high.
"""

import csv
from datetime import datetime, timezone as utc_timezone, tzinfo
import hashlib
import io
import math
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np


_UTC = utc_timezone.utc
_MAX_BYTES = 128 * 1024 * 1024
_MAX_ROWS = 2_000_000


def _timestamp(value, zone=None, timestamp_format=None):
    if isinstance(value, datetime):
        stamp = value
    elif timestamp_format is not None:
        try:
            stamp = datetime.strptime(str(value).strip(), timestamp_format)
        except ValueError as exc:
            raise ValueError(f"timestamp does not match {timestamp_format!r}: {value!r}") from exc
    else:
        try:
            result = float(value)
        except (TypeError, ValueError):
            try:
                stamp = datetime.fromisoformat(str(value).strip().replace('Z', '+00:00'))
            except ValueError as exc:
                raise ValueError(f"invalid timestamp: {value!r}") from exc
        else:
            if not math.isfinite(result):
                raise ValueError("timestamps must be finite")
            return result
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        if zone is None:
            raise ValueError("naive timestamps require an explicit timezone")
        first = stamp.replace(tzinfo=zone, fold=0)
        second = stamp.replace(tzinfo=zone, fold=1)
        if first.utcoffset() != second.utcoffset():
            raise ValueError("ambiguous/nonexistent local time; supply an explicit UTC offset")
        if first.astimezone(_UTC).astimezone(zone).replace(tzinfo=None) != stamp:
            raise ValueError("nonexistent local timestamp")
        stamp = first
    result = stamp.timestamp()
    if not math.isfinite(result):
        raise ValueError("timestamps must be finite")
    return result


def _frequency_hz(value, nominal_hz, frequency_unit='Hz'):
    """Shared conversion/validation for bounded CSV and indexed archive readers."""
    try:
        frequency = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError('invalid grid frequency') from exc
    if frequency_unit == 'mHz_deviation':
        frequency = nominal_hz + frequency / 1000
    elif frequency_unit != 'Hz':
        raise ValueError('frequency_unit must be Hz or mHz_deviation')
    if not math.isfinite(frequency) or abs(frequency - nominal_hz) > 5:
        raise ValueError('grid frequency must be finite and within nominal +/-5 Hz')
    return frequency


class GridReference:
    """Validated CSV reference with interpolation limited by observed cadence.

    A supported interpolation interval is <= max(2s, 3*median cadence), capped
    at 60s. Exact reference samples remain usable across larger gaps. At least
    five paired points and standard deviation >=1e-6 Hz in both series are
    required for Pearson correlation. RMSE is still reported for constant data.
    """

    def __init__(self, timestamps, frequencies, provenance):
        self._timestamps = np.asarray(timestamps, dtype=float)
        self._frequencies = np.asarray(frequencies, dtype=float)
        self._timestamps.setflags(write=False)
        self._frequencies.setflags(write=False)
        self.provenance = dict(provenance)
        self.nominal_hz = provenance['nominal_hz']
        self.max_gap_seconds = min(60.0, max(2.0, 3 * float(np.median(np.diff(self._timestamps)))))

    @classmethod
    def from_csv(cls, path, region, source_url, nominal_hz=50,
                 timestamp_column='timestamp', frequency_column='frequency_hz', timezone=None,
                 delimiter=',', timestamp_format=None, frequency_unit='Hz',
                 quality_column=None, valid_quality_values=('0',)):
        """Read UTC ISO8601/epoch CSV (NESO: timestamp_column='dtm', frequency_column='f').

        Naive timestamps require an IANA timezone string or tzinfo. Ambiguous DST
        times require an explicit offset in the CSV, even with a timezone set.
        Research mHz deviations are converted to nominal + value/1000. Quality
        failures are masked in place, never bridged by reference interpolation.
        """
        if nominal_hz not in (50, 60):
            raise ValueError("nominal_hz must be 50 or 60")
        if not isinstance(region, str) or not region.strip():
            raise ValueError("region must be nonempty")
        if not isinstance(source_url, str) or not source_url.strip():
            raise ValueError("source_url must be nonempty")
        if not timestamp_column or not frequency_column or timestamp_column == frequency_column:
            raise ValueError("timestamp and frequency columns must be distinct and nonempty")
        if not isinstance(delimiter, str) or len(delimiter) != 1 or delimiter in '\r\n\0':
            raise ValueError('CSV delimiter must be a single non-newline character')
        if timestamp_format is not None and (not isinstance(timestamp_format, str) or not timestamp_format):
            raise ValueError('timestamp_format must be a nonempty strptime format or None')
        if frequency_unit not in ('Hz', 'mHz_deviation'):
            raise ValueError('frequency_unit must be Hz or mHz_deviation')
        if quality_column is not None:
            if not isinstance(quality_column, str) or not quality_column or quality_column in (timestamp_column, frequency_column):
                raise ValueError('quality_column must be distinct and nonempty')
            if (not isinstance(valid_quality_values, (tuple, list)) or not valid_quality_values
                    or any(not isinstance(value, str) or not value for value in valid_quality_values)):
                raise ValueError('valid_quality_values must be a nonempty sequence of strings')
        try:
            zone = ZoneInfo(timezone) if isinstance(timezone, str) else timezone
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown reference timezone: {timezone}") from exc
        if zone is not None and not isinstance(zone, tzinfo):
            raise ValueError("timezone must be an IANA name or tzinfo")
        path = Path(path)
        # shortcut: 128MiB/2M CSV rows; partition larger historical archives before import.
        with path.open('rb') as stream:
            raw = stream.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            raise ValueError("reference CSV exceeds 128MiB")
        reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig'), newline=''), delimiter=delimiter)
        headers = reader.fieldnames or []
        if (len(headers) != len(set(headers)) or timestamp_column not in headers
                or frequency_column not in headers or (quality_column is not None and quality_column not in headers)):
            raise ValueError("reference CSV requires unique timestamp/frequency columns")
        timestamps, frequencies = [], []
        rejected_quality = 0
        for row in reader:
            if len(timestamps) >= _MAX_ROWS:
                raise ValueError("reference CSV exceeds 2M rows")
            if None in row or row[timestamp_column] is None or row[frequency_column] is None:
                raise ValueError("malformed reference CSV row")
            timestamp = _timestamp(row[timestamp_column], zone, timestamp_format)
            if quality_column is not None and row[quality_column] is None:
                raise ValueError('malformed quality field')
            if quality_column is not None and row[quality_column].strip() not in valid_quality_values:
                frequency = float('nan')
                rejected_quality += 1
            else:
                frequency = _frequency_hz(row[frequency_column], nominal_hz, frequency_unit)
            if timestamps and timestamp <= timestamps[-1]:
                raise ValueError("reference timestamps must be strictly increasing (no duplicates)")
            timestamps.append(timestamp)
            frequencies.append(frequency)
        if len(timestamps) - rejected_quality < 2:
            raise ValueError("reference requires at least two valid-quality rows")
        return cls(timestamps, frequencies, {
            'region': region, 'source_url': source_url, 'path': str(path.resolve()),
            'sha256': hashlib.sha256(raw).hexdigest(), 'nominal_hz': nominal_hz,
            'csv_format': {
                'timestamp_column': timestamp_column, 'frequency_column': frequency_column,
                'timestamp_format': timestamp_format, 'timezone': str(zone) if zone is not None else None,
                'delimiter': delimiter, 'frequency_unit': frequency_unit,
                'quality_column': quality_column,
                'valid_quality_values': list(valid_quality_values) if quality_column is not None else None,
            },
            'rejected_quality_rows': rejected_quality,
        })

    def correlate(self, timestamps, frequencies_hz):
        """Compare supplied times without extrapolation or interpolation over long gaps.

        Missing frequencies (None) are counted and omitted. Other nonfinite or
        out-of-grid values are errors. Partial matches disclose coverage; status
        'compared' describes a computed statistic, never an identity assertion.
        """
        # shortcut: 100k query points; use rolling/partitioned histories beyond this ceiling.
        if len(timestamps) != len(frequencies_hz) or len(timestamps) > 100_000:
            raise ValueError("equal-length histories of at most 100k points are required")
        times = np.asarray([_timestamp(value) for value in timestamps], dtype=float)
        if np.any(np.diff(times) <= 0):
            raise ValueError("query timestamps must be strictly increasing")
        values = np.asarray([np.nan if value is None else float(value) for value in frequencies_hz])
        missing = np.asarray([value is None for value in frequencies_hz], dtype=bool)
        if np.any(~np.isfinite(values[~missing])) or np.any(abs(values[~missing] - self.nominal_hz) > 5):
            raise ValueError("query frequencies must be finite and within nominal +/-5 Hz")
        reference_times = self._timestamps
        inside = (times >= reference_times[0]) & (times <= reference_times[-1])
        right = np.searchsorted(reference_times, times, side='left')
        clipped = np.clip(right, 0, len(reference_times) - 1)
        exact = inside & (reference_times[clipped] == times)
        left = np.clip(right - 1, 0, len(reference_times) - 1)
        quality_gaps = inside & (~np.isfinite(self._frequencies[clipped])
                                  | (~exact & ~np.isfinite(self._frequencies[left])))
        gaps = inside & ~exact & ((reference_times[clipped] - reference_times[left]) > self.max_gap_seconds)
        gaps |= quality_gaps
        usable = inside & ~gaps & ~missing
        count = int(np.count_nonzero(usable))
        result = {
            'status': 'insufficient_samples', 'paired_points': count,
            'correlation': None, 'rmse_hz': None,
            'provenance': dict(self.provenance),
            'coverage': {
                'total_points': len(times), 'paired_fraction': count / len(times) if len(times) else 0.0,
                'out_of_range_points': int(np.count_nonzero(~inside)),
                'gap_points': int(np.count_nonzero(gaps)), 'missing_points': int(np.count_nonzero(missing)),
                'quality_gap_points': int(np.count_nonzero(quality_gaps)),
                'reference_start': float(reference_times[0]), 'reference_end': float(reference_times[-1]),
                'max_gap_seconds': self.max_gap_seconds,
            },
        }
        if count:
            observed = values[usable]
            expected = np.interp(times[usable], reference_times, self._frequencies)
            result['rmse_hz'] = float(np.sqrt(np.mean((observed - expected) ** 2)))
        if count < 5:
            if not count and np.any(~inside):
                result['status'] = 'out_of_range'
            elif np.any(gaps):
                result['status'] = 'reference_gaps'
            return result
        if np.std(observed) < 1e-6 or np.std(expected) < 1e-6:
            result['status'] = 'constant_series'
            return result
        result['status'] = 'compared'
        result['correlation'] = float(np.clip(np.corrcoef(observed, expected)[0, 1], -1, 1))
        return result
