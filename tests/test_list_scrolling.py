# Copyright The Hubtty Authors.

from functools import partial
from unittest.mock import Mock

import pytest
import urwid
from urwid.testing import ScriptedScreen

from hubtty import keymap, mywid
from hubtty.app import App
from hubtty.view.pull_request import PullRequestView
from hubtty.view.pull_request_list import PullRequestListView
from hubtty.view.repository_list import RepositoryListView
from tests.pr_widgets import mock_app, pr_message


SIZE = (80, 10)


def wheel(widget, button, row, col=20):
    return widget.mouse_event(SIZE, 'mouse press', button, col, row, True)


@pytest.fixture(params=[RepositoryListView, PullRequestListView], ids=['repos', 'prs'])
def list_view(monkeypatch, request):
    view_class = request.param
    app = mock_app()
    app.header = urwid.Text('Header')
    app.input_buffer = []
    app.config.size_column = {'type': 'disabled'}
    app.config.pr_list_options = {'sort-by': 'number', 'reverse': False}
    monkeypatch.setattr(view_class, 'refresh', lambda self: None)
    return view_class(app, 'state:open') if view_class is PullRequestListView else view_class(app)


def test_list_wheel_scrolls_over_header_and_rows_without_keyboard_input(list_view):
    view = list_view
    app = view.app
    app.input_buffer = ['pending']
    activate = Mock()
    view.listbox.body.extend(urwid.Button(f'Row {i:02d}', on_press=activate) for i in range(25))
    view.listbox.focus_position = 3
    initial_focus = view.listbox.focus
    view.keypress = Mock(side_effect=AssertionError('Wheel input must not dispatch key commands'))

    assert 'Row 00' in view.render(SIZE, focus=True).decoded_text[3]
    assert not wheel(view, urwid.MouseButton.WHEEL_UP, 0)
    assert wheel(view, urwid.MouseButton.WHEEL_DOWN, 2)
    assert 'Row 01' in view.render(SIZE, focus=True).decoded_text[3]
    assert view.listbox.focus is initial_focus
    assert wheel(view, urwid.MouseButton.WHEEL_DOWN, 4)
    assert 'Row 02' in view.render(SIZE, focus=True).decoded_text[3]

    for _ in range(25):
        if not wheel(view, urwid.MouseButton.WHEEL_DOWN, 2):
            break
    else:
        pytest.fail('Wheel never reached the end of the list')
    assert 'Row 24' in view.render(SIZE, focus=True).decoded_text[-1]
    assert not wheel(view, urwid.MouseButton.WHEEL_DOWN, 4)
    view.keypress.assert_not_called()
    activate.assert_not_called()
    assert app.input_buffer == ['pending']


def test_ctrl_z_suspends_without_ending_list_search(list_view, monkeypatch):
    view = list_view
    app = view.app
    app.config.keymap = keymap.KeyMap({})
    view.title = 'Results'
    view.listbox.body.extend(mywid.SearchableText(text) for text in ('match one', 'match two'))
    screen = ScriptedScreen(size=SIZE)
    monkeypatch.setattr(screen, 'tty_signal_keys',
                        Mock(return_value=(b'\x03', b'\x1c', b'\x11', b'\x13', b'\x1a')), raising=False)
    monkeypatch.setattr(screen, 'request_suspend', Mock(), raising=False)
    app.loop = urwid.MainLoop(view, screen=screen, unhandled_input=partial(App.unhandledInput, app))
    App._configureTerminalKeys(app)

    app.loop.process_input(['ctrl s', *'match '])
    assert view.search == 'match '
    assert view.results == [0, 1]
    app.status.update.reset_mock()

    app.loop.process_input(['ctrl z'])
    screen.request_suspend.assert_called_once_with()
    assert view.search == 'match '
    assert view.results == [0, 1]
    app.status.update.assert_not_called()

    app.loop.process_input(['t'])
    assert view.search == 'match t'
    assert view.results == [1]


def test_pr_detail_wheel_reveals_markdown_without_activating_it(monkeypatch):
    app = mock_app()
    app.header = urwid.Text('Header')
    monkeypatch.setattr(PullRequestView, 'checkGitRepo', lambda self: None)
    monkeypatch.setattr(PullRequestView, 'refresh', lambda self: None)
    view = PullRequestView(app, 1)
    view.pr_description.set_description('Title', '[Top](https://example.invalid/top)')
    body = '\n\n'.join([
        '<details>\n<summary>More</summary>\n\nHidden text\n\n</details>',
        *(f'Paragraph {i}' for i in range(15)),
        '[Bottom](https://example.invalid/bottom)',
    ])
    view.listbox.body.append(pr_message(app, body, draft=False))
    view.grid.focus_position = 1
    view.keypress = Mock(side_effect=AssertionError('Wheel input must not dispatch key commands'))

    canvas = view.render(SIZE, focus=True)
    assert not any('Bottom' in line for line in canvas.decoded_text)
    for notch in range(80):
        assert wheel(view, urwid.MouseButton.WHEEL_DOWN, 0 if notch % 2 else 2)
        canvas = view.render(SIZE, focus=True)
        assert not any('Hidden text' in line for line in canvas.decoded_text)
        link = next(((line.index('Bottom'), i) for i, line in enumerate(canvas.decoded_text)
                     if 'Bottom' in line), None)
        if link:
            break
    else:
        pytest.fail('Wheel never reached the bottom link')
    app.openURL.assert_not_called()
    view.keypress.assert_not_called()
    col, row = link
    view.mouse_event(SIZE, 'mouse press', 1, col, row, True)
    view.mouse_event(SIZE, 'mouse release', 1, col, row, True)
    app.openURL.assert_called_once_with('https://example.invalid/bottom')


def test_button_dialog_wheel_reveals_actions_without_keypress():
    activate = Mock()
    dialog = mywid.ButtonDialog('Title', '\n'.join(f'Line {i:02d}' for i in range(20)),
                                buttons=[urwid.Button('Close', on_press=activate)])
    dialog.keypress = Mock(side_effect=AssertionError('Wheel input must not dispatch key commands'))

    assert 'Line 00' in dialog.render(SIZE, focus=True).decoded_text[1]
    assert not wheel(dialog, urwid.MouseButton.WHEEL_UP, 1)
    assert wheel(dialog, urwid.MouseButton.WHEEL_DOWN, 0)  # Title border.
    assert 'Line 01' in dialog.render(SIZE, focus=True).decoded_text[1]
    for _ in range(25):
        if not wheel(dialog, urwid.MouseButton.WHEEL_DOWN, 3):
            break
    else:
        pytest.fail('Wheel never reached the bottom of the dialog')
    row = next(i for i, line in enumerate(dialog.render(SIZE, focus=True).decoded_text) if '< Close >' in line)
    dialog.keypress.assert_not_called()
    activate.assert_not_called()
    dialog.mouse_event(SIZE, 'mouse press', 1, 4, row, True)
    dialog.mouse_event(SIZE, 'mouse release', 1, 4, row, True)
    activate.assert_called_once()
