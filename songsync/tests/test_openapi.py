# -*- coding: utf-8 -*-

##########################################################################
# OpenLP - Open Source Lyrics Projection                                 #
# ---------------------------------------------------------------------- #
# Copyright (c) 2008-2024 OpenLP Developers                              #
# ---------------------------------------------------------------------- #
# This program is free software: you can redistribute it and/or modify   #
# it under the terms of the GNU General Public License as published by   #
# the Free Software Foundation, either version 3 of the License, or      #
# (at your option) any later version.                                    #
#                                                                        #
# This program is distributed in the hope that it will be useful,        #
# but WITHOUT ANY WARRANTY; without even the implied warranty of         #
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the          #
# GNU General Public License for more details.                           #
#                                                                        #
# You should have received a copy of the GNU General Public License      #
# along with this program.  If not, see <https://www.gnu.org/licenses/>. #
##########################################################################
"""
Tests that openapi.yaml, and the examples in API.md, match what the SongSync server does.
"""
import json
import re
import uuid

import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker

from test_server import APP_PATH, load_server

TOKEN = 'dev-token'
SPEC = yaml.safe_load((APP_PATH.parent / 'openapi.yaml').read_text(encoding='utf-8'))
SCHEMAS = SPEC['components']['schemas']
SONG = {'uuid': str(uuid.uuid4()), 'title': 'Amazing Grace', 'openlyrics': '<song/>', 'last_modified': None,
        'base_revision': None}


@pytest.fixture
def client(monkeypatch, tmp_path):
    client = load_server(monkeypatch, tmp_path / 'songs.sqlite', token=TOKEN)
    client.environ_base['HTTP_AUTHORIZATION'] = f'Bearer {TOKEN}'
    return client


def validator(schema):
    # The components are where the schema's references lead.
    return Draft202012Validator({**schema, 'components': SPEC['components']}, format_checker=FormatChecker())


def resolve(node):
    """Follow a ``$ref`` within the spec"""
    while '$ref' in node:
        target = SPEC
        for key in node['$ref'].removeprefix('#/').split('/'):
            target = target[key]
        node = target
    return node


def properties(schema):
    """The fields of an object schema, those of its ``allOf`` parts included"""
    schema = resolve(schema)
    fields = dict(schema.get('properties', {}))
    for part in schema.get('allOf', []):
        fields.update(properties(part))
    return fields


def undocumented(value, schema, path=''):
    """The fields in a reply that the spec does not mention, which a plain validation lets through"""
    schema = resolve(schema)
    if isinstance(value, list):
        return [name for item in value for name in undocumented(item, schema.get('items', {}), f'{path}[]')]
    if not isinstance(value, dict):
        return []
    fields = properties(schema)
    names = [f'{path}.{name}' for name in value if name not in fields]
    for name in value.keys() & fields.keys():
        names += undocumented(value[name], fields[name], f'{path}.{name}')
    return names


def check(response, method, path, status=200):
    """Check a JSON reply against the spec's reply for that operation and status, and return it"""
    assert response.status_code == status
    documented = resolve(SPEC['paths'][path][method]['responses'][str(status)])
    schema = documented['content']['application/json']['schema']
    reply = response.get_json()
    validator(schema).validate(reply)
    assert undocumented(reply, schema) == []
    return reply


def push(client, **changes):
    """Push SONG with ``changes`` and return its result, checking the request and the reply"""
    body = {'client': 'test', 'version': '1', 'protocol': 1, 'instance': 'Church', 'songs': [{**SONG, **changes}]}
    validator(SCHEMAS['Push']).validate(body)
    (result,) = check(client.post('/api/songs/sync', json=body), 'post', '/api/songs/sync')['results']
    return result


def test_same_endpoints(client):
    """The spec has every endpoint of the API, and no others"""
    served = {(rule.rule.replace('<song_uuid>', '{uuid}'), method.lower())
              for rule in client.server.app.url_map.iter_rules() for method in rule.methods - {'HEAD', 'OPTIONS'}
              if rule.rule == '/health' or rule.rule.startswith('/api/')}

    assert served == {(path, method) for path, methods in SPEC['paths'].items() for method in methods}


def test_token_needed_where_the_spec_says(client):
    """Without a token, only the operations with an empty ``security`` answer"""
    del client.environ_base['HTTP_AUTHORIZATION']
    for path, methods in SPEC['paths'].items():
        for method, operation in methods.items():
            response = client.open(path.replace('{uuid}', SONG['uuid']), method=method.upper())
            check(response, method, path, 200 if operation.get('security') == [] else 401)


def test_replies_match(client):
    """Every kind of reply has the fields and types in the spec"""
    check(client.get('/health'), 'get', '/health')
    statuses = [push(client)['status'], push(client)['status'], push(client, title='Edited')['status'],
                push(client, title='Edited', base_revision=1)['status']]
    for deleted in (False, True):
        if deleted:
            deletion = {'uuid': SONG['uuid'], 'deleted': True, 'base_revision': 2}
            validator(SCHEMAS['Push']).validate({'songs': [deletion]})
            check(client.post('/api/songs/sync', json={'songs': [deletion]}), 'post', '/api/songs/sync')
        (change,) = check(client.get('/api/songs/changes?since=0&include_deleted=1'), 'get',
                          '/api/songs/changes')['songs']
        (listed,) = check(client.get('/api/songs'), 'get', '/api/songs')
        assert change['deleted'] is listed['deleted'] is deleted

    assert statuses == ['created', 'unchanged', 'conflict', 'updated']
    assert set(statuses) == set(SCHEMAS['PushResult']['properties']['status']['enum'])
    xml = client.get(f'/api/songs/{SONG["uuid"]}')
    assert xml.mimetype in SPEC['paths']['/api/songs/{uuid}']['get']['responses']['200']['content']


def test_errors_match(client):
    check(client.get(f'/api/songs/{uuid.uuid4()}'), 'get', '/api/songs/{uuid}', 404)
    check(client.post('/api/songs/sync', json={}), 'post', '/api/songs/sync', 400)


@pytest.mark.parametrize('changes', [{'uuid': 'x'}, {'title': None}, {'openlyrics': ''}, {'openlyrics': None},
                                     {'base_revision': '1'}, {'last_modified': 5}, {'deleted': 'yes'}])
def test_same_songs_refused(client, changes):
    """A song the server refuses is not valid in the spec either"""
    body = {'songs': [{**SONG, **changes}]}

    assert client.post('/api/songs/sync', json=body).status_code == 400
    assert not validator(SCHEMAS['Push']).is_valid(body)


def test_api_md_examples_match():
    """The JSON examples in API.md, in the order they appear, are valid in the spec"""
    text = (APP_PATH.parent / 'API.md').read_text(encoding='utf-8')
    examples = [json.loads(block) for block in re.findall(r'```json\n(.*?)```', text, re.DOTALL)]
    names = ['Health', 'Changes', 'Push', 'PushReply', 'Error']

    assert len(examples) == len(names)
    for name, example in zip(names, examples):
        validator(SCHEMAS[name]).validate(example)
        assert name == 'Push' or undocumented(example, SCHEMAS[name]) == []
