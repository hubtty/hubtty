# Copyright The Hubtty Authors.

import pytest
import voluptuous as v
from xdg import BaseDirectory

from hubtty.config import Config, ConfigSchema


@pytest.mark.parametrize(('api_url', 'expected'), [
    (None, 'https://api.github.com/'),
    ('https://github.example.com/api/v3', 'https://github.example.com/api/v3/'),
    ('https://github.example.com/api/v3/', 'https://github.example.com/api/v3/'),
])
def test_load_api_url(tmp_path, monkeypatch, api_url, expected):
    path = tmp_path / 'hubtty.yaml'
    contents = 'servers:\n  - name: test\n    git-root: ~/hubtty/\n'
    if api_url is not None:
        contents += f'    api-url: {api_url}\n'
    path.write_text(contents)
    monkeypatch.setattr(Config, 'getToken', lambda *_: 'test-token')
    monkeypatch.setattr(BaseDirectory, 'save_data_path', lambda *_: str(tmp_path))
    monkeypatch.setattr(BaseDirectory, 'get_runtime_dir', lambda **_: str(tmp_path))

    config = Config(path=str(path))

    assert config.api_url == expected
    assert config.url == 'https://github.com/'
    assert config.git_url == 'https://github.com/'


@pytest.mark.parametrize(('setting', 'expected'), [
    (None, 'sensitive'), ('sensitive', 'sensitive'),
    ('insensitive', 'insensitive'), ('smartcase', 'smartcase'),
])
def test_load_search_case(tmp_path, monkeypatch, setting, expected):
    path = tmp_path / 'hubtty.yaml'
    contents = 'servers:\n  - name: test\n    git-root: ~/hubtty/\n'
    if setting is not None:
        contents += f'search-case: {setting}\n'
    path.write_text(contents)
    monkeypatch.setattr(Config, 'getToken', lambda *_: 'test-token')
    monkeypatch.setattr(BaseDirectory, 'save_data_path', lambda *_: str(tmp_path))
    monkeypatch.setattr(BaseDirectory, 'get_runtime_dir', lambda **_: str(tmp_path))

    assert Config(path=str(path)).search_case == expected


def test_schema_rejects_invalid_search_case():
    data = {'servers': [{'name': 'test', 'git-root': '/tmp/repos'}], 'search-case': 'ignore'}
    with pytest.raises(v.Invalid, match=r"@ data\['search-case'\]"):
        ConfigSchema().getSchema(data)(data)


@pytest.fixture
def tab_marker_config():
    return {'servers': [{'name': 'test', 'git-root': '/tmp/repos'}]}


@pytest.mark.parametrize('marker', ['', '»', '>', '→', 'e\u0301'])
def test_schema_accepts_tab_marker(tab_marker_config, marker):
    tab_marker_config['tab-marker'] = marker
    schema = ConfigSchema().getSchema(tab_marker_config)
    assert schema(tab_marker_config)['tab-marker'] == marker


@pytest.mark.parametrize('marker', [
    '>>', '界', '\u0301', '\n', '>\n', '>\t', '>\x1b', 1, None,
])
def test_schema_rejects_invalid_tab_marker(tab_marker_config, marker):
    tab_marker_config['tab-marker'] = marker
    schema = ConfigSchema().getSchema(tab_marker_config)
    with pytest.raises(v.Invalid, match=r"@ data\['tab-marker'\]"):
        schema(tab_marker_config)
