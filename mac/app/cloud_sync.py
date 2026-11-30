"""Synchronize the Mac app's personal marks with its selected Supabase account.

The local outbox and each user edit commit together. Cloud refreshes never generate
new outbox entries and never replace an unsent local edit. Unmatched titles stay
queued until a trustworthy TMDB identity is available.
"""
import json
import sqlite3
from datetime import datetime, timezone, timedelta


def install(c):
    c.executescript('''
    CREATE TABLE IF NOT EXISTS medusa_sync_control (id INTEGER PRIMARY KEY CHECK(id=1), suppress INTEGER NOT NULL, initialized INTEGER NOT NULL);
    INSERT OR IGNORE INTO medusa_sync_control VALUES (1,0,0);
    CREATE TABLE IF NOT EXISTS medusa_sync_outbox (id INTEGER PRIMARY KEY AUTOINCREMENT, local_title_id INTEGER NOT NULL,
      kind TEXT NOT NULL, value TEXT NOT NULL, created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS medusa_sync_versions (local_title_id INTEGER NOT NULL, cloud_title_id INTEGER NOT NULL,
      kind TEXT NOT NULL, stamp TEXT NOT NULL, PRIMARY KEY(local_title_id,cloud_title_id,kind));
    CREATE TRIGGER IF NOT EXISTS medusa_queue_watched AFTER UPDATE OF watched ON titles
    WHEN OLD.watched IS NOT NEW.watched AND (SELECT suppress FROM medusa_sync_control WHERE id=1)=0
    BEGIN INSERT INTO medusa_sync_outbox(local_title_id,kind,value,created_at)
      VALUES(NEW.id,'watched',json_object('on',json(CASE WHEN NEW.watched THEN 'true' ELSE 'false' END),'at',NEW.watched_at),strftime('%Y-%m-%dT%H:%M:%fZ','now')); END;
    CREATE TRIGGER IF NOT EXISTS medusa_queue_interested AFTER UPDATE OF interested ON titles
    WHEN OLD.interested IS NOT NEW.interested AND (SELECT suppress FROM medusa_sync_control WHERE id=1)=0
    BEGIN INSERT INTO medusa_sync_outbox(local_title_id,kind,value,created_at)
      VALUES(NEW.id,'interested',json_object('on',json(CASE WHEN NEW.interested THEN 'true' ELSE 'false' END)),strftime('%Y-%m-%dT%H:%M:%fZ','now')); END;
    CREATE TRIGGER IF NOT EXISTS medusa_queue_progress AFTER UPDATE OF prog_season,prog_episode,prog_at ON titles
    WHEN (OLD.prog_season IS NOT NEW.prog_season OR OLD.prog_episode IS NOT NEW.prog_episode OR OLD.prog_at IS NOT NEW.prog_at)
      AND (SELECT suppress FROM medusa_sync_control WHERE id=1)=0
    BEGIN INSERT INTO medusa_sync_outbox(local_title_id,kind,value,created_at)
      VALUES(NEW.id,'progress',json_object('season',NEW.prog_season,'episode',NEW.prog_episode,'at',NEW.prog_at),strftime('%Y-%m-%dT%H:%M:%fZ','now')); END;
    ''')


def cloud_id(row):
    try:
        tmdb = int(row['tmdb_id'])
    except (ValueError, TypeError):
        return None
    if tmdb <= 0:
        return None
    kind = row['tmdb_type'] or {'movie': 'movie', 'show': 'tv'}.get(row['type'])
    return tmdb * 2 + (1 if kind == 'tv' else 0) if kind in ('tv','movie') else None


def normalize(stamp):
    if not stamp:
        return None
    import re
    stamp = stamp.replace('Z','+00:00')
    stamp = re.sub(r'\.(\d+)', lambda m: '.'+(m.group(1)+'000000')[:6], stamp)
    try:
        date = datetime.fromisoformat(stamp)
        if date.tzinfo is None:
            return None
        return date.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
    except ValueError:
        return None


def initial_merge(c):
    """Preserve marks from both copies; do this exactly once, without clearing anything."""
    with c:
        if c.execute('SELECT initialized FROM medusa_sync_control WHERE id=1').fetchone()[0]:
            return
        now = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%fZ')
        for row in c.execute('SELECT id,watched,watched_at,interested,prog_season,prog_episode,prog_at FROM titles').fetchall():
            items = []
            if row['watched']:
                items.append(('watched',{'on':True,'at':row['watched_at']},now))
            if row['interested']:
                items.append(('interested',{'on':True},now))
            if row['prog_season'] and normalize(row['prog_at']):
                items.append(('progress',{'season':row['prog_season'],'episode':row['prog_episode'],'at':row['prog_at']},normalize(row['prog_at'])))
            for kind,value,stamp in items:
                if not c.execute('SELECT 1 FROM medusa_sync_outbox WHERE local_title_id=? AND kind=?',(row['id'],kind)).fetchone():
                    c.execute('INSERT INTO medusa_sync_outbox(local_title_id,kind,value,created_at) VALUES (?,?,?,?)',
                              (row['id'],kind,json.dumps(value),stamp))
        c.execute('UPDATE medusa_sync_control SET initialized=1 WHERE id=1')


def send_pending(c, profile, send):
    counts={}
    for title in c.execute('SELECT id,type,tmdb_type,tmdb_id FROM titles').fetchall():
        target=cloud_id(title)
        if target is not None:
            counts[target]=counts.get(target,0)+1
    pending = c.execute('''SELECT o.*,t.type,t.tmdb_type,t.tmdb_id FROM medusa_sync_outbox o
      LEFT JOIN titles t ON t.id=o.local_title_id ORDER BY o.id''').fetchall()
    batch=[]
    for row in pending:
        target=cloud_id(row)
        if target is None or counts.get(target)!=1:
            continue
        stamp=normalize(row['created_at'])
        if stamp is None:
            continue
        # Distinguish fast repeated edits recorded in the same SQLite millisecond.
        dt=datetime.fromisoformat(stamp.replace('Z','+00:00'))+timedelta(microseconds=row['id']%1000)
        stamp=dt.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
        event={'profile_id':profile,'title_id':target,'kind':row['kind'],'value':json.loads(row['value']),
               'device':'mac','created_at':stamp}
        batch.append((row,event))
    for start in range(0,len(batch),100):
        group=batch[start:start+100]
        send([event for _,event in group])
        with c:
            for row,event in group:
                c.execute('INSERT INTO medusa_sync_versions VALUES (?,?,?,?) ON CONFLICT(local_title_id,cloud_title_id,kind) DO UPDATE SET stamp=max(stamp,excluded.stamp)',
                          (row['local_title_id'],event['title_id'],row['kind'],event['created_at']))
                c.execute('DELETE FROM medusa_sync_outbox WHERE id=?',(row['id'],))
    return len(batch)


def apply_cloud(c, rows):
    with c:
        c.execute('UPDATE medusa_sync_control SET suppress=1 WHERE id=1')
        mapping={}
        for row in c.execute('SELECT id,type,tmdb_type,tmdb_id FROM titles').fetchall():
            target=cloud_id(row)
            if target is not None:
                mapping.setdefault(target,[]).append(row['id'])
        for remote in rows:
            matches=mapping.get(remote['title_id'],[])
            if len(matches)!=1:
                continue
            local=matches[0]
            for kind,clock,fields in (
                ('watched','watched_updated_at',('watched','watched_at')),
                ('interested','interested_updated_at',('interested',)),
                ('progress','progress_updated_at',('prog_season','prog_episode','prog_at')),
            ):
                if c.execute('SELECT 1 FROM medusa_sync_outbox WHERE local_title_id=? AND kind=?',(local,kind)).fetchone():
                    continue
                stamp=normalize(remote.get(clock) or remote.get('updated_at'))
                if stamp is None:
                    continue
                previous=c.execute('SELECT stamp FROM medusa_sync_versions WHERE local_title_id=? AND cloud_title_id=? AND kind=?',(local,remote['title_id'],kind)).fetchone()
                if previous and previous[0]>=stamp:
                    continue
                values=[int(bool(remote.get(field))) if field in ('watched','interested') else remote.get(field) for field in fields]
                current=c.execute('SELECT '+','.join(fields)+' FROM titles WHERE id=?',(local,)).fetchone()
                if current is not None and tuple(current)!=tuple(values):
                    c.execute("UPDATE titles SET "+','.join(field+'=?' for field in fields)+",updated_at=strftime('%Y-%m-%dT%H:%M:%SZ','now') WHERE id=?",(*values,local))
                c.execute('INSERT INTO medusa_sync_versions VALUES (?,?,?,?) ON CONFLICT(local_title_id,cloud_title_id,kind) DO UPDATE SET stamp=excluded.stamp',(local,remote['title_id'],kind,stamp))
        c.execute('UPDATE medusa_sync_control SET suppress=0 WHERE id=1')


def sync_cycle(c, user_id, api):
    import uuid
    user_id=str(uuid.UUID(user_id))
    links=api('GET','account_profile_links?select=profile_id&user_id=eq.'+user_id)
    if not isinstance(links,list) or len(links)!=1:
        raise ValueError('Selected account does not have exactly one profile')
    profile=links[0]['profile_id']
    canonical='g'+user_id.replace('-','')
    if profile not in ('p1',canonical):
        raise ValueError('Selected account has an unexpected profile ID')
    initial_merge(c)
    sent=send_pending(c,profile,lambda events: api('POST','profile_events',events))
    rows=[]
    while True:
        page=api('GET','profile_titles?select=*&profile_id=eq.%s&order=title_id&limit=1000&offset=%d' % (profile,len(rows)))
        if not isinstance(page,list):
            raise ValueError('Unexpected profile data response')
        rows.extend(page)
        if len(page)<1000: break
    apply_cloud(c,rows)
    return sent,len(rows)


def rest_api(env):
    import urllib.request
    key=env['SUPABASE_SERVICE_ROLE_KEY']
    base=env['SUPABASE_URL'].rstrip('/')+'/rest/v1/'
    def request(method,path,body=None):
        headers={'apikey':key,'Authorization':'Bearer '+key,'Accept':'application/json','Content-Type':'application/json'}
        if method=='POST': headers['Prefer']='return=minimal'
        req=urllib.request.Request(base+path,headers=headers,method=method,
            data=json.dumps(body).encode() if body is not None else None)
        with urllib.request.urlopen(req,timeout=20) as response:
            raw=response.read()
        return json.loads(raw) if raw else None
    return request


def run_once():
    import fcntl
    import os
    from pathlib import Path
    root=Path.home()
    config_dir=root/'Library/Application Support/Medusa'
    account_file=config_dir/'mac-sync-account.json'
    env_file=root/'Desktop/Medusa/.supabase.env'
    data_file=root/'Desktop/Medusa Mac/data/medusa.db'
    if not account_file.is_file() or not env_file.is_file() or not data_file.is_file():
        raise FileNotFoundError('Mac sync account, Supabase configuration, or Mac database is missing')
    user_id=json.loads(account_file.read_text())['user_id']
    env={}
    for line in env_file.read_text().splitlines():
        if '=' in line and not line.lstrip().startswith('#'):
            key,value=line.split('=',1); env[key.strip()]=value.strip()
    lock=os.open(str(config_dir/'mac-sync.lock'),os.O_CREAT|os.O_RDWR,0o600)
    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        c=sqlite3.connect(str(data_file),timeout=30)
        c.row_factory=sqlite3.Row
        try:
            c.execute('PRAGMA busy_timeout=30000')
            install(c)
            return sync_cycle(c,user_id,rest_api(env))
        finally: c.close()
    finally: os.close(lock)


if __name__=='__main__':
    sent,downloaded=run_once()
    print('Mac profile sync: %d events sent, %d cloud title states checked' % (sent,downloaded))
