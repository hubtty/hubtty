# Copyright The Hubtty Authors.

from functools import partial
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
import urwid
from urwid.testing import ScriptedScreen

from hubtty import gitrepo, keymap, mywid
from hubtty.app import App
from hubtty.view.diff import BaseDiffCommentEdit, BaseDiffLine, BaseFileHeader, DiffContextButton
from hubtty.view.side_diff import SideDiffView
from hubtty.view.unified_diff import UnifiedDiffView
from tests.pr_widgets import mock_app


SIZE = (80, 13)


@pytest.fixture(params=[SideDiffView, UnifiedDiffView], ids=['side', 'unified'])
def diff_view(request, monkeypatch, tmp_path):
    app = mock_app()
    app.config.git_root = str(tmp_path)
    app.config.hide_generated_files = False
    app.config.generated_files = []
    app.config.keymap = keymap.KeyMap({})
    monkeypatch.setattr(urwid.command_map, '_command', urwid.command_map._command.copy())
    app.config.keymap.updateCommandMap()
    app.config.reviewkeys = {}
    app.header = urwid.Text('Diff')
    app.input_buffer = []
    app.suspend_fallback_key = None
    app.ring = mywid.KillRing()
    app.loop.screen = ScriptedScreen(size=SIZE)

    diffs, files = [], []
    for key, name in enumerate(('first.py', 'second.py'), 1):
        chunk = gitrepo.DiffChangedChunk()
        chunk.lines = [((n, '-', f'old {n}'), (n, '+', f'new {n}')) for n in range(1, 25)]
        diff = gitrepo.DiffFile()
        diff.oldname = diff.newname = name
        diff.chunks.append(chunk)
        diffs.append(diff)
        files.append(SimpleNamespace(key=key, path=name, old_path=None,
                                     draft_comments=[], current_comments=[]))

    repo = Mock()
    repo.diff.return_value = diffs
    monkeypatch.setattr(gitrepo, 'get_repo', lambda *_: repo)
    pr = SimpleNamespace(key=1, repository=SimpleNamespace(name='owner/repo'))
    commit = SimpleNamespace(key=1, sha='abcdef1', parent='abcdef0', message='Change',
                             pull_request=pr, files=files)
    pr.commits = [commit]
    app.db.getSession.return_value = MagicMock()
    app.db.getSession.return_value.__enter__.return_value.getCommit.return_value = commit
    return request.param(app, commit.key)


@pytest.fixture
def suspend_loop(diff_view, monkeypatch):
    app = diff_view.app
    app.suspend_fallback_key = 'ctrl z'
    screen = app.loop.screen
    monkeypatch.setattr(screen, 'request_suspend', Mock(), raising=False)
    app.frame = urwid.Frame(body=diff_view)
    app.loop = urwid.MainLoop(app.frame, screen=screen,
                              unhandled_input=partial(App.unhandledInput, app))
    return app.loop


def test_f3_review_binding_only_runs_without_a_query(diff_view):
    view = diff_view
    review = {'key': 'f3', 'approval': 'APPROVE'}
    view.app.config.reviewkeys = {'f3': review}
    view.reviewKey = Mock()

    assert view.keypress(SIZE, 'f3') is None
    view.reviewKey.assert_called_once_with(review)
    view.reviewKey.reset_mock()

    for key in ('ctrl s', *'new 2', 'f3'):
        assert view.keypress(SIZE, key) is None
    assert view.search_result_index is not None
    for key in (*'no-match', 'enter', 'f3'):
        assert view.keypress(SIZE, key) is None
    assert not view.results
    view.reviewKey.assert_not_called()

    assert view.keypress(SIZE, 'esc') is None
    assert view.keypress(SIZE, 'f3') is None
    view.reviewKey.assert_called_once_with(review)


def test_ctrl_z_suspends_without_ending_diff_search(diff_view, suspend_loop):
    view = diff_view
    suspend_loop.process_input(['ctrl s', *'new '])
    assert view.search == 'new '
    results = view.results.copy()
    assert results
    view.app.status.update.reset_mock()

    suspend_loop.process_input(['ctrl z'])
    suspend_loop.screen.request_suspend.assert_called_once_with()
    assert view.search == 'new '
    assert view.results == results
    view.app.status.update.assert_not_called()

    suspend_loop.process_input(['2'])
    assert view.search == 'new 2'
    assert 0 < len(view.results) < len(results)


@pytest.mark.parametrize('bindings,start,advance,back', [
    ({}, 'ctrl s', 'f3', 'shift f3'), (keymap.VI_KEYMAP, '/', 'n', 'N'),
])
def test_search_navigation_wraps_in_diffs(diff_view, bindings, start, advance, back):
    view = diff_view
    view.app.config.keymap = keymap.KeyMap(bindings)
    view.app.config.search_case = 'insensitive'
    for key in (start, *'NEW 2', 'enter'):
        assert view.keypress(SIZE, key) is None
    first, second, *_, penultimate, last = view.results
    for key, position in ((back, last), (back, penultimate), (advance, last),
                          (advance, first), (advance, second), (back, first)):
        assert view.keypress(SIZE, key) is None
        assert view.listbox.focus_position == position
        canvas = view.render(SIZE, focus=True)
        assert any('current-search-result' in (attr.layers if isinstance(attr, urwid.LayeredAttr) else (attr,))
                   for line in canvas.content() for attr, _, _ in line)


@pytest.mark.parametrize('key,which', [('f3', 1), ('shift f3', 0)])
def test_first_diff_match_starts_from_the_focused_row(diff_view, key, which):
    view = diff_view
    for keypress in ('ctrl s', *'new 24', 'enter'):
        view.keypress(SIZE, keypress)
    first, _ = view.results
    view.listbox.set_focus(first + 1)
    view.render(SIZE, focus=True)
    view.keypress(SIZE, key)
    assert view.listbox.focus_position == view.results[which]


def test_diff_search_reuses_index_until_query_changes(diff_view):
    view = diff_view
    for key in ('ctrl s', *'new 24'):
        view.keypress(SIZE, key)
    view.findSearchResults = Mock(wraps=view.findSearchResults)
    for key in ('f3', 'shift f3', 'enter', 'down', 'f3', 'f3'):
        view.keypress(SIZE, key)
    view.findSearchResults.assert_not_called()

    for key in ('ctrl s', *'new 1', 'enter'):
        view.keypress(SIZE, key)
    assert view.findSearchResults.called
    assert len(view.results) > 2


def test_diff_search_indexes_rows_after_expanding_context(diff_view):
    view = diff_view
    diff = view.file_diffs[gitrepo.NEW]['first.py']
    chunk = gitrepo.DiffContextChunk()
    chunk.lines = [((25, ' ', 'hidden context'), (25, ' ', 'hidden context'))]
    chunk.calcRange()
    chunk.button = DiffContextButton(view, diff, chunk)
    view.listbox.body.append(chunk.button)
    for key in ('ctrl s', *'hidden context', 'enter', 'f3'):
        view.keypress(SIZE, key)
    assert not view.results

    chunk.button.all(None)
    assert len(view.results) == 1
    view.keypress(SIZE, 'f3')
    assert any('hidden context' in line for line in view.render(SIZE, focus=True).decoded_text)


def test_next_match_uses_current_diff_rows_after_inserting_an_editor(diff_view):
    view = diff_view
    for key in ('ctrl s', *'new 24', 'enter', 'f3'):
        view.keypress(SIZE, key)
    first, second = [view.listbox.body[match] for match in view.results]
    focus_first_new_line(view)
    view.keypress(SIZE, 'enter')
    assert isinstance(view.listbox.focus, BaseDiffCommentEdit)
    view.keypress(SIZE, 'f3')
    assert view.listbox.focus is second
    assert not any(isinstance(row, BaseDiffCommentEdit) for row in view.listbox.body)
    view.keypress(SIZE, 'shift f3')
    assert view.listbox.focus is first
    view.keypress(SIZE, 'f3')
    assert view.listbox.focus is second


def focus_first_new_line(view):
    view.listbox.focus_position = next(
        i for i, widget in enumerate(view.listbox.body)
        if isinstance(widget, BaseDiffLine) and widget.context.new_ln == 1
        and getattr(widget, 'oldnew', gitrepo.NEW) == gitrepo.NEW
    )


def test_ctrl_z_undoes_in_a_focused_diff_editor_without_suspending(diff_view, suspend_loop):
    view = diff_view
    focus_first_new_line(view)
    suspend_loop.process_input(['enter', *'draft', 'ctrl s'])
    editor = view.listbox.focus
    assert isinstance(editor, BaseDiffCommentEdit)
    entry = editor.new if isinstance(view, SideDiffView) else editor.comment
    assert entry.edit_text == 'draft'
    assert view.search == ''

    suspend_loop.process_input(['ctrl z'])
    assert entry.edit_text == ''
    assert view.search == ''
    suspend_loop.screen.request_suspend.assert_not_called()


def wheel(view, button, row):
    return view.mouse_event(SIZE, 'mouse press', button, 20, row, True)


def test_diff_wheel_scrolls_from_body_and_header_and_updates_reminder(diff_view):
    view = diff_view
    view.keypress = Mock(side_effect=AssertionError('Wheel input must not dispatch key commands'))
    view.app.input_buffer = ['pending']
    view.render(SIZE, focus=True)
    assert not wheel(view, urwid.MouseButton.WHEEL_UP, 3)

    names = []
    for notch in range(len(view.listbox.body) + SIZE[1]):
        row = 3 if notch % 2 else 1  # Alternate between the diff and the sticky filename.
        if not wheel(view, urwid.MouseButton.WHEEL_DOWN, row):
            break
        canvas = view.render(SIZE, focus=True)
        names.append(canvas.decoded_text[1])
        if 'second.py' in canvas.decoded_text[2]:
            assert 'second.py' in names[-1]
    else:
        pytest.fail('Wheel never reached the end of the diff')

    assert any('first.py' in name for name in names)
    assert 'second.py' in names[-1]
    assert 'new 24' in canvas.decoded_text[-1]
    assert not wheel(view, urwid.MouseButton.WHEEL_DOWN, 1)
    for _ in range(len(view.listbox.body) + SIZE[1]):
        if not wheel(view, urwid.MouseButton.WHEEL_UP, 1):
            break
        view.render(SIZE, focus=True)
    else:
        pytest.fail('Wheel never returned to the top of the diff')
    assert 'second.py' not in view.render(SIZE, focus=True).decoded_text[1]
    assert view.app.input_buffer == ['pending']
    view.keypress.assert_not_called()


def test_diff_wheel_up_over_caret_pinned_draft_scrolls_diff(diff_view):
    view = diff_view
    view.saveComment = Mock(return_value=5)
    view.listbox.focus_position = next(
        i for i, widget in enumerate(view.listbox.body)
        if isinstance(widget, BaseDiffLine) and widget.context.new_ln == 6
        and getattr(widget, 'oldnew', gitrepo.NEW) == gitrepo.NEW
    )
    view.onSelect(None)
    editor = view.listbox.focus
    assert isinstance(editor, BaseDiffCommentEdit)
    entry = editor.new if isinstance(view, SideDiffView) else editor.comment
    entry.edit_text = '\n'.join(f'Draft line {n:02}' for n in range(1, 21))
    entry.edit_pos = len(entry.edit_text)
    view.listbox.set_focus_valign('middle')
    canvas = view.render(SIZE, focus=True)
    x, y = canvas.cursor
    if isinstance(view, SideDiffView):
        assert x >= SIZE[0] // 2
    assert 'Draft line 20' in canvas.decoded_text[y]
    assert not any('Draft line 01' in row for row in canvas.decoded_text)
    before = view.listbox.get_scrollpos(focus=True)
    assert before > 0

    assert view.mouse_event(SIZE, 'mouse press', urwid.MouseButton.WHEEL_UP, x, y, True)
    view.render(SIZE, focus=True)
    assert view.listbox.get_scrollpos(focus=True) == before - 1
    assert view.listbox.focus is editor
    assert entry.edit_pos == len(entry.edit_text)
    view.saveComment.assert_not_called()


@pytest.mark.parametrize('leave_with', ['wheel', 'click', 'esc', 'scrollbar'])
def test_diff_saves_inline_comment_once_when_leaving_editor(diff_view, leave_with):
    view = diff_view
    view.saveComment = Mock(return_value=5)
    position = next(i for i, widget in enumerate(view.listbox.body)
                    if isinstance(widget, BaseFileHeader) and
                    getattr(widget, 'oldnew', gitrepo.NEW) == gitrepo.NEW)
    view.listbox.focus_position = position
    view.onSelect(None)
    editor = view.listbox.focus
    assert isinstance(editor, BaseDiffCommentEdit)
    entry = editor.new if isinstance(view, SideDiffView) else editor.comment
    entry.edit_text = 'Draft text'
    entry.edit_pos = len(entry.edit_text)

    canvas = view.render(SIZE, focus=True)
    assert canvas.cursor is not None
    # A wheel notch over the editor scrolls the viewport without moving its cursor.
    assert view.mouse_event(SIZE, 'mouse press', urwid.MouseButton.WHEEL_DOWN, *canvas.cursor, True)
    view.render(SIZE, focus=True)
    assert view.listbox.focus is editor
    assert entry.edit_pos == len('Draft text')
    view.saveComment.assert_not_called()

    if leave_with == 'click':
        canvas = view.render(SIZE, focus=True)
        row = next(i for i, text in enumerate(canvas.decoded_text) if 'old 1' in text)
        view.mouse_event(SIZE, 'mouse press', 1, 20, row, True)
        view.mouse_event(SIZE, 'mouse release', 1, 20, row, True)
    elif leave_with == 'wheel':
        for _ in range(len(view.listbox.body)):
            if view.listbox.focus is not editor:
                break
            assert wheel(view, urwid.MouseButton.WHEEL_DOWN, 1)
            view.render(SIZE, focus=True)
    elif leave_with == 'scrollbar':
        col, row = SIZE[0] - 1, SIZE[1] - 1
        assert view.mouse_event(SIZE, 'mouse press', 1, col, row, True)
        assert view.mouse_event(SIZE, 'mouse release', 1, col, row, True)
        lines = view.render(SIZE, focus=True).decoded_text
        assert 'second.py' in lines[1] and 'new 24' in lines[-1]
    else:
        assert view.keypress(SIZE, 'esc') == 'esc'

    view.saveComment.assert_called_once_with(editor.context, 'Draft text', new=True)
    if leave_with != 'esc':
        assert view.listbox.focus is not editor
        wheel(view, urwid.MouseButton.WHEEL_DOWN, 1)
        view.saveComment.assert_called_once()


def test_diff_line_comment_selection_and_undo_save_the_current_text(diff_view):
    view = diff_view
    view.saveComment = Mock(return_value=5)
    focus_first_new_line(view)
    view.render(SIZE, focus=True)
    assert view.keypress(SIZE, 'enter') is None
    editor = view.listbox.focus
    assert isinstance(editor, BaseDiffCommentEdit)
    entry = editor.new if isinstance(view, SideDiffView) else editor.comment

    for key in [*'draft', 'shift left', 'shift left', 'X']:
        assert view.keypress(SIZE, key) is None
    assert entry.edit_text == 'draX'
    assert view.keypress(SIZE, 'ctrl z') is None
    assert entry.edit_text == 'draft'
    assert view.keypress(SIZE, 'ctrl r') is None
    assert entry.edit_text == 'draX'
    assert view.keypress(SIZE, 'ctrl r') is None  # Empty redo history stays in the editor.
    assert view.keypress(SIZE, 'ctrl z') is None
    assert view.listbox.focus is editor
    view.saveComment.assert_not_called()

    assert view.keypress(SIZE, 'esc') == 'esc'
    view.saveComment.assert_called_once_with(editor.context, 'draft', new=True)
