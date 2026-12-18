"""Offline byte/quality indexing for the unquoted Time;f60;QI UTC archive profile.

Indexes and hashes describe local bytes, not sensor calibration or state identity.
No full archive is passed through the bounded GridReference CSV loader.
"""

from bisect import bisect_left
from copy import deepcopy
from datetime import date, datetime, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path

from .grid_reference import GridReference, _MAX_BYTES, _MAX_ROWS, _frequency_hz, _timestamp


_MAX_LINE_BYTES = 4096
_MAX_BLOCKS = 100000
_MAX_INDEX_BYTES = 16 * 1024 * 1024
_PROFILE = 'pgf-f60-utc-unquoted-v1'
_CSV_OPTIONS = {'nominal_hz': 60, 'delimiter': ';', 'timestamp_column': 'Time',
                'frequency_column': 'f60', 'timezone': 'UTC', 'frequency_unit': 'mHz_deviation',
                'quality_column': 'QI', 'valid_quality_values': ['0']}
_QUALITY = ('0', '1', '2', 'other')
_LOG = logging.getLogger(__name__)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def _signature(stat):
    return {key: getattr(stat, 'st_' + key) for key in ('dev', 'ino', 'size', 'mtime_ns', 'ctime_ns')}


def _sha(value):
    if not isinstance(value, str) or len(value) != 64 or any(char not in '0123456789abcdef' for char in value):
        raise ValueError('Expected a lowercase SHA-256 hex digest')
    return value


def _integer(value, nonnegative=True):
    if isinstance(value, bool) or not isinstance(value, int) or (nonnegative and value < 0):
        raise ValueError('Invalid integer in archive index')
    return value


def _utc(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace('+00:00', 'Z')


def _publish(path, data):
    """Exclusive staging and hard-link publication never overwrite an existing file."""
    path = Path(path)
    stage = path.with_name(path.name + '.part')
    with stage.open('xb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.link(stage, path)
    stage.unlink()


class _Records:
    # shortcut: unquoted, line-delimited UTC Time;f60;QI; add explicit profiles for other formats.
    def __init__(self):
        self.prefix = None
        self.hour = None

    def parse(self, line):
        if len(line) > _MAX_LINE_BYTES:
            raise ValueError('Archive record exceeds 4096 bytes')
        body = line[:-2] if line.endswith(b'\r\n') else line[:-1] if line.endswith(b'\n') else line
        fields = body.split(b';')
        if len(fields) != 3 or not line.isascii() or b'"' in line or b'\r' in body or b'\n' in body:
            raise ValueError('Archive requires unquoted ASCII Time;f60;QI records')
        stamp = fields[0]
        if (len(stamp) != 19 or stamp[13:14] != b':' or stamp[16:17] != b':'
                or not stamp[14:16].isdigit() or not stamp[17:19].isdigit()):
            raise ValueError('Archive Time must use YYYY-MM-DD HH:MM:SS in declared UTC')
        prefix = stamp[:13]
        if prefix != self.prefix:
            if (prefix[4:5] != b'-' or prefix[7:8] != b'-' or prefix[10:11] != b' '
                    or not (prefix[:4] + prefix[5:7] + prefix[8:10] + prefix[11:13]).isdigit()):
                raise ValueError('Archive dates require canonical YYYY-MM-DD HH')
            self.hour = int(datetime.strptime(prefix.decode(), '%Y-%m-%d %H').replace(tzinfo=timezone.utc).timestamp())
            self.prefix = prefix
        minute, second = int(stamp[14:16]), int(stamp[17:19])
        if minute > 59 or second > 59:
            raise ValueError('Invalid minute/second in archive timestamp')
        # Match DictReader's decoded str.strip(), including ASCII control whitespace.
        quality = fields[2].decode('ascii').strip()
        if not quality:
            raise ValueError('Archive quality field is empty')
        if quality == '0':
            _frequency_hz(fields[1], 60, 'mHz_deviation')
        name = quality if quality in ('0', '1', '2') else 'other'
        return self.hour + minute * 60 + second, name, self.hour


def _new_block(hour, timestamp, offset):
    return {'hour': hour, 'first': timestamp, 'last': timestamp, 'byte_start': offset,
            'byte_end': offset, 'rows': 0, 'quality_counts': [0, 0, 0, 0]}


def _view(block):
    missing = block['last'] - block['first'] + 1 - block['rows']
    counts = dict(zip(_QUALITY, block['quality_counts']))
    return {'start_utc': _utc(block['first']), 'stop_exclusive_utc': _utc(block['last'] + 1),
            'rows': block['rows'], 'quality_counts': counts,
            'qi0_fraction': counts['0'] / block['rows'], 'missing_one_second_slots': missing,
            'clean': counts['0'] == block['rows'] and missing == 0,
            'complete_hour': block['rows'] == 3600 and block['first'] == block['hour'],
            'byte_start': block['byte_start'], 'byte_end': block['byte_end']}


def build_index(source, index_path, source_url, expected_sha256=None):
    """Hash and validate the entire archive once; publish hourly offsets/quality."""
    source, index_path = Path(source).resolve(strict=True), Path(index_path)
    if not isinstance(source_url, str) or not source_url.strip():
        raise ValueError('source_url is required for provenance')
    if expected_sha256 is not None:
        _sha(expected_sha256)
    if index_path.exists() or index_path.with_name(index_path.name + '.part').exists():
        raise FileExistsError('Index/staging file already exists; never overwrite it')
    blocks, digest, parser = [], hashlib.sha256(), _Records()
    block = block_digest = None
    rows = missing = 0
    previous = None
    with source.open('rb') as stream:
        signature = _signature(os.fstat(stream.fileno()))
        header = stream.readline(_MAX_LINE_BYTES + 1)
        if header.decode('utf-8-sig') not in ('Time;f60;QI\n', 'Time;f60;QI\r\n'):
            raise ValueError('Archive header must be Time;f60;QI')
        digest.update(header)
        offset = len(header)
        while True:
            line = stream.readline(_MAX_LINE_BYTES + 1)
            if not line:
                break
            timestamp, quality, hour = parser.parse(line)
            if previous is not None and timestamp <= previous:
                raise ValueError(f'Archive timestamps must strictly increase at row {rows + 1}')
            if previous is not None:
                missing += timestamp - previous - 1
            if block is None or hour != block['hour']:
                if block is not None:
                    block['sha256'] = block_digest.hexdigest()
                    blocks.append(block)
                if len(blocks) >= _MAX_BLOCKS:
                    raise ValueError('Archive exceeds 100k hourly blocks; partition it')
                block, block_digest = _new_block(hour, timestamp, offset), hashlib.sha256()
            digest.update(line)
            block_digest.update(line)
            offset += len(line)
            block['last'], block['byte_end'] = timestamp, offset
            block['rows'] += 1
            block['quality_counts'][_QUALITY.index(quality)] += 1
            previous, rows = timestamp, rows + 1
            if rows % 2500000 == 0:
                _LOG.info('Indexed %s rows through %s', f'{rows:,}', _utc(timestamp))
        if block is None:
            raise ValueError('Archive has no records')
        block['sha256'] = block_digest.hexdigest()
        blocks.append(block)
        if signature != _signature(os.fstat(stream.fileno())) or signature != _signature(source.stat()):
            raise ValueError('Source changed while building index')
    source_sha = digest.hexdigest()
    if expected_sha256 is not None and source_sha != expected_sha256:
        raise ValueError(f'Source SHA-256 mismatch: observed {source_sha}')
    document = {'schema_version': 1, 'profile': _PROFILE, 'created_utc': _utc(datetime.now(timezone.utc).timestamp()),
                'source': {'path': str(source), 'url': source_url, 'sha256': source_sha,
                           'expected_sha256': expected_sha256, 'signature': signature, 'header_hex': header.hex()},
                'csv_options': _CSV_OPTIONS, 'rows': rows, 'missing_one_second_slots': missing,
                'blocks': blocks, 'scope': 'Byte/quality index; not state identity or sensor calibration'}
    document['index_sha256'] = hashlib.sha256(_canonical(document)).hexdigest()
    data = _canonical(document) + b'\n'
    # shortcut: 16MiB/100k hourly blocks; partition archives beyond these ceilings.
    if len(data) > _MAX_INDEX_BYTES:
        raise ValueError('Index exceeds 16MiB; partition the archive')
    index_path.parent.mkdir(parents=True, exist_ok=True)
    _publish(index_path, data)
    return ArchiveIndex(index_path)


class ArchiveIndex:
    """Validated local index; fast source-stat checks plus selected-block hashes.

    The self-digest detects accidental index corruption, not malicious re-signing.
    verify_source=True additionally rehashes every source byte before extraction.
    """
    def __init__(self, path):
        self.path = Path(path).resolve(strict=True)
        with self.path.open('rb') as stream:
            raw = stream.read(_MAX_INDEX_BYTES + 1)
        if len(raw) > _MAX_INDEX_BYTES:
            raise ValueError('Index exceeds 16MiB')
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError('Invalid archive index object')
        checksum = _sha(data.pop('index_sha256', None))
        if hashlib.sha256(_canonical(data)).hexdigest() != checksum:
            raise ValueError('Index digest mismatch')
        try:
            if data['schema_version'] != 1 or data['profile'] != _PROFILE or data['csv_options'] != _CSV_OPTIONS:
                raise ValueError('Unsupported archive index profile/schema')
            source = data['source']
            _sha(source['sha256'])
            if source['expected_sha256'] is not None and _sha(source['expected_sha256']) != source['sha256']:
                raise ValueError('Expected source hash conflict')
            if not isinstance(source['path'], str) or not Path(source['path']).is_absolute() or not isinstance(source['url'], str) or not source['url']:
                raise ValueError('Invalid indexed source path/URL')
            if not isinstance(source['signature'], dict) or set(source['signature']) != {'dev', 'ino', 'size', 'mtime_ns', 'ctime_ns'}:
                raise ValueError('Invalid source signature')
            for value in source['signature'].values():
                _integer(value)
            header = bytes.fromhex(source['header_hex'])
            if len(header) > _MAX_LINE_BYTES or header.decode('utf-8-sig') not in ('Time;f60;QI\n', 'Time;f60;QI\r\n'):
                raise ValueError('Invalid indexed CSV header')
            blocks = data['blocks']
            if not isinstance(blocks, list) or not 1 <= len(blocks) <= _MAX_BLOCKS:
                raise ValueError('Invalid hourly blocks')
            offset, previous, last_hour, total = len(header), None, None, 0
            for item in blocks:
                for key in ('hour', 'first', 'last'):
                    _integer(item[key], nonnegative=False)
                for key in ('byte_start', 'byte_end', 'rows'):
                    _integer(item[key])
                if (item['hour'] % 3600 or not item['hour'] <= item['first'] <= item['last'] < item['hour'] + 3600
                        or (previous is not None and item['first'] <= previous)
                        or (last_hour is not None and item['hour'] <= last_hour)):
                    raise ValueError('Invalid hourly ordering/coverage')
                if (item['byte_start'] != offset or not 0 < item['byte_end'] - offset <= 3600 * _MAX_LINE_BYTES
                        or not 1 <= item['rows'] <= item['last'] - item['first'] + 1):
                    raise ValueError('Invalid hourly offsets/row bounds')
                counts = item['quality_counts']
                if not isinstance(counts, list) or len(counts) != 4:
                    raise ValueError('Invalid quality counts')
                if sum(_integer(value) for value in counts) != item['rows']:
                    raise ValueError('Quality counts do not equal rows')
                _sha(item['sha256'])
                offset, previous, last_hour = item['byte_end'], item['last'], item['hour']
                total += item['rows']
            if offset != source['signature']['size'] or _integer(data['rows']) != total:
                raise ValueError('Index source size/row coverage conflict')
            if _integer(data['missing_one_second_slots']) != blocks[-1]['last'] - blocks[0]['first'] + 1 - total:
                raise ValueError('Index timestamp gap count conflict')
        except (KeyError, TypeError, UnicodeError) as exc:
            raise ValueError('Malformed archive index') from exc
        self._data, self._blocks, self._header = data, blocks, header
        self._hours = [item['hour'] for item in blocks]
        self.source = Path(source['path'])
        self.index_sha256 = checksum

    def _check_source(self, stream, verify_source=False):
        signature = _signature(os.fstat(stream.fileno()))
        stored = self._data['source']
        if verify_source:
            digest = hashlib.sha256()
            stream.seek(0)
            for chunk in iter(lambda: stream.read(1024 * 1024), b''):
                digest.update(chunk)
            if digest.hexdigest() != stored['sha256']:
                raise ValueError('Source SHA-256 mismatch')
        elif signature != stored['signature']:
            raise ValueError('Source metadata changed; rebuild index or verify the full source hash')
        if signature != _signature(os.fstat(stream.fileno())) or signature != _signature(self.source.stat()):
            raise ValueError('Source changed during verification')
        return signature

    def summary(self):
        counts = [sum(block['quality_counts'][i] for block in self._blocks) for i in range(4)]
        return {'index': str(self.path), 'index_sha256': self.index_sha256,
                'source': deepcopy(self._data['source']), 'profile': _PROFILE,
                'rows': self._data['rows'], 'hourly_blocks': len(self._blocks),
                'start_utc': _utc(self._blocks[0]['first']), 'stop_exclusive_utc': _utc(self._blocks[-1]['last'] + 1),
                'quality_counts': dict(zip(_QUALITY, counts)), 'qi0_fraction': counts[0] / self._data['rows'],
                'missing_one_second_slots': self._data['missing_one_second_slots'],
                'source_validation': 'Not polled/read by summary; extraction verifies metadata and selected block hashes'}

    def list_blocks(self, date_utc, clean_only=False):
        day = date.fromisoformat(date_utc)
        start = int(datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc).timestamp())
        selected = self._blocks[bisect_left(self._hours, start):bisect_left(self._hours, start + 86400)]
        views = [_view(block) for block in selected]
        return [view for view in views if view['clean']] if clean_only else views

    def extract(self, start, end, output_dir, require_clean=False, verify_source=False):
        start, end = _timestamp(start), _timestamp(end)
        if end <= start:
            raise ValueError('Window end must be after start')
        if start < self._blocks[0]['first'] or end > self._blocks[-1]['last'] + 1:
            raise ValueError('Requested window exceeds indexed source coverage; no extrapolation')
        lo = bisect_left(self._hours, math.floor(start / 3600) * 3600)
        hi = bisect_left(self._hours, math.ceil(end / 3600) * 3600)
        selected = self._blocks[lo:hi]
        if not selected:
            raise ValueError('Window has no indexed source records')
        output_dir = Path(output_dir)
        with self.source.open('rb') as source:
            signature = self._check_source(source, verify_source)
            output_dir.mkdir(parents=True, exist_ok=False)
            stage, target = output_dir / 'reference.csv.part', output_dir / 'reference.csv'
            digest, rows, byte_count, counts, first, last = hashlib.sha256(), 0, len(self._header), [0, 0, 0, 0], None, None
            with stage.open('xb') as writer:
                writer.write(self._header)
                digest.update(self._header)
                parser = _Records()
                for block in selected:
                    source.seek(block['byte_start'])
                    body = source.read(block['byte_end'] - block['byte_start'])
                    if len(body) != block['byte_end'] - block['byte_start'] or hashlib.sha256(body).hexdigest() != block['sha256']:
                        raise ValueError('Selected source block digest mismatch')
                    block_rows, block_counts, block_first, block_last = 0, [0, 0, 0, 0], None, None
                    for line in body.splitlines(keepends=True):
                        timestamp, quality, hour = parser.parse(line)
                        if hour != block['hour'] or (block_last is not None and timestamp <= block_last):
                            raise ValueError('Indexed block timestamp ordering/profile mismatch')
                        block_first = timestamp if block_first is None else block_first
                        block_last, block_rows = timestamp, block_rows + 1
                        block_counts[_QUALITY.index(quality)] += 1
                        if start <= timestamp < end:
                            if rows >= _MAX_ROWS or byte_count + len(line) > _MAX_BYTES:
                                raise ValueError('Window exceeds existing 2M-row/128MiB importer limits')
                            writer.write(line)
                            digest.update(line)
                            rows, byte_count = rows + 1, byte_count + len(line)
                            counts[_QUALITY.index(quality)] += 1
                            first, last = (timestamp if first is None else first), timestamp
                    if (block_rows != block['rows'] or block_counts != block['quality_counts']
                            or block_first != block['first'] or block_last != block['last']):
                        raise ValueError('Indexed block row/quality/coverage mismatch')
                writer.flush()
                os.fsync(writer.fileno())
            if not rows:
                raise ValueError('Window has no source records')
            missing = math.ceil(end) - math.ceil(start) - rows
            clean = counts[0] == rows and missing == 0
            if require_clean and not clean:
                raise ValueError('Window contains excluded quality or missing time slots; no rows were dropped')
            if signature != _signature(os.fstat(source.fileno())) or signature != _signature(self.source.stat()):
                raise ValueError('Source changed during extraction')
            usable = counts[0] >= 2
            if usable:
                GridReference.from_csv(stage, region='operator-selected indexed archive',
                                       source_url=self._data['source']['url'], **_CSV_OPTIONS)
            metadata = {'schema_version': 1, 'status': 'complete', 'created_utc': _utc(datetime.now(timezone.utc).timestamp()),
                        'parent_index_sha256': self.index_sha256, 'parent_source_sha256': self._data['source']['sha256'],
                        'source_path': str(self.source), 'source_url': self._data['source']['url'],
                        'source_verification': 'full_sha256_and_blocks' if verify_source else 'metadata_and_selected_block_sha256',
                        'source_signature_at_read': signature, 'reference_file': 'reference.csv',
                        'reference_sha256': digest.hexdigest(), 'bytes': byte_count, 'rows': rows,
                        'requested_start_utc': _utc(start), 'requested_stop_exclusive_utc': _utc(end),
                        'first_record_utc': _utc(first), 'last_record_utc': _utc(last),
                        'missing_one_second_slots': missing, 'quality_counts': dict(zip(_QUALITY, counts)),
                        'qi0_fraction': counts[0] / rows, 'clean': clean, 'reference_usable': usable,
                        'csv_options': deepcopy(_CSV_OPTIONS),
                        'derivation': 'Original header and selected complete raw lines, unchanged and chronological; all quality slots retained',
                        'scope': 'Reference window, not a state/caller/time authenticity match'}
            os.link(stage, target)
            stage.unlink()
            _publish(output_dir / 'provenance.json', _canonical(metadata) + b'\n')
        return metadata
