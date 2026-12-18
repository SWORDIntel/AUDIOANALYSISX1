"""Research provenance/consistency checks, not ENF localization accuracy tests."""

from collections import Counter
from datetime import date, datetime
from importlib.resources import files
import json
from pathlib import Path
from urllib.parse import urlsplit

import pytest


@pytest.fixture(scope='module')
def research():
    return json.loads(files('audioanalysisx1').joinpath(
        'data', 'grid_sources', 'us_state_fingerprints.json').read_text(encoding='utf-8'))


@pytest.fixture(scope='module')
def catalogue():
    return json.loads(files('audioanalysisx1').joinpath(
        'data', 'grid_sources', 'us.json').read_text(encoding='utf-8'))


def test_exact_jurisdictions_reuse_candidates_without_relabeling(research, catalogue):
    expected = set(('AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA '
                    'ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR '
                    'PA RI SC SD TN TX UT VT VA WA WV WI WY').split())
    states = research['states']
    originals = {row['code']: row for row in catalogue['us_states']}
    assert len(states) == len(expected) == 51
    assert {row['code'] for row in states} == set(originals) == expected
    assert len({row['name'] for row in states}) == 51
    for row in states:
        original = originals[row['code']]
        assert row['name'] == original['name']
        assert row['candidate_grid_ids'] == original['candidate_region_ids']
        assert row['topology_ambiguous'] == original['ambiguous']
        assert set(original['source_urls']) <= set(row['evidence_urls'])


def test_research_scope_and_evidence_gap_counts(research):
    assert research['schema_version'] == 1
    assert research['country_code'] == 'US'
    assert research['scope'] == 'research_not_validated_classifier'
    assert research['candidate_catalog'] == 'us.json'
    date.fromisoformat(research['checked_on'])
    counts = Counter(row['fingerprint_status'] for row in research['states'])
    assert counts == {'research_candidate': 9, 'not_established': 42}
    assert research['summary'] == {
        'jurisdictions': 51, 'verified_state_specific': 0,
        'research_candidate': 9, 'not_established': 42,
    }
    assert set(research['status_definitions']) == {
        'verified_state_specific', 'research_candidate', 'not_established',
    }
    assert research['limitations']
    assert {row['code'] for row in research['states']
            if row['fingerprint_status'] == 'research_candidate'} == {
        'CO', 'FL', 'GA', 'IL', 'MD', 'NC', 'NJ', 'TX', 'UT',
    }


def test_methods_have_citations_and_resolvable_data_requirements(research):
    requirements = research['required_data_definitions']
    assert set(requirements) == {
        'synchronized_sites', 'independent_validation', 'audio_transfer',
    }
    assert all(requirements.values())
    methods = research['methods']
    assert len({row['id'] for row in methods}) == len(methods) == 5
    assert {row['id'] for row in methods} == {
        'synchronized_reference_residuals', 'disturbance_propagation_phase',
        'short_timescale_spatial_statistics', 'grid_statistics_classifier',
        'local_harmonics_power_quality',
    }
    for row in methods:
        assert row['title'] and row['evidence_scope'] and row['caveats']
        assert row['evidence_urls']
        assert set(row['required_data']) <= set(requirements)
    spatial = next(row for row in methods if row['id'] == 'synchronized_reference_residuals')
    assert set(spatial['measured_us_states']) == {'MD', 'NJ', 'GA', 'IL', 'NC'}
    nordic = next(row for row in methods if row['id'] == 'short_timescale_spatial_statistics')
    assert nordic['measured_us_states'] == []
    assert 'Nordic' in nordic['evidence_scope']


def test_sites_statuses_sources_and_dates_are_linked(research, catalogue):
    sites = {row['id']: row for row in research['measurement_sites']}
    states = {row['code']: row for row in research['states']}
    sources = {source['id']: source for region in catalogue['regions']
               for source in region['sources']}
    assert len(sites) == len(research['measurement_sites']) == 10
    referenced = []
    for row in states.values():
        assert row['notes'] and row['evidence_urls'] and row['required_data']
        assert set(row['required_data']) <= set(research['required_data_definitions'])
        assert set(row['cross_state_ambiguities']) <= set(research['ambiguity_definitions'])
        assert bool(row['measurement_site_ids']) == (row['fingerprint_status'] == 'research_candidate')
        for site_id in row['measurement_site_ids']:
            referenced.append(site_id)
            site = sites[site_id]
            assert site['state_code'] == row['code']
            assert site['candidate_grid_id'] in row['candidate_grid_ids']
            assert set(site['evidence_urls']) <= set(row['evidence_urls'])
    assert Counter(referenced) == Counter(sites.keys())
    for site in sites.values():
        assert site['locality'] and site['site_id_origin'] and site['limitations']
        assert site['cadence_seconds'] == 1
        if site['catalog_source_id'] is not None:
            source = sources[site['catalog_source_id']]
            assert site['source_id'] == source['id']
            assert source['url'] in site['evidence_urls']
        if site['verification'] == 'published_experiment_inspected':
            assert site['measurement_start_utc'] is site['measurement_end_utc'] is None
            assert site['measurement_site_id'] is None
            assert site['publication_year'] == 2013
            assert site['measurement_date_status'] == 'not_reported_in_inspected_paper'
            assert site['raw_sample_downloaded'] is False
        else:
            if site['measurement_site_id'] == 'US_CO01':
                assert site['verification'] == 'full_file_checksum_and_quality_audited'
                assert site['measurement_date_status'] == 'full_file_utc_range_audited'
                assert site['full_file_downloaded'] and site['file_sha256_independently_verified']
            else:
                assert site['verification'] == 'leading_sample_and_metadata_verified'
            start = datetime.fromisoformat(site['measurement_start_utc'].replace('Z', '+00:00'))
            end = datetime.fromisoformat(site['measurement_end_utc'].replace('Z', '+00:00'))
            assert start.tzinfo is not None and end > start
            assert site['publication_year'] == 2026
            assert site['metadata_publication_date'] == '2026-08-24'
            assert start.year < site['publication_year']
            assert site['sample_bytes'] == 2048
            assert site['raw_sample_downloaded'] is True
            assert '60+raw_mHz/1000' in site['normalization']


@pytest.mark.parametrize('site_id,start,end,place', [
    ('US_CO01', '2024-01-16T23:38:35Z', '2024-11-18T13:25:34Z', 'Boulder, Colorado'),
    ('US_FL01', '2023-06-18T02:31:20Z', '2023-07-06T15:26:08Z', 'Florida'),
    ('US_UT01', '2019-05-19T02:54:06Z', '2019-05-25T11:58:16Z', 'Salt Lake City, Utah'),
    ('US_TX01', '2019-05-15T04:35:36Z', '2019-05-16T15:03:56Z', 'College Station, Texas'),
    ('US_TX02', '2019-05-20T07:21:15Z', '2019-05-23T23:59:58Z', 'College Station, Texas'),
])
def test_campaign_dates_are_measurement_dates_not_publication_dates(research, site_id, start, end, place):
    site = next(row for row in research['measurement_sites'] if row['measurement_site_id'] == site_id)
    assert (site['measurement_start_utc'], site['measurement_end_utc'], site['locality']) == (
        start, end, place,
    )


def test_colorado_full_download_hash_and_quality_are_not_state_validation(research):
    site = next(row for row in research['measurement_sites'] if row['measurement_site_id'] == 'US_CO01')
    assert site['catalog_source_id'] is None
    assert site['source_id'] == 'metadata:US_CO01'
    assert site['file_size_bytes'] == 1110495125
    assert site['file_sha256_from_manifest'] == (
        '42b558632b2be6fc9e61e4b47fceef8ab2800cd0c76bd0d5f35b6c942f0e740d'
    )
    assert site['file_sha256_independently_verified'] is True
    assert site['file_manifest_url'] == 'https://api.osf.io/v2/files/6a011a15d2b21bda96790083/'
    audit = site['full_campaign_audit']
    assert date.fromisoformat(audit['audited_on']) == date(2026, 12, 17)
    assert audit['rows'] == 26488020 == sum(audit['quality_counts'].values())
    assert audit['quality_counts'] == {'0': 22964360, '2': 3523660}
    assert audit['frequency_qi0']['samples'] == audit['quality_counts']['0']
    assert audit['longest_excluded_quality_run_rows'] == 2552058
    assert all(audit[key] == 0 for key in ('invalid_timestamp_rows', 'positive_gap_intervals',
                                         'duplicate_timestamps', 'backward_intervals',
                                         'qi0_nonfinite_frequency_rows', 'qi0_out_of_range_rows'))
    assert audit['validated_reference_window']['rows'] == 3600
    assert next(row for row in research['states'] if row['code'] == 'CO')['fingerprint_status'] == 'research_candidate'
    assert research['summary']['verified_state_specific'] == 0


def test_observed_colorado_rows_import_as_millihertz_deviations(tmp_path, research):
    from audioanalysisx1.grid_reference import GridReference

    # Exact first two public HTTP206 records, not invented localization data.
    path = tmp_path / 'observed_colorado.csv'
    path.write_text('Time;f60;QI\n'
                    '2024-01-16 23:38:35;-22.203218999997887;0\n'
                    '2024-01-16 23:38:36;-25.560452999997096;0\n', encoding='utf-8')
    site = next(row for row in research['measurement_sites'] if row['measurement_site_id'] == 'US_CO01')
    reference = GridReference.from_csv(
        path, region=site['candidate_grid_id'], source_url=site['evidence_urls'][1],
        nominal_hz=60, timestamp_column='Time', frequency_column='f60',
        frequency_unit='mHz_deviation', delimiter=';', timezone='UTC',
        quality_column='QI', valid_quality_values=('0',),
    )
    assert reference._frequencies.tolist() == pytest.approx([
        60 - 22.203218999997887 / 1000, 60 - 25.560452999997096 / 1000,
    ])
    assert reference._timestamps[1] - reference._timestamps[0] == 1


def test_http_citations_and_document_table_match_inventory(research):
    rows = research['methods'] + research['measurement_sites'] + research['states']
    for row in rows:
        for url in row['evidence_urls']:
            parsed = urlsplit(url)
            assert parsed.scheme in {'http', 'https'} and parsed.hostname
    text = (Path(__file__).resolve().parents[1] / 'docs' / 'US_STATE_ENF_FINGERPRINTS.md').read_text(
        encoding='utf-8')
    codes = {row['code'] for row in research['states']}
    table = [line.split('|') for line in text.splitlines() if line.startswith('| ')
             and line.split('|')[1].strip() in codes]
    assert len(table) == 51
    assert {cells[1].strip() for cells in table} == codes
    statuses = {row['code']: row['fingerprint_status'] for row in research['states']}
    for cells in table:
        assert cells[4].strip().strip('`') == statuses[cells[1].strip()]
