#!/usr/bin/env python3
"""Save everything Medusa keeps in Supabase to a folder on the Mac. Read only: it changes nothing in Supabase.

    python3 scripts/migrate/export_supabase.py            # -> ~/Desktop/Medusa/supabase-export-YYYYMMDD-HHMM/

Uses ~/Desktop/Medusa/.supabase.env (SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY), the same file the upkeeper uses.
Writes one JSON file per table plus users.json (account ids, email, name, picture and the Google id, no tokens)
and manifest.json with the row counts. Load it into the Mac server with:
    python3 server/medusa_api.py import <that folder>
Standard library only.
"""
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime

MASTER_DIR = os.path.expanduser(os.environ.get('MEDUSA_MASTER_DIR', '~/Desktop/Medusa'))
TABLES = {  # table: order (stable paging)
    'services': 'code', 'platforms': 'slug', 'titles': 'id',
    'profiles': 'id', 'profile_titles': 'profile_id,title_id', 'profile_events': 'id', 'account_profile_links': 'user_id',
}


def env():
    out = {}
    for line in open(os.path.join(MASTER_DIR, '.supabase.env')):
        if '=' in line and not line.lstrip().startswith('#'):
            k, v = line.strip().split('=', 1)
            out[k.strip()] = v.strip()
    return out['SUPABASE_URL'].rstrip('/'), out['SUPABASE_SERVICE_ROLE_KEY']


def get(url, key, path, profile=None):
    h = {'apikey': key, 'Authorization': 'Bearer ' + key, 'Accept': 'application/json'}
    if profile:
        h['Accept-Profile'] = profile
    with urllib.request.urlopen(urllib.request.Request(url + path, headers=h), timeout=60) as r:
        return json.load(r)


def table(url, key, name, order, profile=None):
    rows = []
    while True:
        page = get(url, key, '/rest/v1/%s?select=*&order=%s&limit=1000&offset=%d' % (name, order, len(rows)), profile)
        if not isinstance(page, list):
            raise ValueError('Unexpected answer for ' + name)
        rows += page
        if len(page) < 1000:
            return rows


def users(url, key):
    out = []
    for page in range(1, 1001):
        data = get(url, key, '/auth/v1/admin/users?page=%d&per_page=100' % page)
        batch = data.get('users') or []
        for u in batch:
            meta = u.get('user_metadata') or {}
            google = next((i for i in u.get('identities') or [] if i.get('provider') == 'google'), {})
            sub = (google.get('identity_data') or {}).get('sub') or google.get('provider_id') or google.get('id')
            out.append({'id': u['id'], 'email': u.get('email'), 'google_sub': sub,
                        'display_name': meta.get('full_name') or meta.get('name'),
                        'avatar_url': meta.get('avatar_url') or meta.get('picture'),
                        'created_at': u.get('created_at'), 'last_sign_in_at': u.get('last_sign_in_at')})
        if len(batch) < 100:
            return out
    raise ValueError('Too many users')


def main():
    url, key = env()
    folder = os.path.join(MASTER_DIR, 'supabase-export-' + datetime.now().strftime('%Y%m%d-%H%M'))
    os.makedirs(folder, mode=0o700)
    counts = {}
    for name, order in TABLES.items():
        rows = table(url, key, name, order)
        json.dump(rows, open(os.path.join(folder, name + '.json'), 'w'), ensure_ascii=False)
        counts[name] = len(rows)
        print('%-22s %6d rows' % (name, len(rows)), flush=True)
    try:   # the legacy p1 alias, if the internal schema is reachable; optional
        aliases = table(url, key, 'profile_aliases', 'old_id', profile='medusa_internal')
    except urllib.error.HTTPError:
        aliases = []
    json.dump(aliases, open(os.path.join(folder, 'profile_aliases.json'), 'w'))
    counts['profile_aliases'] = len(aliases)
    u = users(url, key)
    json.dump(u, open(os.path.join(folder, 'users.json'), 'w'), ensure_ascii=False)
    counts['users'] = len(u)
    counts['users_with_google_id'] = sum(1 for x in u if x['google_sub'])
    print('%-22s %6d (%d with a Google id)' % ('users', len(u), counts['users_with_google_id']))
    json.dump({'exported_at': datetime.now().astimezone().isoformat(), 'counts': counts},
              open(os.path.join(folder, 'manifest.json'), 'w'), indent=1)
    for f in os.listdir(folder):
        os.chmod(os.path.join(folder, f), 0o600)
    print('Saved to', folder)


if __name__ == '__main__':
    try:
        main()
    except urllib.error.HTTPError as e:
        sys.exit('Supabase answered %d for %s. Nothing was changed.' % (e.code, e.url.split('?')[0]))
