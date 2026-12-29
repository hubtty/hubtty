# Copyright The Hubtty Authors.

from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
import urwid
from urwid.testing import ScriptedScreen

from hubtty import keymap, mywid
from hubtty.app import App, BreadCrumbBar
from hubtty.view.pull_request import (
    CloseReopenDialog, EditPullRequestDialog, MergeDialog, PullRequestView, ReviewButton, ReviewDialog,
)
from hubtty.view.pull_request_list import PullRequestListView
from tests.pr_widgets import mock_app


@pytest.fixture
def dialog_app(monkeypatch):
    app = mock_app()
    app.config.keymap = keymap.KeyMap({})
    monkeypatch.setattr(urwid.command_map, '_command', urwid.command_map._command.copy())
    app.config.keymap.updateCommandMap()
    body = urwid.ListBox([urwid.Button('First'), urwid.Button('Selected')])
    app.frame = urwid.Frame(body, footer=urwid.AttrMap(BreadCrumbBar(), 'footer'))
    app.frame.body.focus_position = 1
    app.screens = []
    app.input_buffer = []
    app.ring = mywid.KillRing()
    app.popup = App.popup.__get__(app)
    app.backScreen = Mock(wraps=App.backScreen.__get__(app))
    app.loop = urwid.MainLoop(app.frame, screen=ScriptedScreen(size=(100, 30)))
    session = MagicMock()
    app.db.getSession.return_value = MagicMock()
    app.db.getSession.return_value.__enter__.return_value = session
    return app, session


def mergeable_pr(*, queue=False, allowed=True):
    methods = [('merge', 'Create a merge commit'), ('squash', 'Squash and merge'),
               ('rebase', 'Rebase and merge')]
    return SimpleNamespace(
        canMerge=lambda: allowed and not queue, canEnqueue=lambda: queue,
        availableMergeMethods=lambda: methods[:1] if queue else methods,
    )


def review_commit(session, *, allowed=True, latest=True, draft=None):
    pr = mergeable_pr(allowed=allowed)
    pr.approvals = []
    commit = SimpleNamespace(key=1, sha='abcdef0', pull_request=pr,
                             getDraftMessage=lambda: SimpleNamespace(message=draft) if draft else None)
    pr.commits = [commit] if latest else [commit, object()]
    session.getCommit.return_value = commit
    return commit


def draw(app):
    app.loop.draw_screen()
    return '\n'.join(app.loop.screen.last_text)


def press(app, *keys):
    app.loop.process_input(list(keys))
    return draw(app)


def resize(app, size):
    app.loop.screen.size = size
    return press(app, 'window resize')


@pytest.mark.parametrize('size', [(80, 10), (40, 10)])
@pytest.mark.parametrize(('action', 'tabs', 'upload', 'merge'), [
    ('Save', 1, True, False), ('Save and Merge', 2, True, True),
    ('Cancel', 3, False, False),
])
def test_review_actions_after_paste_and_resize(dialog_app, size, action, tabs, upload, merge):
    app, session = dialog_app
    commit = review_commit(session)
    pr_view = Mock(app=app)
    button = ReviewButton(SimpleNamespace(pr_view=pr_view, commit_key=commit.key))
    button.openReview()
    assert isinstance(button.dialog, ReviewDialog)
    body = '\n'.join(f'Line {num:02d}' for num in range(50)) + '\n\n**End of draft**'
    keys = ['enter' if char == '\n' else char for char in body]

    with app.loop.screen.start():
        draw(app)
        _, _, top, bottom = app.frame.body.calculate_padding_filler((100, 30), True)
        assert top > 0 and bottom > 0  # The empty dialog still packs to its content.
        press(app, 'down', 'down', 'down')  # From Request Changes to the editor.
        press(app, *keys)
        assert button.dialog.message.edit_text == body
        text = resize(app, size)
        assert '**End of draft**' in text
        assert app.loop.screen.canvases[-1].cursor is not None
        for label in ('< Save >', '< Save and Merge >', '< Cancel >'):
            assert label in text

        text = press(app, 'tab')
        assert 'End of draft' in text and '**End of draft**' not in text
        assert '**End of draft**' in press(app, 'shift tab')
        assert button.dialog.message.edit_pos == len(body)
        press(app, '!')
        resize(app, (100, 30))
        resize(app, size)
        press(app, *(['tab'] * tabs))
        canvas = app.loop.screen.canvases[-1]
        _, row = canvas.cursor
        assert f'< {action} >' in canvas.decoded_text[row]
        press(app, 'enter')

    pr_view.saveReview.assert_called_once_with(commit.key, 'COMMENT', body + '!', upload, False)
    assert pr_view.mergePullRequest.called == merge
    app.backScreen.assert_called_once_with()


@pytest.mark.parametrize('selection', ['keyboard', 'drag', 'double click'])
def test_review_undo_redo_selection_across_preview_and_resize(dialog_app, selection, monkeypatch):
    app, session = dialog_app
    commit = review_commit(session, draft='**Draft** tail')
    pr_view = Mock(app=app)
    button = ReviewButton(SimpleNamespace(pr_view=pr_view, commit_key=commit.key))
    button.openReview()
    editor = button.dialog.message

    with app.loop.screen.start():
        press(app, 'down', 'down', 'down', 'end')
        if selection == 'keyboard':
            press(app, *(['shift left'] * 4))
        else:
            col, row = app.loop.screen.canvases[-1].cursor
            if selection == 'drag':
                press(app, ('mouse press', 1, col, row), ('mouse drag', 1, col - 4, row),
                      ('mouse release', 1, col - 4, row))
            else:
                monkeypatch.setattr(mywid, 'monotonic', lambda: 0)
                click = (('mouse press', 1, col - 2, row), ('mouse release', 1, col - 2, row))
                press(app, *click, *click)
        assert editor.highlight == (10, 14)
        canvas = app.loop.screen.canvases[-1]
        _, row = canvas.cursor
        assert any(isinstance(attr, urwid.LayeredAttr) and attr.layers[0] == 'edit-selection'
                   for attr, _, _ in list(canvas.content())[row])

        press(app, 'X')
        assert editor.edit_text == '**Draft** X'
        text = resize(app, (40, 10))
        assert '**Draft** X' in text
        text = press(app, 'tab')
        assert 'Draft X' in text and '**Draft**' not in text
        press(app, 'shift tab', 'ctrl z')
        assert editor.edit_text == '**Draft** tail'
        assert '**Draft** tail' in press(app, 'ctrl z')  # The prefilled draft is not an edit.
        assert '**Draft** X' in press(app, 'ctrl r')
        assert 'Draft X' in press(app, 'tab')
        press(app, 'enter')

    pr_view.saveReview.assert_called_once_with(commit.key, 'COMMENT', '**Draft** X', True, False)


def test_review_kill_yank_and_repeated_yank_pop_are_individual_edits(dialog_app):
    app, session = dialog_app
    app.config.keymap = keymap.KeyMap({'undo': 'meta u', 'redo': 'meta U'})
    app.config.keymap.updateCommandMap()
    assert app.config.keymap.getCommands(['ctrl r']) == [keymap.REFRESH]
    assert not app.config.keymap.getCommands(['ctrl z'])
    commit = review_commit(session, draft='abc tail!')
    dialog = ReviewDialog(app, commit.key)
    dialog.open()
    editor = dialog.message
    other_editor = mywid.MyEdit(edit_text='elsewhere', edit_pos=0, ring=app.ring)
    other_editor.keypress((40,), 'ctrl k')
    assert other_editor.edit_text == ''

    with app.loop.screen.start():
        press(app, 'down', 'down', 'down', 'end', 'left', 'ctrl k')
        assert editor.edit_text == 'abc tail'
        press(app, 'meta u')
        assert editor.edit_text == 'abc tail!'
        press(app, 'meta U')
        assert editor.edit_text == 'abc tail'
        press(app, *(['shift left'] * 4), 'ctrl y')
        assert editor.edit_text == 'abc !'
        press(app, 'meta y')
        assert editor.edit_text == 'abc elsewhere'
        press(app, 'meta y')
        assert editor.edit_text == 'abc !'
        press(app, 'meta u', 'meta u', 'meta u')
        assert editor.edit_text == 'abc tail'
        press(app, 'meta U', 'meta U', 'meta U')
        assert editor.edit_text == 'abc !'

    assert other_editor.edit_text == ''
    assert other_editor.keypress((40,), 'meta u') is None
    assert other_editor.edit_text == 'elsewhere'
    assert editor.edit_text == 'abc !'


def test_pr_form_scrollbar_hides_after_idle_and_supports_mouse(dialog_app):
    app, _ = dialog_app
    alarms = [object() for _ in range(10)]
    app.loop.set_alarm_in = Mock(side_effect=alarms)
    app.loop.remove_alarm = Mock()
    message = '\n'.join(f'Line {i:02d}' for i in range(20))
    dialog = CloseReopenDialog(app, 'closed', message)
    dialog.entry.set_edit_pos(0)
    cancel = Mock()
    urwid.connect_signal(dialog, 'cancel', cancel)
    dialog.open()
    thumb = urwid.ScrollBar.Symbols.FULL_BLOCK

    with app.loop.screen.start():
        text = draw(app)
        assert 'Line 00' in text and 'Line 19' in text
        assert thumb not in text

        text = resize(app, (40, 10))
        assert 'Line 00' in text and 'Line 19' not in text
        assert thumb not in text
        app.loop.set_alarm_in.assert_not_called()
        lines = app.loop.screen.last_text
        top = 1
        col = lines[top].rindex('│') - 1
        footer = next(row for row, line in enumerate(lines) if '< Close pull request >' in line)
        bottom = footer - 1

        text = press(app, ('mouse press', 5, col, top))
        assert thumb in text and all(thumb not in line for line in app.loop.screen.last_text[footer:])
        text = press(app, ('mouse press', 1, col, bottom), ('mouse release', 1, col, bottom))
        app.loop.remove_alarm.assert_called_with(alarms[0])
        assert 'Line 19' in text and 'Line 00' not in text
        assert '< Close pull request >' in text and '< Cancel >' in text
        assert app.loop.screen.last_text[bottom][col] == thumb
        text = press(app, ('mouse press', 1, col, bottom), ('mouse drag', 1, col, top),
                     ('mouse release', 1, col, top))
        assert 'Line 00' in text and 'Line 19' not in text
        assert dialog.entry.edit_text == message and dialog.entry.edit_pos == 0
        delay, hide_thumb = app.loop.set_alarm_in.call_args.args
        assert delay == 1
        hide_thumb(app.loop, None)
        assert draw(app) == text.replace(thumb, ' ')
        assert thumb not in press(app, ('mouse press', 4, col, top))  # Already at the top.
        text = press(app, ('mouse press', 1, col, bottom), ('mouse release', 1, col, bottom))
        assert 'Line 19' in text and thumb in text

        text = resize(app, (100, 30))
        assert 'Line 00' in text and 'Line 19' in text
        assert thumb not in text
        press(app, 'tab', 'tab', 'enter')

    cancel.assert_called_once_with(dialog)


@pytest.mark.parametrize('hover', ['editor', 'track', 'footer', 'border'])
def test_pr_form_wheel_scrolls_editor_without_moving_cursor(dialog_app, hover):
    app, _ = dialog_app
    message = '\n'.join(f'Line {i:02d}' for i in range(18))
    dialog = CloseReopenDialog(app, 'closed', message)
    dialog.entry.set_edit_pos(0)
    dialog.open()

    with app.loop.screen.start():
        text = resize(app, (40, 10))
        assert 'Line 00' in text and 'Line 08' not in text
        lines = app.loop.screen.last_text
        top = 1
        track_col = lines[top].rindex('│') - 1
        footer = next(row for row, line in enumerate(lines) if '< Close pull request >' in line)
        col, row = {
            'editor': (track_col - 5, top + 1),
            'track': (track_col, top + 1),
            'footer': (track_col - 5, footer),
            'border': (track_col + 1, top + 1),
        }[hover]

        text = press(app, *[('mouse press', 5, col, row)] * 5)
        assert 'Line 08' in text and 'Line 00' not in text
        assert '< Close pull request >' in text and '< Cancel >' in text
        text = press(app, *[('mouse press', 5, col, row)] * 30)
        assert 'Line 17' in text
        text = press(app, *[('mouse press', 4, col, row)] * 30)
        assert 'Line 00' in text and 'Line 08' not in text
        assert dialog.entry.edit_text == message and dialog.entry.edit_pos == 0


def test_pr_form_wheel_scrolls_preview_without_taking_focus_from_footer(dialog_app):
    app, _ = dialog_app
    message = '\n\n'.join(f'**Line {i:02d}**' for i in range(20))
    dialog = CloseReopenDialog(app, 'closed', message)
    dialog.entry.set_edit_pos(0)
    cancel = Mock()
    urwid.connect_signal(dialog, 'cancel', cancel)
    dialog.open()

    with app.loop.screen.start():
        resize(app, (40, 10))
        text = press(app, 'tab', 'tab')
        assert 'Line 00' in text and '**Line 00**' not in text
        col, row = app.loop.screen.canvases[-1].cursor
        assert '< Cancel >' in app.loop.screen.last_text[row]

        text = press(app, *[('mouse press', 5, col, row)] * 50)
        assert 'Line 19' in text and '**Line 19**' not in text
        assert app.loop.screen.canvases[-1].cursor == (col, row)
        press(app, 'enter')

    cancel.assert_called_once_with(dialog)


@pytest.mark.parametrize('overflow', [False, True], ids=['blank-gutter', 'scrolling-preview'])
def test_pr_form_track_keeps_cancel_focused(dialog_app, overflow):
    app, _ = dialog_app
    last_line = 19 if overflow else 0
    message = '\n\n'.join(f'**Line {i:02d}**' for i in range(last_line + 1))
    dialog = CloseReopenDialog(app, 'closed', message)
    dialog.entry.set_edit_pos(0)
    cancel = Mock()
    urwid.connect_signal(dialog, 'cancel', cancel)
    dialog.open()

    with app.loop.screen.start():
        resize(app, (40, 10))
        text = press(app, 'tab', 'tab')
        assert 'Line 00' in text and '**Line 00**' not in text
        cursor = app.loop.screen.canvases[-1].cursor
        lines = app.loop.screen.last_text
        assert '< Cancel >' in lines[cursor[1]]
        top = next(i for i, line in enumerate(lines) if 'Message:' in line)
        col = lines[top].rindex('│') - 1
        bottom = next(i for i, line in enumerate(lines) if '< Close pull request >' in line) - 1

        text = press(app, ('mouse press', 1, col, bottom), ('mouse release', 1, col, bottom))
        assert f'Line {last_line:02d}' in text and '**' not in text
        assert app.loop.screen.canvases[-1].cursor == cursor
        if overflow:
            assert 'Line 00' not in text
            text = press(app, ('mouse press', 1, col, bottom), ('mouse drag', 1, col - 1, top),
                         ('mouse release', 1, col - 1, top))
            assert 'Line 00' in text and '**' not in text
            assert app.loop.screen.canvases[-1].cursor == cursor
        press(app, 'enter')

    cancel.assert_called_once_with(dialog)
    assert dialog.entry.edit_text == message


def test_line_edit_dialog_undo_redo_and_submit(dialog_app):
    app, _ = dialog_app
    dialog = mywid.LineEditDialog(app, 'Edit', 'Update the value', 'Value: ',
                                  entry_text='before', ring=app.ring)
    save = Mock()
    urwid.connect_signal(dialog, 'save', save)
    app.popup(dialog)

    with app.loop.screen.start():
        press(app, 'end', 'shift home', *'after')
        assert dialog.entry.edit_text == 'after'
        press(app, 'ctrl z')
        assert dialog.entry.edit_text == 'before'
        press(app, 'ctrl r')
        assert dialog.entry.edit_text == 'after'
        save.assert_not_called()
        press(app, 'enter')

    save.assert_called_once()


def paste(app, text):
    return press(app, *('enter' if char == '\n' else char for char in text))


@pytest.mark.parametrize(('size', 'action'), [((80, 10), 'Save'), ((40, 10), 'Cancel'), ((40, 10), 'esc')])
def test_edit_pull_request_actions_after_resize(dialog_app, size, action):
    app, session = dialog_app
    app.loop.unhandled_input = App.unhandledInput.__get__(app)
    pr = SimpleNamespace(key=1, title='Title', body='Original', pending_edit=False)
    session.getPullRequest.return_value = pr
    view = Mock(app=app, pr_key=pr.key)
    view.doEditPullRequest = PullRequestView.doEditPullRequest.__get__(view)
    screen = app.frame.body
    PullRequestView.editPullRequest(view)
    dialog = app.frame.body.top_w
    assert isinstance(dialog, EditPullRequestDialog)
    suffix = '\n' + '\n'.join(f'Line {i:02d}' for i in range(20)) + '\n\n**End of description**'

    with app.loop.screen.start():
        press(app, 'end', '!', 'tab', 'end')
        paste(app, suffix)
        text = resize(app, size)
        assert '**End of description**' in text
        assert '< Save >' in text and '< Cancel >' in text
        assert app.loop.screen.canvases[-1].cursor is not None
        text = press(app, 'tab')
        assert 'End of description' in text and '**End of description**' not in text
        if action == 'esc':
            press(app, 'esc')
        else:
            if action == 'Cancel':
                press(app, 'tab')
            press(app, 'enter')

    if action == 'Save':
        assert (pr.title, pr.body, pr.pending_edit) == ('Title!', 'Original' + suffix, True)
        app.sync.submitTask.assert_called_once()
        view.refresh.assert_called_once_with()
    else:
        assert (pr.title, pr.body, pr.pending_edit) == ('Title', 'Original', False)
        app.sync.submitTask.assert_not_called()
        view.refresh.assert_not_called()
    assert app.frame.body is screen and screen.focus_position == 1
    app.backScreen.assert_called_once_with()


@pytest.mark.parametrize('entry', ['detail', 'list'])
@pytest.mark.parametrize('state', ['closed', 'open'])
@pytest.mark.parametrize('cancel', [False, True], ids=['save', 'cancel'])
def test_close_reopen_pull_request_actions_after_resize(dialog_app, entry, state, cancel):
    app, session = dialog_app
    original_state = 'open' if state == 'closed' else 'closed'
    pending = 'Prefilled message' if entry == 'detail' else ''
    pr = SimpleNamespace(key=1, state=original_state, pending_edit=False, pending_edit_message=pending)
    session.getPullRequest.return_value = pr
    view_class = PullRequestView if entry == 'detail' else PullRequestListView
    view = Mock(app=app, pr_key=pr.key, pending_edit_message=pending)
    view._closeReopenPullRequest = view_class._closeReopenPullRequest.__get__(view)
    view.doCloseReopenPullRequest = view_class.doCloseReopenPullRequest.__get__(view)
    view.pr_rows = {pr.key: SimpleNamespace(mark=True, pr_key=pr.key)}
    screen = app.frame.body
    if state == 'closed':
        view_class.closePullRequest(view)
        action = 'Close pull request'
    else:
        view_class.reopenPullRequest(view)
        action = 'Reopen pull request'
    dialog = app.frame.body.top_w
    assert isinstance(dialog, CloseReopenDialog)
    assert dialog.entry.edit_text == pending
    suffix = '\n' + '\n'.join(f'Line {i:02d}' for i in range(20)) + '\n\n**End of draft**'

    with app.loop.screen.start():
        press(app, 'end')
        paste(app, suffix)
        text = resize(app, (26, 8))
        assert '**End of draft**' in text
        assert f'< {action} >' in text and '< Cancel >' in text
        assert app.loop.screen.canvases[-1].cursor is not None
        text = press(app, 'tab')
        assert 'End of draft' in text and '**End of draft**' not in text
        if cancel:
            press(app, 'tab')
        press(app, 'enter')

    if cancel:
        assert (pr.state, pr.pending_edit_message, pr.pending_edit) == (original_state, pending, False)
        app.sync.submitTask.assert_not_called()
        view.refresh.assert_not_called()
    else:
        assert (pr.state, pr.pending_edit_message, pr.pending_edit) == (state, pending + suffix, True)
        app.sync.submitTask.assert_called_once()
        view.refresh.assert_called_once_with()
    assert app.frame.body is screen and screen.focus_position == 1
    app.backScreen.assert_called_once_with()


def test_review_draft_and_escape_on_older_commit(dialog_app):
    app, session = dialog_app
    commit = review_commit(session, allowed=False, latest=False, draft='Previous draft')
    pr_view = Mock(app=app)
    button = ReviewButton(SimpleNamespace(pr_view=pr_view, commit_key=commit.key))
    button.openReview('New text')

    with app.loop.screen.start():
        text = draw(app)
        assert 'Request Changes' not in text and 'Save and Merge' not in text
        assert 'Previous draft' in text
        press(app, 'esc')

    pr_view.saveReview.assert_called_once_with(commit.key, '', 'New text\nPrevious draft', False, False)
    app.backScreen.assert_called_once_with()


@pytest.mark.parametrize('editor_focused', [False, True])
def test_review_cancel_binding_takes_precedence_over_focus_navigation(dialog_app, editor_focused):
    app, session = dialog_app
    app.config.keymap.update({'previous-screen': 'ctrl n'})
    assert urwid.command_map['ctrl n'] == keymap.NEXT_SELECTABLE
    commit = review_commit(session, draft='Previous draft')
    pr_view = Mock(app=app)
    button = ReviewButton(SimpleNamespace(pr_view=pr_view, commit_key=commit.key))
    button.openReview()

    with app.loop.screen.start():
        draw(app)
        if editor_focused:
            press(app, 'down', 'down', 'down')
        press(app, 'ctrl n')

    pr_view.saveReview.assert_called_once_with(commit.key, 'COMMENT', 'Previous draft', False, False)
    app.backScreen.assert_called_once_with()


@pytest.mark.parametrize(('size', 'action'), [((40, 5), 'merge'), ((40, 4), 'click cancel'), ((40, 3), 'esc')])
def test_review_prioritizes_footer_in_short_overlay(dialog_app, size, action):
    app, session = dialog_app
    commit = review_commit(session, draft='Previous draft')
    pr_view = Mock(app=app)
    button = ReviewButton(SimpleNamespace(pr_view=pr_view, commit_key=commit.key))
    if action == 'esc':
        app.loop.screen.size = size
    button.openReview()

    with app.loop.screen.start():
        text = draw(app) if action == 'esc' else resize(app, size)
        for label in ('< Save >', '< Save and Merge >', '< Cancel >'):
            assert label in text
        if action == 'esc':
            press(app, 'esc')
        elif action == 'click cancel':
            row, line = next((i, line) for i, line in enumerate(text.splitlines()) if '< Cancel >' in line)
            col = line.index('Cancel')
            press(app, ('mouse press', 1, col, row), ('mouse release', 1, col, row))
        else:
            # Growing restores the body, and shrinking again leaves the actions reachable.
            assert 'Previous draft' in resize(app, (80, 12))
            resize(app, size)
            press(app, 'tab', 'tab', 'enter')

    merge = action == 'merge'
    pr_view.saveReview.assert_called_once_with(commit.key, 'COMMENT', 'Previous draft', merge, False)
    assert pr_view.mergePullRequest.called == merge
    app.backScreen.assert_called_once_with()


@pytest.mark.parametrize('focus_move', ['tab', 'shift tab', 'click'])
def test_compact_review_keeps_editing_until_footer_is_chosen(dialog_app, focus_move):
    app, session = dialog_app
    commit = review_commit(session, draft='FirstSecond')
    pr_view = Mock(app=app)
    button = ReviewButton(SimpleNamespace(pr_view=pr_view, commit_key=commit.key))
    button.openReview()
    overlay = app.frame.body
    editor = button.dialog.message

    with app.loop.screen.start():
        draw(app)
        press(app, 'down', 'down', 'down', 'home', *(['right'] * 5))
        assert editor.edit_pos == 5
        text = resize(app, (40, 5))  # Four overlay rows above the breadcrumb footer.
        assert '< Save >' in text and '< Save and Merge >' in text and '< Cancel >' in text
        assert 'FirstSecond' not in text
        assert app.loop.screen.canvases[-1].cursor is None
        press(app, 'enter')
        assert editor.edit_text == 'First\nSecond'
        assert editor.edit_pos == 6
        assert app.frame.body is overlay
        pr_view.saveReview.assert_not_called()
        pr_view.mergePullRequest.assert_not_called()

        resize(app, (80, 10))
        canvas = app.loop.screen.canvases[-1]
        col, row = canvas.cursor
        assert canvas.decoded_text[row][col:].startswith('Second')
        text = resize(app, (40, 5))
        if focus_move == 'click':
            row, line = next((i, line) for i, line in enumerate(text.splitlines())
                             if '< Save >' in line)
            press(app, ('mouse press', 1, line.index('Save'), row))
        else:
            press(app, focus_move, 'enter')

    pr_view.saveReview.assert_called_once_with(commit.key, 'COMMENT', 'First\nSecond',
                                               focus_move != 'shift tab', False)
    pr_view.mergePullRequest.assert_not_called()


@pytest.mark.parametrize('compact', [False, True])
@pytest.mark.parametrize(('key', 'edited'), [('m', 'FirstmSecond'), ('ctrl k', 'First')])
def test_review_editor_has_precedence_over_merge_shortcut(dialog_app, compact, key, edited):
    app, session = dialog_app
    app.config.keymap.update({'merge-pull-request': key})
    commit = review_commit(session, draft='FirstSecond')
    pr_view = Mock(app=app)
    button = ReviewButton(SimpleNamespace(pr_view=pr_view, commit_key=commit.key))
    button.openReview()
    overlay = app.frame.body

    with app.loop.screen.start():
        draw(app)
        press(app, 'down', 'down', 'down', 'home', *(['right'] * 5))
        if compact:
            resize(app, (40, 5))
            assert app.loop.screen.canvases[-1].cursor is None
        press(app, key)
        assert button.dialog.message.edit_text == edited
        assert app.frame.body is overlay
        pr_view.saveReview.assert_not_called()
        pr_view.mergePullRequest.assert_not_called()
        press(app, 'tab', key)

    pr_view.saveReview.assert_called_once_with(commit.key, 'COMMENT', edited, True, False)
    pr_view.mergePullRequest.assert_called_once_with()


@pytest.mark.parametrize('compact', [False, True])
@pytest.mark.parametrize(('key', 'tail', 'row_delta'), [('home', 'Second', 0), ('down', 'X', 1)])
def test_review_cursor_shortcuts_use_wrapped_editor_width(dialog_app, compact, key, tail, row_delta):
    app, session = dialog_app
    # At 40 columns, the borders and gutter leave 37 columns for the draft.
    draft = 'a' * 37 + tail
    commit = review_commit(session, draft=draft)
    pr_view = Mock(app=app)
    button = ReviewButton(SimpleNamespace(pr_view=pr_view, commit_key=commit.key))
    button.openReview()
    overlay = app.frame.body
    editor = button.dialog.message

    with app.loop.screen.start():
        resize(app, (40, 20))
        press(app, 'down', 'down', 'down')
        editor.set_edit_pos(len(draft) if key == 'home' else 0)
        draw(app)
        _, row = app.loop.screen.canvases[-1].cursor
        assert tail in app.loop.screen.canvases[-1].decoded_text[row + row_delta]
        app.config.keymap.update({'merge-pull-request': key})
        if compact:
            resize(app, (40, 5))
            assert app.loop.screen.canvases[-1].cursor is None
        press(app, key)
        pr_view.saveReview.assert_not_called()
        pr_view.mergePullRequest.assert_not_called()
        assert app.frame.body is overlay
        assert editor.edit_pos == 37
        if compact:
            resize(app, (40, 20))
        col, row = app.loop.screen.canvases[-1].cursor
        assert app.loop.screen.canvases[-1].decoded_text[row][col:].startswith(tail)


@pytest.mark.parametrize(('queue', 'allowed', 'action'), [
    (False, True, '< Merge >'), (True, True, '< Add to merge queue >'),
    (False, False, None),
])
def test_merge_action_availability(dialog_app, queue, allowed, action):
    app, _ = dialog_app
    dialog = MergeDialog(app, mergeable_pr(queue=queue, allowed=allowed))
    dialog.open()

    with app.loop.screen.start():
        text = draw(app)
        assert '< Cancel >' in text
        assert ('< Merge >' in text) == (action == '< Merge >')
        assert ('< Add to merge queue >' in text) == (action == '< Add to merge queue >')
        assert ('Customize commit title/message' in text) == (not queue and allowed)
    if queue:
        assert dialog.getValues() == ('queue', None, None)


@pytest.mark.parametrize('entry', ['detail', 'list'])
def test_merge_fields_and_action_after_resize(dialog_app, entry):
    app, session = dialog_app
    pr = mergeable_pr()
    pr.commits = [SimpleNamespace(sha='abcdef0')]
    pr.createPendingMerge = Mock(return_value=None)
    session.getPullRequest.return_value = pr
    screen = app.frame.body
    view = Mock(app=app, pr_key=1)
    if entry == 'detail':
        view.doMergePullRequest = PullRequestView.doMergePullRequest.__get__(view)
        PullRequestView.mergePullRequest(view)
    else:
        view.doMergePullRequest = PullRequestListView.doMergePullRequest.__get__(view)
        PullRequestListView.openMergeDialog(view, 1)
    dialog = app.frame.body.top_w
    body = '\n'.join(f'Line {num:02d}' for num in range(30)) + '\n\n**Message end**'

    with app.loop.screen.start():
        draw(app)
        press(app, 'tab', 'tab', 'tab', 'enter')  # Expand custom fields.
        assert dialog.commit_fields_section.expanded
        press(app, 'tab', *'Custom title', 'tab')
        press(app, *('enter' if char == '\n' else char for char in body))
        text = resize(app, (40, 10))
        assert '**Message end**' in text and '< Merge >' in text and '< Cancel >' in text
        assert dialog.getValues() == ('merge', 'Custom title', body)

        press(app, 'shift tab')  # Back to commit title.
        text = press(app, 'shift tab')  # Disclosure must be visible before moving past it.
        assert 'Customize commit title/message' in text
        press(app, 'shift tab', 'enter')  # Select rebase.
        assert dialog.getValues() == ('rebase', None, None)
        press(app, 'shift tab', 'enter')  # Select squash.
        assert dialog.commit_fields_section.expanded
        assert dialog.getValues() == ('squash', 'Custom title', body)

        # The fixed footer remains clickable with the form scrolled.
        assert '**Message end**' in press(app, 'tab', 'tab', 'tab', 'tab')
        text = press(app, 'tab')
        assert 'Message end' in text and '**Message end**' not in text
        row, line = next((i, line) for i, line in enumerate(app.loop.screen.last_text)
                         if '< Merge >' in line)
        col = line.index('Merge')
        press(app, ('mouse press', 1, col, row), ('mouse release', 1, col, row))

    pr.createPendingMerge.assert_called_once_with('abcdef0', 'squash',
                                                  commit_title='Custom title', commit_message=body)
    assert app.frame.body is screen and screen.focus_position == 1


def test_compact_merge_keeps_focus_on_commit_message(dialog_app):
    app, session = dialog_app
    pr = mergeable_pr()
    pr.commits = [SimpleNamespace(sha='abcdef0')]
    pr.createPendingMerge = Mock()
    session.getPullRequest.return_value = pr
    view = Mock(app=app, pr_key=1)
    view.doMergePullRequest = PullRequestView.doMergePullRequest.__get__(view)
    PullRequestView.mergePullRequest(view)
    overlay = app.frame.body
    editor = overlay.top_w.commit_message

    with app.loop.screen.start():
        draw(app)
        press(app, 'tab', 'tab', 'tab', 'enter', 'tab', 'tab')
        paste(app, 'FirstSecond')
        press(app, 'home', *(['right'] * 5))
        text = resize(app, (40, 4))
        assert '< Merge >' in text and 'FirstSecond' not in text
        assert app.loop.screen.canvases[-1].cursor is None
        press(app, 'enter')
        assert editor.edit_text == 'First\nSecond'
        assert editor.edit_pos == 6
        assert app.frame.body is overlay
        pr.createPendingMerge.assert_not_called()
        app.sync.submitTask.assert_not_called()
        press(app, 'tab', 'enter')

    pr.createPendingMerge.assert_called_once_with('abcdef0', 'merge', commit_title=None,
                                                  commit_message='First\nSecond')
    app.sync.submitTask.assert_called_once()


@pytest.mark.parametrize('form', ['merge', 'review'])
def test_pr_form_wheel_uses_editor_height_not_markdown_preview_height(dialog_app, form):
    app, session = dialog_app
    # The preview hides the HTML comment, but the editor still shows every line.
    body = 'Message start\n\n<!--\n' + '\n'.join(f'Line {i:02d}' for i in range(30)) + '\n-->\n\nMessage end'
    if form == 'merge':
        dialog = MergeDialog(app, mergeable_pr(), message=body)
        editor, action, tabs = dialog.commit_message, '< Merge >', 5
    else:
        commit = review_commit(session, draft=body)
        dialog = ReviewDialog(app, commit.key)
        editor, action, tabs = dialog.message, '< Save >', 3
    editor.set_edit_pos(0)
    dialog.open()

    with app.loop.screen.start():
        draw(app)
        press(app, *['tab'] * tabs)
        text = resize(app, (80, 18))
        assert 'Message start' in text and 'Message end' not in text
        lines = app.loop.screen.last_text
        row = next(i for i, line in enumerate(lines) if action in line)
        col = lines[row].index(action)
        text = press(app, *[('mouse press', 5, col, row)] * 50)
        assert 'Message end' in text and 'Message start' not in text
        assert action in text and '< Cancel >' in text
        text = press(app, *[('mouse press', 4, col, row)] * 50)
        assert 'Message start' in text and 'Message end' not in text
        assert editor.edit_pos == 0 and editor.edit_text == body


def test_merge_disclosure_preserves_focus_style_and_prefilled_fields(dialog_app):
    app, _ = dialog_app
    dialog = MergeDialog(app, mergeable_pr(), title='Prefilled title', message='Prefilled body')
    dialog.open()
    section = dialog.commit_fields_section

    with app.loop.screen.start():
        text = draw(app)
        assert '▼ Customize commit title/message' in text
        assert 'Prefilled title' in text and 'Prefilled body' in text
        canvas = app.loop.screen.canvases[-1]
        row = next(i for i, line in enumerate(canvas.decoded_text) if 'Customize' in line)
        assert any(attr == 'collapsible-title' for attr, _, _ in list(canvas.content())[row])

        press(app, 'tab', 'tab', 'tab')
        canvas = app.loop.screen.canvases[-1]
        col, row = canvas.cursor
        assert '▼ Customize' in canvas.decoded_text[row]
        assert any(attr == 'focused-collapsible-title' for attr, _, _ in list(canvas.content())[row])
        press(app, 'tab')
        assert section.focus_position == 'body'
        text = press(app, ('mouse press', 1, col, row), ('mouse release', 1, col, row))
        assert '▶ Customize commit title/message' in text
        assert 'Prefilled title' not in text and 'Prefilled body' not in text
        assert section.focus_position == 'title'
        press(app, 'tab')
        canvas = app.loop.screen.canvases[-1]
        assert '< Merge >' in canvas.decoded_text[canvas.cursor[1]]
        text = press(app, 'shift tab', 'enter')
        assert 'Prefilled title' in text and 'Prefilled body' in text
    assert dialog.getValues() == ('merge', 'Prefilled title', 'Prefilled body')


def test_merge_queue_action_wraps_and_stays_reachable(dialog_app):
    app, session = dialog_app
    pr = mergeable_pr(queue=True)
    pr.commits = [SimpleNamespace(sha='abcdef0')]
    pr.createPendingMerge = Mock(return_value=None)
    session.getPullRequest.return_value = pr
    view = Mock(app=app, pr_key=1)
    view.doMergePullRequest = PullRequestView.doMergePullRequest.__get__(view)
    app.loop.screen.size = (26, 8)
    PullRequestView.mergePullRequest(view)

    with app.loop.screen.start():
        draw(app)
        rows = app.loop.screen.last_text
        assert any('< Add to merge queue >' in row and '< Cancel >' not in row for row in rows)
        assert any('< Cancel >' in row for row in rows)
        press(app, 'tab', 'enter')  # Cancel from the second row.
        pr.createPendingMerge.assert_not_called()
        PullRequestView.mergePullRequest(view)
        draw(app)
        canvas = app.loop.screen.canvases[-1]
        assert canvas.cursor is not None
        assert '< Add to merge queue >' in canvas.decoded_text[canvas.cursor[1]]
        press(app, 'enter')  # Queue is the initial action.

    pr.createPendingMerge.assert_called_once_with('abcdef0', 'queue', commit_title=None,
                                                  commit_message=None)


@pytest.mark.parametrize('marked_count', [1, 2])
def test_review_from_list_save_and_merge_shortcut(dialog_app, marked_count):
    app, session = dialog_app
    commit = review_commit(session)
    app.saveReviews.return_value = []
    rows = [SimpleNamespace(current_commit_key=commit.key, pr_key=i) for i in range(marked_count)]
    screen = app.frame.body
    view = Mock(app=app)
    view.closeReview = PullRequestListView.closeReview.__get__(view)
    PullRequestListView.openReview(view, rows)

    with app.loop.screen.start():
        draw(app)
        assert '< Save and Merge >' in resize(app, (40, 10))
        press(app, 'meta m')

    app.saveReviews.assert_called_once_with([commit.key] * marked_count, 'COMMENT', '', True, False)
    if marked_count == 1:
        view.openMergeDialog.assert_called_once_with(rows[0].pr_key)
        app.error.assert_not_called()
    else:
        view.openMergeDialog.assert_not_called()
        app.error.assert_called_once_with('Mark exactly one pull request to save and merge.')
    assert app.frame.body is screen and screen.focus_position == 1
