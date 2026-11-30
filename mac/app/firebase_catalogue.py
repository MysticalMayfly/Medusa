"""Build the Mac UI's catalogue from the Pipeline master and a profile cache."""
import collections
from datetime import date
import importlib.util
from pathlib import Path

from .pipeline_catalogue import title_for_app


PIPELINE = Path.home() / 'Desktop/Medusa/Pipeline'


def load_pipeline(path=PIPELINE):
    path = Path(path)
    spec = importlib.util.spec_from_file_location('medusa_pipeline_export', path / 'firebase_export.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.load_catalogue(path / 'Medusa.db')


def build_catalogue(records, marks, today=None, theme='dark'):
    today = today or date.today().isoformat()
    titles, platforms, services = [], {}, {}
    counts = collections.Counter()
    for mid, record in records.items():
        title = title_for_app(record)
        if title is None:
            continue
        mark = marks.get(mid, {})
        title['watched'] = mark.get('watched') is True
        title['watched_at'] = mark.get('watched_at')
        title['interested'] = mark.get('interested') is True
        progress = mark.get('progress') or {}
        title['prog_season'] = progress.get('season')
        title['prog_episode'] = progress.get('episode')
        title['prog_at'] = progress.get('at')
        titles.append(title)
        for platform in record.get('platforms') or []:
            if platform.get('id') and platform.get('name'):
                platforms[platform['id']] = {'slug': platform['id'], 'name': platform['name'], 'colour': None, 'icon': None, 'sort': 0}
        for offer in title['watch']:
            if offer.get('code') and offer.get('name'):
                service = services.setdefault(offer['code'], {'code': offer['code'], 'name': offer['name'], 'colour': '#8B8A96', 'free': True, 'sort': 0})
                service['free'] &= offer['type'] in ('free', 'ads')
        for kind, names in title['tags'].items():
            counts.update((kind, name) for name in names)
    tags = [{'kind': kind, 'name': name, 'colour': None, 'n': count} for (kind, name), count in sorted(counts.items())]
    lists, items = [], []
    for year in range(int(today[:4]), int(today[:4]) - 6, -1):
        eligible = [t for t in titles if t['type'] == 'movie' and t['years'] == str(year) and 'Horror' in t['tags']['genre']]
        eligible.sort(key=lambda t: (-(t['score'] if t['score'] is not None else -1), t['title']))
        if eligible:
            lists.append({'id': year, 'name': f'Horror {year}', 'kind': 'year', 'year': year, 'genre': 'Horror', 'meta': {}})
            items.extend([year, t['id'], position, '', ''] for position, t in enumerate(eligible))
    return {'platforms': sorted(platforms.values(), key=lambda p: p['name']), 'services': sorted(services.values(), key=lambda s: s['name']),
            'tags': tags, 'titles': titles, 'lists': lists, 'list_items': items, 'theme': theme,
            'reviews_open': 0, 'enrich': None, 'today': today}
