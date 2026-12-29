# Copyright The Hubtty Authors.

from types import SimpleNamespace
from unittest.mock import Mock

import urwid

from hubtty import mywid
from hubtty.view.diff import DiffContextButton
from hubtty.view.pull_request import EditLabelsDialog, _SaveCancelPullRequestForm
from hubtty.view.repository_list import TopicSelectDialog


WIDE_LABEL = '保存 e\u0301'


def test_topic_picker_keeps_wide_labels_and_selection():
    dialog = TopicSelectDialog('Topic', [(1, 'First'), (2, WIDE_LABEL)])
    ok = Mock()
    urwid.connect_signal(dialog, 'ok', ok)
    size = (24, 10)
    assert dialog.getSelected() == 1
    dialog.keypress(size, 'down')
    canvas = dialog.render(size, focus=True)
    col, row = canvas.cursor
    assert '( ) ' + WIDE_LABEL in canvas.decoded_text[row]
    assert col < 5
    dialog.keypress(size, 'enter')
    assert dialog.getSelected() == 2
    dialog.keypress(size, 'down')
    dialog.keypress(size, 'enter')
    ok.assert_called_once_with(dialog)

    narrow = dialog.render((11, 10), focus=True)
    assert any('保存' in line for line in narrow.decoded_text)
    assert any('e\u0301' in line for line in narrow.decoded_text)


def test_label_picker_keeps_color_and_click_target(monkeypatch):
    monkeypatch.setenv('COLORTERM', 'truecolor')
    first = SimpleNamespace(id=1, name='First')
    second = SimpleNamespace(id=2, name=WIDE_LABEL)
    pr = SimpleNamespace(repository=SimpleNamespace(labels=[first, second]), labels=[first])
    dialog = EditLabelsDialog(None, pr)
    size = (24, 10)
    canvas = dialog.render(size, focus=True)
    row = next(i for i, line in enumerate(canvas.decoded_text) if WIDE_LABEL in line)
    assert ('label_2', None, WIDE_LABEL.encode()) in list(canvas.content())[row]
    assert [box.state for box in dialog.labels_checkboxes] == [True, False]

    assert dialog.mouse_event(size, 'mouse press', 1, 8, row, True)
    canvas = dialog.render(size, focus=True)
    assert canvas.cursor[1] == row
    assert '[X] ' + WIDE_LABEL in canvas.decoded_text[row]
    assert ('label_2', None, WIDE_LABEL.encode()) in list(canvas.content())[row]
    dialog.keypress(size, 'enter')
    assert [box.state for box in dialog.labels_checkboxes] == [True, False]


def test_text_edit_dialog_packs_wide_action_label():
    dialog = _SaveCancelPullRequestForm(None, 'Title', [mywid.MyEdit()], action=WIDE_LABEL)
    save = Mock()
    urwid.connect_signal(dialog, 'save', save)
    size = (24, 8)
    dialog.keypress(size, 'tab')
    canvas = dialog.render(size, focus=True)
    assert f'< {WIDE_LABEL} >' in canvas.decoded_text[canvas.cursor[1]]
    dialog.keypress(size, 'enter')
    save.assert_called_once_with(dialog)


def test_diff_context_action_keeps_focus_color_and_activation():
    view = Mock()
    diff = object()
    chunk = SimpleNamespace(lines=[None] * 20)
    widget = DiffContextButton(view, diff, chunk)
    size = (100,)
    canvas = widget.render(size, focus=True)
    (_, row) = canvas.cursor
    focus = urwid.LayeredAttr('focused-context-button', 'context-button')
    assert (focus, None, b'Expand previous 10') in list(canvas.content())[row]
    widget.keypress(size, 'enter')
    view.expandChunk.assert_called_once_with(diff, chunk, from_start=10)
