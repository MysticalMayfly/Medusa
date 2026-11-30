"""Add extra Horror on Indian OTT years (made with the india-ott-film-finder skill) to the database.

Usage: python3 -m app.import_years seed/horror_ott_2021-2023.json [--apply]
"""
import argparse, json
from pathlib import Path
from . import db
from .importer import Importer


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path'); ap.add_argument('--apply', action='store_true')
    a = ap.parse_args()
    data = json.loads(Path(a.path).read_text())
    c = db.connect()
    with db.write_lock:
        c.execute('BEGIN IMMEDIATE')
        try:
            before = c.execute('SELECT COUNT(*) FROM titles').fetchone()[0]
            imp = Importer(c)
            imp.horror_html(data)
            after = c.execute('SELECT COUNT(*) FROM titles').fetchone()[0]
            (c.commit if a.apply else c.rollback)()
        except Exception:
            c.rollback(); raise
    print('\n'.join(imp.log['lists']))
    print(f'Titles {before} -> {after}; added {len(imp.log["added"])}, matched existing {len(imp.log["merged"])}, possible duplicates {len(imp.log["dupes"])}')
    print('Applied.' if a.apply else 'Dry run, nothing changed.')


if __name__ == '__main__':
    main()
