# Copyright The Hubtty Authors.
#
# Licensed under the Apache License, Version 2.0 (the "License"); you may
# not use this file except in compliance with the License. You may obtain
# a copy of the License at
#
#      http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS, WITHOUT
# WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied. See the
# License for the specific language governing permissions and limitations
# under the License.

import sys

import pytest

from hubtty.app import main


def test_print_palette_includes_generated_styles(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['hubtty', '--print-palette'])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    names = capsys.readouterr().out.splitlines()
    assert names == sorted(set(names))
    assert {'link', 'link-on-md-blockcode', 'focused-link-on-md-blockcode',
            'syn-keyword-on-md-blockcode', 'syn-keyword-on-added-line'} <= set(names)
