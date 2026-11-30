"""Profile-mark merge rules shared with the Android client."""
import json
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .firebase_outbox import _instant
from .pipeline_catalogue import local_id


def merge_mark(remote, operation):
    field = operation['field']
    if field not in ('watched', 'interested', 'progress'):
        raise ValueError('Invalid mark field')
    candidate = operation['value']
    if field != 'progress' and not isinstance(candidate, bool):
        raise ValueError('Expected a boolean')
    if field == 'progress' and candidate is not None and not isinstance(candidate, dict):
        raise ValueError('Invalid progress')
    operation_id = operation['operation_id']
    if not operation_id or len(operation_id) > 128:
        raise ValueError('Invalid operation ID')
    current_key = None
    timestamp = remote.get(field + '_updated_at')
    old_id = remote.get(field + '_operation_id')
    if timestamp and old_id:
        try:
            current_key = (_instant(timestamp), old_id)
        except (ValueError, TypeError):
            pass
    next_key = (_instant(operation['changed_at']), operation_id)
    if current_key is not None:
        if current_key > next_key:
            return remote.copy()
        if current_key == next_key:
            if remote.get(field) != candidate or (field == 'watched' and remote.get('watched_at') != operation.get('watched_at')):
                raise ValueError('Conflicting values share an operation ID')
            return remote.copy()
    result = remote.copy()
    result[field] = candidate
    if field == 'watched':
        result['watched_at'] = operation.get('watched_at')
    result[field + '_updated_at'] = operation['changed_at']
    result[field + '_operation_id'] = operation_id
    return result


def encode_value(value):
    if value is None:
        return {'nullValue': None}
    if isinstance(value, bool):
        return {'booleanValue': value}
    if isinstance(value, int):
        return {'integerValue': str(value)}
    if isinstance(value, str):
        return {'stringValue': value}
    if isinstance(value, dict):
        return {'mapValue': {'fields': {key: encode_value(val) for key, val in value.items()}}}
    raise ValueError('Unsupported Firestore value')


def decode_value(value):
    if 'nullValue' in value:
        return None
    if 'booleanValue' in value:
        return value['booleanValue']
    if 'integerValue' in value:
        return int(value['integerValue'])
    if 'stringValue' in value:
        return value['stringValue']
    if 'mapValue' in value:
        return {key: decode_value(val) for key, val in value['mapValue'].get('fields', {}).items()}
    raise ValueError('Unsupported Firestore value')


class FirestoreTransport:
    def __init__(self, token, base='https://firestore.googleapis.com/v1/projects/medusa-1e550/databases/(default)/documents'):
        self.token = token
        self.base = base.rstrip('/')

    def request(self, method, path, payload=None):
        body = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.base + path, data=body, method=method,
                          headers={'Authorization': 'Bearer ' + self.token(), 'Content-Type': 'application/json'})
        try:
            with urlopen(request, timeout=30) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            if error.code in (404, 409, 412):
                return error.code, {}
            if error.code == 400:
                try:
                    detail = json.load(error).get('error', {})
                except (ValueError, OSError):
                    detail = {}
                if detail.get('status') == 'FAILED_PRECONDITION':
                    return 412, {}
            raise


class FirestoreMarks:
    def __init__(self, uid, transport, project='medusa-1e550'):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', uid or '') or not re.fullmatch(r'[A-Za-z0-9-]{1,128}', project or ''):
            raise ValueError('Invalid profile ID')
        self.transport = transport
        self.path = '/profiles/' + uid + '/marks/'
        self.document_prefix = 'projects/' + project + '/databases/(default)/documents' + self.path

    def fetch(self):
        result = {}
        page_token = None
        while True:
            query = {'pageSize': 300}
            if page_token:
                query['pageToken'] = page_token
            status, response = self.transport.request('GET', self.path.rstrip('/') + '?' + urlencode(query))
            if status != 200:
                raise RuntimeError('Unable to read profile marks')
            for document in response.get('documents', []):
                title = document['name'].rsplit('/', 1)[-1]
                if local_id(title) is None:
                    raise ValueError('Invalid title ID in profile marks')
                result[title] = {key: decode_value(value) for key, value in document.get('fields', {}).items()}
            page_token = response.get('nextPageToken')
            if not page_token:
                return result

    def send(self, title, operation):
        if local_id(title) is None:
            raise ValueError('Invalid title ID')
        path = self.path + title
        for _ in range(5):
            status, document = self.transport.request('GET', path)
            if status not in (200, 404):
                raise RuntimeError('Unable to read the profile mark')
            old = {key: decode_value(value) for key, value in document.get('fields', {}).items()}
            merged = merge_mark(old, operation)
            if merged == old:
                return
            condition = {'updateTime': document['updateTime']} if status == 200 else {'exists': False}
            encoded = {'writes': [{'update': {'name': self.document_prefix + title,
                                              'fields': {key: encode_value(value) for key, value in merged.items()}},
                                   'currentDocument': condition}]}
            status, _ = self.transport.request('POST', ':commit', encoded)
            if status == 200:
                return
            if status not in (409, 412):
                raise RuntimeError('Unable to save the profile mark')
        raise RuntimeError('Profile mark changed repeatedly; it will be retried later')
