"""Offline date/quality indexing and bounded reference extraction, without audio/network I/O."""

import argparse
import json
import logging
import math
from pathlib import Path
import sys

from ..grid_archive import ArchiveIndex, build_index
from ..grid_reference import _timestamp


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    build = commands.add_parser('build', help='Stream/hash an unquoted UTC Time;f60;QI archive once')
    build.add_argument('--source', type=Path, required=True)
    build.add_argument('--index', type=Path, required=True, help='New index file; existing files never overwritten')
    build.add_argument('--source-url', required=True, help='Operator-supplied publisher provenance URL, not fetched')
    build.add_argument('--expected-sha256', help='Reject a source that differs from this published/expected hash')
    summary = commands.add_parser('summary', help='Read index totals offline, without rehashing the source')
    summary.add_argument('--index', type=Path, required=True)
    listing = commands.add_parser('list', help='Inspect indexed hourly quality for a UTC calendar date')
    listing.add_argument('--index', type=Path, required=True)
    listing.add_argument('--date', required=True, help='UTC YYYY-MM-DD')
    listing.add_argument('--quality', choices=['any', 'clean'], default='any',
                         help='Filter reported blocks only; clean means no excluded/missing observed slots')
    extract = commands.add_parser('extract', help='Preserve all raw quality slots in an exact [start,end) window')
    extract.add_argument('--index', type=Path, required=True)
    extract.add_argument('--start', required=True, help='UTC epoch seconds or offset-bearing ISO8601')
    stop = extract.add_mutually_exclusive_group(required=True)
    stop.add_argument('--end', help='Exclusive UTC epoch/offset ISO8601 end')
    stop.add_argument('--duration', type=float, help='Positive finite window seconds')
    extract.add_argument('--output-dir', type=Path, required=True, help='New extraction directory')
    extract.add_argument('--require-clean', action='store_true', help='Reject quality failures or absent one-second slots; never drop them')
    extract.add_argument('--verify-source', action='store_true', help='Rehash the entire source in addition to selected-block hashes')
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if args.command == 'build':
            logging.basicConfig(level=logging.INFO, format='%(message)s')
            print(f'Indexing local archive: {args.source}', file=sys.stderr)
            result = build_index(args.source, args.index, args.source_url, args.expected_sha256).summary()
        else:
            index = ArchiveIndex(args.index)
            if args.command == 'summary':
                result = index.summary()
            elif args.command == 'list':
                result = {'date_utc': args.date, 'quality_filter': args.quality,
                          'blocks': index.list_blocks(args.date, clean_only=args.quality == 'clean'),
                          'scope': 'Indexed observations, not a new source integrity check or state fingerprint'}
            else:
                start = _timestamp(args.start)
                if args.duration is not None:
                    if not math.isfinite(args.duration) or args.duration <= 0:
                        raise ValueError('--duration must be positive and finite')
                    end = start + args.duration
                else:
                    end = _timestamp(args.end)
                result = index.extract(start, end, args.output_dir, args.require_clean, args.verify_source)
        print(json.dumps(result, indent=2, allow_nan=False))
        return 0
    except KeyboardInterrupt:
        print('Interrupted; any .part files are incomplete and retained for inspection', file=sys.stderr)
        return 130
    except (ValueError, OSError, RuntimeError, OverflowError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
