"""Rebuild the synthetic demo database in the application folder."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from twin import build_database


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replace', action='store_true', help='replace the existing demo database')
    args = parser.parse_args()
    destination = Path(__file__).resolve().with_name('campus_demo.sqlite')
    if destination.exists() and not args.replace:
        parser.exit(0, 'Demo database already exists.\n')
    with TemporaryDirectory(dir=destination.parent) as work:
        staged = Path(work) / destination.name
        build_database(staged)
        staged.replace(destination)
    print(f'Built {destination.name}')


if __name__ == '__main__':
    main()
