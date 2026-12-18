"""Byte/quality index and extraction tests; no full dataset or network required."""

from datetime import datetime, timezone
import hashlib
import json
import os

import numpy as np
import pytest

from audioanalysisx1 import grid_archive as archive
from audioanalysisx1.cli import grid_archive as cli
from audioanalysisx1.grid_reference import GridReference


URL = 'https://example.test/published-reference'


def epoch(value):
    return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()


def create(tmp_path, records=None, ending=b'\r\n', bom=False):
    records = records if records is not None else [
        ('2024-01-16 23:59:58', '-20', '0'), ('2024-01-16 23:59:59', 'nan', '2'),
        ('2024-01-17 00:00:00', '10', '0'), ('2024-01-17 00:00:01', '20', '0'),
        ('2024-01-17 00:00:03', 'bad', '1'), ('2024-01-17 00:59:59', '50', '0'),
        ('2024-01-17 01:00:00', '40', '0'), ('2024-01-18 00:00:00', '30', '0'),
    ]
    header = (b'\xef\xbb\xbf' if bom else b'') + b'Time;f60;QI' + ending
    lines = [(';'.join(record)).encode() + ending for record in records]
    path = tmp_path / 'source.csv'
    path.write_bytes(header + b''.join(lines))
    return path, header, lines


def build(tmp_path, **kwargs):
    path, header, lines = create(tmp_path, **kwargs)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    index = archive.build_index(path, tmp_path / 'index.json', URL, sha)
    return index, path, header, lines


def test_source_block_hashes_and_hourly_quality(tmp_path):
    index, source, header, lines = build(tmp_path)
    summary = index.summary()
    assert summary['rows'] == 8 and summary['hourly_blocks'] == 4
    assert summary['source']['sha256'] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert summary['quality_counts'] == {'0': 6, '1': 1, '2': 1, 'other': 0}
    blocks = index.list_blocks('2024-01-17')
    assert len(blocks) == 2
    assert blocks[0]['quality_counts'] == {'0': 3, '1': 1, '2': 0, 'other': 0}
    assert not blocks[0]['clean']
    assert len(index.list_blocks('2024-01-17', clean_only=True)) == 1
    assert not blocks[1]['complete_hour']
    assert index.list_blocks('2024-01-20') == []
    for block in index._blocks:
        assert hashlib.sha256(source.read_bytes()[block['byte_start']:block['byte_end']]).hexdigest() == block['sha256']
    # Returned metadata must not mutate the trusted in-memory signature.
    summary['source']['signature']['size'] = 0
    assert index.summary()['source']['signature']['size'] == source.stat().st_size


@pytest.mark.parametrize('ending,bom', [(b'\n', False), (b'\r\n', False), (b'\r\n', True)])
def test_exact_exclusive_window_preserves_original_bytes_and_masks(tmp_path, ending, bom):
    index, source, header, lines = build(tmp_path, ending=ending, bom=bom)
    output = tmp_path / 'window'
    result = index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:04Z', output)
    assert (output / 'reference.csv').read_bytes() == header + b''.join(lines[2:5])
    assert result['rows'] == 3 and result['quality_counts']['1'] == 1
    assert result['missing_one_second_slots'] == 1 and not result['clean']
    assert result['reference_usable']
    assert result['reference_sha256'] == hashlib.sha256((output / 'reference.csv').read_bytes()).hexdigest()
    assert result['parent_source_sha256'] == hashlib.sha256(source.read_bytes()).hexdigest()
    assert json.loads((output / 'provenance.json').read_text()) == result
    reference = GridReference.from_csv(output / 'reference.csv', region='test', source_url=URL, **result['csv_options'])
    assert reference._frequencies[0] == pytest.approx(60.01)
    assert np.isnan(reference._frequencies[-1])
    assert reference.correlate([epoch('2024-01-17T00:00:02Z')], [60.02])['status'] == 'reference_gaps'
    result['csv_options']['valid_quality_values'].append('2')
    assert archive._CSV_OPTIONS['valid_quality_values'] == ['0']


def test_clean_and_fractional_boundaries_without_dropping_slots(tmp_path):
    index, _, header, lines = build(tmp_path)
    result = index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', tmp_path / 'clean', require_clean=True)
    assert result['clean'] and result['rows'] == 2
    fractional = index.extract(epoch('2024-01-17T00:00:00Z') + .5, epoch('2024-01-17T00:00:03Z') + .5, tmp_path / 'fractional')
    assert fractional['rows'] == 2 and fractional['missing_one_second_slots'] == 1
    assert not fractional['reference_usable']
    with pytest.raises(ValueError, match='excluded quality or missing'):
        index.extract('2024-01-16T23:59:58Z', '2024-01-17T00:00:00Z', tmp_path / 'rejected', require_clean=True)
    assert (tmp_path / 'rejected/reference.csv.part').read_bytes() == header + b''.join(lines[:2])
    assert not (tmp_path / 'rejected/provenance.json').exists()
    assert not (tmp_path / 'rejected/reference.csv').exists()


@pytest.mark.parametrize('start,end', [
    ('2024-01-16T00:00:00Z', '2024-01-17T00:00:00Z'),
    ('2024-01-18T00:00:00Z', '2024-01-18T00:00:02Z'),
    ('2024-01-17T12:00:00Z', '2024-01-17T12:01:00Z'),
    ('2024-01-17T00:00:02Z', '2024-01-17T00:00:03Z'),
    ('2024-01-17T00:00:02Z', '2024-01-17T00:00:01Z'),
    ('2024-01-17T00:00:00', '2024-01-17T00:00:01Z'),
])
def test_invalid_empty_or_outside_window_not_published(tmp_path, start, end):
    index, *_ = build(tmp_path)
    with pytest.raises(ValueError):
        index.extract(start, end, tmp_path / 'output')
    assert not (tmp_path / 'output/provenance.json').exists()
    assert not (tmp_path / 'output/reference.csv').exists()


def test_index_and_extraction_never_overwrite(tmp_path):
    index, source, *_ = build(tmp_path)
    before = index.path.read_bytes()
    with pytest.raises(FileExistsError):
        archive.build_index(source, index.path, URL)
    assert index.path.read_bytes() == before
    destination = tmp_path / 'existing'
    destination.mkdir()
    (destination / 'important').write_text('preserve')
    with pytest.raises(FileExistsError):
        index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', destination)
    assert (destination / 'important').read_text() == 'preserve'


def test_wrong_parent_hash_and_mutated_source_build_fail(tmp_path, monkeypatch):
    source, *_ = create(tmp_path)
    with pytest.raises(ValueError, match='SHA-256 mismatch'):
        archive.build_index(source, tmp_path / 'bad.json', URL, '0' * 64)
    assert not (tmp_path / 'bad.json').exists()
    original = archive._Records.parse
    changed = []
    def parse(self, line):
        result = original(self, line)
        if not changed:
            source.write_bytes(source.read_bytes())
            changed.append(True)
        return result
    monkeypatch.setattr(archive._Records, 'parse', parse)
    with pytest.raises(ValueError, match='changed while building'):
        archive.build_index(source, tmp_path / 'mutated.json', URL)
    assert not (tmp_path / 'mutated.json').exists()


def test_fast_metadata_and_full_hash_modes(tmp_path):
    index, source, *_ = build(tmp_path)
    stat = source.stat()
    os.utime(source, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1))
    with pytest.raises(ValueError, match='metadata changed'):
        index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', tmp_path / 'stale')
    result = index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', tmp_path / 'rehash', verify_source=True)
    assert result['source_verification'] == 'full_sha256_and_blocks'
    source.write_bytes(source.read_bytes().replace(b';10;', b';99;'))
    with pytest.raises(ValueError, match='Source SHA-256 mismatch'):
        index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', tmp_path / 'changed', verify_source=True)


def rewrite(path, transform):
    data = json.loads(path.read_text())
    data.pop('index_sha256')
    transform(data)
    data['index_sha256'] = hashlib.sha256(archive._canonical(data)).hexdigest()
    path.write_bytes(archive._canonical(data))


def test_selected_block_digest_detects_change_even_if_metadata_is_rebound(tmp_path):
    index, source, *_ = build(tmp_path)
    source.write_bytes(source.read_bytes().replace(b';10;', b';99;'))
    rewrite(index.path, lambda data: data['source'].update(signature=archive._signature(source.stat())))
    index = archive.ArchiveIndex(index.path)
    with pytest.raises(ValueError, match='block digest mismatch'):
        index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', tmp_path / 'invalid')
    assert not (tmp_path / 'invalid/reference.csv').exists()


@pytest.mark.parametrize('mutation', ['digest', 'offset', 'rows', 'counts', 'profile', 'order', 'header', 'source_hash', 'gap'])
def test_invalid_index_metadata_is_rejected(tmp_path, mutation):
    index, *_ = build(tmp_path)
    def change(data):
        if mutation == 'offset':
            data['blocks'][1]['byte_start'] += 1
        elif mutation == 'rows':
            data['rows'] += 1
        elif mutation == 'counts':
            data['blocks'][0]['quality_counts'][0] += 1
        elif mutation == 'profile':
            data['csv_options']['valid_quality_values'] = ['0', '2']
        elif mutation == 'order':
            data['blocks'][1]['first'] = data['blocks'][0]['first']
        elif mutation == 'header':
            data['source']['header_hex'] = b'Time;f60;QI\r\r\n'.hex()
        elif mutation == 'source_hash':
            data['source']['sha256'] = '1' * 64
        elif mutation == 'gap':
            data['missing_one_second_slots'] += 1
    if mutation == 'digest':
        data = index.path.read_bytes().replace(b'"rows":8', b'"rows":9')
        index.path.write_bytes(data)
    else:
        rewrite(index.path, change)
    with pytest.raises(ValueError):
        archive.ArchiveIndex(index.path)


@pytest.mark.parametrize('record', [
    ('2024-01-17 00:00:00', 'nan', '0'), ('2024-01-17 00:00:00', '6000', '0'),
    ('2024-01-17 00:00:00', '0', ''), ('2024-01-17T00:00:00', '0', '0'),
    ('2024-01-17 00:00:60', '0', '0'), ('2024-02-30 00:00:00', '0', '0'),
    ('2024-1-17  00:00:00', '0', '0'), ('2024-01-17 00:00:00', '0', '0\rjunk'),
    ('2024-01-17 00:00:00', '"0"', '0'),
])
def test_unsupported_or_invalid_records_not_indexed(tmp_path, record):
    source, *_ = create(tmp_path, [record])
    with pytest.raises(ValueError):
        archive.build_index(source, tmp_path / 'bad.json', URL)
    assert not (tmp_path / 'bad.json').exists()


def test_duplicate_backward_unknown_flags_and_line_ceiling(tmp_path):
    for name, records in [
        ('duplicate', [('2024-01-17 00:00:00', '0', '0')] * 2),
        ('backward', [('2024-01-17 00:00:01', '0', '0'), ('2024-01-17 00:00:00', '0', '0')]),
    ]:
        source, *_ = create(tmp_path, records)
        with pytest.raises(ValueError, match='strictly increase'):
            archive.build_index(source, tmp_path / (name + '.json'), URL)
    source, *_ = create(tmp_path, [('2024-01-17 00:00:00', 'bad', 'unknown')])
    index = archive.build_index(source, tmp_path / 'unknown.json', URL)
    assert index.summary()['quality_counts']['other'] == 1
    result = index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:01Z', tmp_path / 'masked')
    assert not result['reference_usable'] and not result['clean']
    source, *_ = create(tmp_path, [('2024-01-17 00:00:00', '0' * 5000, '2')])
    with pytest.raises(ValueError, match='4096'):
        archive.build_index(source, tmp_path / 'long.json', URL)


@pytest.mark.parametrize('limit', ['_MAX_ROWS', '_MAX_BYTES'])
def test_importer_output_limits_do_not_publish_partial_csv(tmp_path, monkeypatch, limit):
    index, *_ = build(tmp_path)
    monkeypatch.setattr(archive, limit, 1)
    with pytest.raises(ValueError, match='importer limits'):
        index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:04Z', tmp_path / 'capped')
    assert not (tmp_path / 'capped/reference.csv').exists()
    assert (tmp_path / 'capped/reference.csv.part').exists()


@pytest.mark.parametrize('control', ['\t', '\v', '\f', '\x1c', '\x1d', '\x1e', '\x1f'])
def test_quality_whitespace_matches_existing_reference_loader(tmp_path, control):
    index, *_ = build(tmp_path, records=[
        ('2024-01-17 00:00:00', '10', control + '0'),
        ('2024-01-17 00:00:01', '20', '0' + control),
    ])
    assert index.summary()['quality_counts']['0'] == 2
    result = index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', tmp_path / 'whitespace', require_clean=True)
    assert result['clean'] and result['reference_usable']
    reference = GridReference.from_csv(tmp_path / 'whitespace/reference.csv', region='test',
                                       source_url=URL, **result['csv_options'])
    assert reference.provenance['rejected_quality_rows'] == 0
    assert np.isfinite(reference._frequencies).all()


def test_malformed_signature_is_value_error_and_cli_failure(tmp_path, capsys):
    index, *_ = build(tmp_path)
    rewrite(index.path, lambda data: data['source'].update(signature=list(data['source']['signature'])))
    with pytest.raises(ValueError, match='signature'):
        archive.ArchiveIndex(index.path)
    assert cli.main(['summary', '--index', str(index.path)]) == 1
    assert 'signature' in capsys.readouterr().err


def test_source_mutation_during_extract_leaves_only_incomplete_artifacts(tmp_path, monkeypatch):
    index, source, *_ = build(tmp_path)
    original = archive._Records.parse
    altered = []
    def parse(self, line):
        value = original(self, line)
        if not altered:
            source.write_bytes(source.read_bytes())
            altered.append(True)
        return value
    monkeypatch.setattr(archive._Records, 'parse', parse)
    with pytest.raises(ValueError, match='changed during extraction'):
        index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', tmp_path / 'changed')
    assert not (tmp_path / 'changed/provenance.json').exists()
    assert not (tmp_path / 'changed/reference.csv').exists()


def test_final_record_without_newline_and_header_only_rejection(tmp_path):
    source, header, lines = create(tmp_path, [('2024-01-17 00:00:00', '0', '0'),
                                             ('2024-01-17 00:00:01', '1', '0')], ending=b'\n')
    source.write_bytes(source.read_bytes().rstrip(b'\n'))
    index = archive.build_index(source, tmp_path / 'no-newline.json', URL)
    output = tmp_path / 'exact'
    result = index.extract('2024-01-17T00:00:00Z', '2024-01-17T00:00:02Z', output, require_clean=True)
    assert result['rows'] == 2
    assert (output / 'reference.csv').read_bytes() == source.read_bytes()
    source.write_bytes(header)
    with pytest.raises(ValueError, match='no records'):
        archive.build_index(source, tmp_path / 'empty.json', URL)


@pytest.mark.parametrize('ceiling', ['_MAX_BLOCKS', '_MAX_INDEX_BYTES'])
def test_index_resource_ceiling_does_not_publish(tmp_path, monkeypatch, ceiling):
    source, *_ = create(tmp_path)
    monkeypatch.setattr(archive, ceiling, 1)
    with pytest.raises(ValueError):
        archive.build_index(source, tmp_path / 'capped.json', URL)
    assert not (tmp_path / 'capped.json').exists()


def test_cli_build_list_extract_and_errors(tmp_path, capsys):
    source, *_ = create(tmp_path)
    index = tmp_path / 'index.json'
    assert cli.main(['build', '--source', str(source), '--index', str(index), '--source-url', URL]) == 0
    assert json.loads(capsys.readouterr().out)['rows'] == 8
    assert cli.main(['list', '--index', str(index), '--date', '2024-01-17', '--quality', 'clean']) == 0
    assert len(json.loads(capsys.readouterr().out)['blocks']) == 1
    assert cli.main(['extract', '--index', str(index), '--start', '2024-01-17T00:00:00Z',
                     '--duration', '2', '--require-clean', '--output-dir', str(tmp_path / 'cli')]) == 0
    assert json.loads(capsys.readouterr().out)['reference_usable']
    assert cli.main(['extract', '--index', str(index), '--start', '2024-01-17T00:00:00Z',
                     '--duration', 'nan', '--output-dir', str(tmp_path / 'bad')]) == 1
    assert cli.main(['list', '--index', str(index), '--date', 'not-a-date']) == 1
    assert cli.main(['summary', '--index', str(index)]) == 0
    assert cli.main(['build', '--source', str(source), '--index', str(index), '--source-url', URL]) == 1
