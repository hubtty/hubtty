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
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import urwid

from hubtty import keymap, mywid
from hubtty.app import App, main
from hubtty.view.repository_list import RepositoryListView


def test_print_palette_includes_generated_styles(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['hubtty', '--print-palette'])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 0
    names = capsys.readouterr().out.splitlines()
    assert names == sorted(set(names))
    assert {'link', 'link-on-md-blockcode', 'focused-link-on-md-blockcode',
            'syn-keyword-on-md-blockcode', 'syn-keyword-on-added-line'} <= set(names)


@pytest.mark.parametrize(('suspend_key', 'undo_key', 'intercept'), [
    (b'\x1a', 'ctrl z', True),
    (b'\x1a', 'meta u', False),
    (b'\x19', 'ctrl z', False),
    (None, 'ctrl z', False),
])
def test_configure_terminal_ctrl_z(suspend_key, undo_key, intercept):
    app = App.__new__(App)
    app.config = SimpleNamespace(keymap=keymap.KeyMap({'undo': undo_key}))
    screen = Mock()
    screen.tty_signal_keys.return_value = (b'\x03', b'\x1c', b'\x11', b'\x13', suspend_key) if suspend_key else None
    app.loop = SimpleNamespace(screen=screen)
    app._configureTerminalKeys()
    screen.tty_signal_keys.assert_called_with(start='undefined', stop='undefined',
                                             susp='undefined' if intercept else None, keep=True)
    if intercept:
        app.unhandledInput('ctrl z')
        screen.request_suspend.assert_called_once_with()


def test_ctrl_r_redoes_only_while_a_text_field_has_focus(monkeypatch):
    app = Mock()
    app.input_buffer = []
    app.config.keymap = keymap.KeyMap({})
    monkeypatch.setattr(urwid.command_map, '_command', urwid.command_map._command.copy())
    app.config.keymap.updateCommandMap()

    field = mywid.MyEdit(edit_text='draft', undo_limit=100)
    view = RepositoryListView.__new__(RepositoryListView)
    view.app = app
    view.searchInit()
    view.refresh = Mock()
    rows = urwid.ListBox([field, urwid.Button('Repository')])
    urwid.WidgetWrap.__init__(view, rows)
    size = (40, 10)

    assert view.keypress(size, 'ctrl r') is None  # No redo yet; do not refresh.
    view.keypress(size, 'X')
    view.keypress(size, 'ctrl z')
    assert field.edit_text == 'draft'
    view.keypress(size, 'ctrl r')
    assert field.edit_text == 'draftX'
    app.sync.submitTask.assert_not_called()

    rows.focus_position = 1
    assert view.keypress(size, 'ctrl r') is None
    app.sync.submitTask.assert_called_once()
    view.refresh.assert_called_once_with()
    assert field.edit_text == 'draftX'
