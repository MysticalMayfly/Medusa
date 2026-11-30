"""Translate Pipeline catalogue records for the Mac UI without importing account state."""
import re


def local_id(value):
    match = re.fullmatch(r'(MD|MS)([0-9]+)', value or '')
    if not match:
        return None
    number = int(match.group(2))
    if not 1 <= number <= 1_073_741_823 or match.group(2) != str(number).zfill(6):
        return None
    return 2 * number + (match.group(1) == 'MS')


def remote_id(value):
    if type(value) is not int or not 2 <= value <= 2_147_483_647:
        return None
    return ('MS' if value % 2 else 'MD') + str(value // 2).zfill(6)


def _image(value, size):
    if not isinstance(value, str) or not re.fullmatch(r'/(poster|backdrop)/[a-zA-Z0-9_./{}%-]+', value):
        return None
    return 'https://images.justwatch.com' + value.replace('{profile}', size).replace('{format}', 'webp')


def _score(row):
    votes = row.get('imdb_votes') or 0
    parts = [(row.get('rotten_tomatoes'), 4),
             ((row['imdb_score'] * 10 if row.get('imdb_score') is not None else None),
              4 * min(1, votes / 500) if votes else 2),
             ((row['tmdb_score'] * 10 if row.get('tmdb_score') is not None else None), 1)]
    parts = [(value, weight) for value, weight in parts if value is not None and weight > 0]
    if not parts:
        return None
    return round((sum(value * weight for value, weight in parts) + 60) / (sum(weight for _, weight in parts) + 1), 1)


def title_for_app(row):
    ident = local_id(row.get('medusa_id'))
    if ident is None or row.get('deleted') or not row.get('title'):
        return None
    genres = [s.strip() for s in (row.get('genres') or '').split(',') if s.strip()]
    offers = []
    for offer in row.get('offers') or []:
        kind = (offer.get('type') or '').lower()
        link = offer.get('link') or ''
        if kind not in ('flatrate', 'free', 'ads', 'rent', 'buy') or not link.startswith('https://') or offer.get('link_status') == 'broken':
            continue
        offers.append({'code': offer.get('justwatch_tag'), 'pkg': offer.get('justwatch_tag'),
                       'name': offer.get('justwatch_platform') or '', 'type': kind, 'url': link})
    trailer = next((t for t in row.get('trailers') or [] if t.get('include') == 'yes' and t.get('status') == 'active' and t.get('youtube_id')), {})
    posters = row.get('posters') or []
    backdrops = row.get('backdrops') or []
    streaming = [o for o in offers if o['type'] in ('flatrate', 'free', 'ads')]
    episodes = row.get('season_episodes') or []
    return {
        'id': ident, 'pipeline_id': row['medusa_id'], 'title': row['title'], 'type': row.get('kind'),
        'years': str(row['year']) if row.get('year') else None, 'platform': row.get('main_platform_id'),
        'episodes': episodes, 'seasons': len(episodes), 'total_episodes': sum(episodes), 'notes': None,
        'watched': False, 'watched_at': None, 'interested': False, 'placeholder': False,
        'prog_season': None, 'prog_episode': None, 'prog_at': None,
        'tags': {'genre': genres, 'franchise': [row['franchise_name']] if row.get('franchise_name') else [], 'studio': []},
        'overview': row.get('summary'), 'tagline': row.get('tagline'), 'runtime': row.get('runtime'),
        'imdb_id': row.get('imdb_id'), 'imdb_rating': row.get('imdb_score'), 'imdb_votes': row.get('imdb_votes'),
        'rt_score': row.get('rotten_tomatoes'), 'tmdb_rating': row.get('tmdb_score'),
        'tmdb_id': row.get('tmdb_id'), 'tmdb_type': 'tv' if row.get('kind') == 'show' else 'movie',
        'tmdb_title': row.get('original_title'), 'tmdb_genres': genres,
        'poster_id': _image(posters[0].get('poster_url'), 's718') if posters else None,
        'backdrop_id': _image(backdrops[0].get('backdrop_url'), 's1920') if backdrops else None,
        'trailer_key': trailer.get('youtube_id'), 'trailer_ok': 1 if trailer else None,
        'watch': offers, 'ott': list(dict.fromkeys(o['code'] for o in streaming if o['code'])),
        'avail': bool(offers), 'score': _score(row), 'open_reviews': 0,
        'source': 'Pipeline', 'match_status': 'matched' if row.get('tmdb_id') else 'none',
        'created_at': row.get('updated_at'), 'updated_at': row.get('updated_at'), 'reviews': [],
        'india': None, 'providers': None, 'networks': None, 'next_ep': None, 'prev_ep': None,
    }
