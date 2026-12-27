# Copyright The Hubtty Authors.

import pytest
import voluptuous as v

from hubtty.config import ConfigSchema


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
