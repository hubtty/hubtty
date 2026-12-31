# Copyright The Hubtty Authors.

from contextlib import nullcontext
from datetime import datetime
from functools import partial
import re
from types import SimpleNamespace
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


@pytest.fixture
def make_pr_list():
    def make(rows, *, repository_key=None):
        app = mock_app()
        app.header = urwid.Text('Header')
        app.input_buffer = []
        app.suspend_fallback_key = None
        app.config.keymap = keymap.KeyMap({})
        app.config.size_column = {'type': 'graph', 'thresholds': [1, 10, 100, 1000]}
        app.config.pr_list_options = {'sort-by': 'number', 'reverse': False}
        app.loop.screen.get_cols_rows.return_value = (120, 10)
        app.time.side_effect = lambda value: value
        prs = [SimpleNamespace(
            key=i, number=i, reviewed=False, hidden=False, starred=False, held=False,
            title=title, repository=SimpleNamespace(name=repository), author_name='Author',
            branch=branch, updated=datetime(2025, 1, 1), additions=0, deletions=0,
            commits=[SimpleNamespace(sha='abc', key=i)], getReviewState=lambda: None,
        ) for i, (title, repository, branch) in enumerate(rows, start=1)]
        app.db.getSession.return_value = nullcontext(Mock(getPullRequests=Mock(return_value=prs)))
        return PullRequestListView(app, 'state:open', repository_key=repository_key)

    return make


def test_list_wheel_scrolls_over_header_and_rows_without_keyboard_input(list_view):
    view = list_view
    app = view.app
    app.input_buffer = ['pending']
    activate = Mock()
    view.listbox.body.extend(urwid.Button(f'Row {i:02d}', on_press=activate) for i in range(25))
    view.listbox.focus_position = 3
    initial_focus = view.listbox.focus
    view.keypress = Mock(side_effect=AssertionError('Wheel input must not dispatch key commands'))

    thumb = urwid.ScrollBar.Symbols.FULL_BLOCK
    initial = view.render(SIZE, focus=True).decoded_text
    assert 'Row 00' in initial[3] and not any(thumb in line for line in initial)
    assert not wheel(view, urwid.MouseButton.WHEEL_UP, 0)
    assert wheel(view, urwid.MouseButton.WHEEL_DOWN, 2)
    scrolled = view.render(SIZE, focus=True).decoded_text
    assert 'Row 01' in scrolled[3] and any(thumb in line for line in scrolled[3:])
    delay, on_idle = app.loop.set_alarm_in.call_args.args
    assert delay == 1
    on_idle(app.loop, None)
    assert view.render(SIZE, focus=True).decoded_text == tuple(line.replace(thumb, ' ') for line in scrolled)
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


@pytest.mark.parametrize('bindings,start,advance,back', [
    ({}, 'ctrl s', 'f3', 'shift f3'), (keymap.VI_KEYMAP, '/', 'n', 'N'),
])
def test_search_navigation_wraps_in_lists(list_view, bindings, start, advance, back):
    view = list_view
    view.title = 'Results'
    view.app.config.keymap = keymap.KeyMap(bindings)
    view.app.suspend_fallback_key = None
    view.listbox.body.extend(mywid.SearchableText(text) for text in ('Needle 1', 'other', 'Needle 2', 'Needle 3'))
    view.listbox.set_focus(1)

    for key in (advance, back):
        assert view.keypress(SIZE, key) == key
        assert view.listbox.focus_position == 1
    for key in (start, *'Needle', 'enter'):
        assert view.keypress(SIZE, key) is None
    assert view.search is None
    for key, position in ((back, 0), (back, 3), (back, 2), (back, 0), (advance, 2),
                          (advance, 3), (advance, 0)):
        assert view.keypress(SIZE, key) is None
        assert view.listbox.focus_position == position
        for match in view.results:
            style = 'current-search-result' if match == position else 'search-result'
            assert view.listbox.body[match].get_text()[1][0] == (style, 6)

    view.keypress(SIZE, start)
    assert not view.results
    assert all(not row.get_text()[1] for row in view.listbox.body)


@pytest.mark.parametrize('repository_key', [1, None], ids=['single-repo', 'multi-repo'])
def test_pr_list_search_ignores_hidden_repository_column(make_pr_list, repository_key):
    rows = [('Fix pagination', 'gophercloud/gophercloud', 'main'),
            ('Update gopher examples', 'gophercloud/gophercloud', 'main')]
    if repository_key is None:
        rows.append(('Fix logging', 'owner/other', 'main'))
    view = make_pr_list(rows, repository_key=repository_key)

    for key in ('ctrl s', *'gopher', 'enter'):
        assert view.keypress(SIZE, key) is None

    first, second = view.listbox.body[:2]
    assert second.title.search_spans
    if repository_key is None:
        assert 'Repository' in view.enabled_columns
        assert view.results == [0, 1]
        assert first.repository.search_spans
        assert second.repository.search_spans
        view.app.status.update.assert_called_with(title='Search: gopher · 2 matches')
    else:
        assert 'Repository' not in view.enabled_columns
        assert view.results == [1]
        assert not first.repository.search_spans
        assert not second.repository.search_spans
        view.app.status.update.assert_called_with(title='Search: gopher · 1 match')
        assert view.keypress(SIZE, 'f3') is None
        assert view.listbox.focus is second


def test_pr_list_search_refreshes_when_resize_changes_columns(make_pr_list):
    view = make_pr_list([('Fix pagination', 'owner/project', 'gopher'),
                         ('Update gopher examples', 'owner/project', 'main')], repository_key=1)
    first, second = view.listbox.body
    assert 'Branch' in view.enabled_columns
    for key in ('ctrl s', *'gopher', 'enter', 'f3'):
        assert view.keypress(SIZE, key) is None
    assert view.listbox.focus is first
    assert first.branch.get_text()[1] == [('current-search-result', 6)]
    view.app.status.update.assert_called_with(title='Search: gopher · 1 of 2')

    view.app.loop.screen.get_cols_rows.return_value = (52, 10)
    view.onResize()
    assert 'Branch' not in view.enabled_columns
    assert view.results == [1]
    assert not first.branch.search_spans
    assert not first.branch.get_text()[1]
    view.app.status.update.assert_called_with(title='Search: gopher · 1 match')
    assert view.keypress((52, 10), 'f3') is None
    assert view.listbox.focus is second

    view.app.loop.screen.get_cols_rows.return_value = (120, 10)
    view.onResize()
    assert 'Branch' in view.enabled_columns
    assert view.results == [0, 1]
    assert first.branch.get_text()[1] == [('search-result', 6)]
    view.app.status.update.assert_called_with(title='Search: gopher · 2 of 2')
    assert view.keypress(SIZE, 'f3') is None
    assert view.listbox.focus is first


@pytest.mark.parametrize('mode,lowercase,mixed_case', [
    ('sensitive', [0], [1]),
    ('insensitive', [0, 1, 2], [0, 1, 2]),
    ('smartcase', [0, 1, 2], [1]),
])
def test_list_search_case(list_view, mode, lowercase, mixed_case):
    view = list_view
    view.title = 'Results'
    view.app.config.keymap = keymap.KeyMap({})
    view.app.config.search_case = mode
    view.app.suspend_fallback_key = None
    view.listbox.body.extend(mywid.SearchableText(text) for text in (
        'é.a', 'É.a', 'É.A', 'Éxa',
    ))
    for query, results in (('é.a', lowercase), ('É.a', mixed_case)):
        view.listbox.set_focus(0)
        for key in ('ctrl s', *query, 'enter'):
            assert view.keypress(SIZE, key) is None
        assert view.results == results
        for position in results:
            assert view.keypress(SIZE, 'f3') is None
            assert view.listbox.focus_position == position
            assert view.listbox.focus.get_text()[1] == [('current-search-result', 3)]


def test_f3_custom_command_only_runs_without_a_query(list_view):
    view = list_view
    view.title = 'Results'
    app = view.app
    app.config.keymap = keymap.KeyMap({})
    app.config.dashboards = {}
    command = {'key': 'f3', 'command': ['echo', 'custom']}
    app.config.custom_commands = {'f3': command}
    app.suspend_fallback_key = None
    view.listbox.body.append(mywid.SearchableText('match'))
    loop = urwid.MainLoop(view, screen=ScriptedScreen(size=SIZE),
                          unhandled_input=partial(App.unhandledInput, app))

    loop.process_input(['f3'])
    app.runCustomCommand.assert_called_once_with(command)
    app.runCustomCommand.reset_mock()

    loop.process_input(['ctrl s', *'match', 'enter', 'f3'])
    assert view.search_result_index == 0
    app.runCustomCommand.assert_not_called()

    loop.process_input(['esc', 'f3'])
    app.runCustomCommand.assert_called_once_with(command)


def test_search_header_shows_count_and_position(list_view):
    view = list_view
    view.title = 'Results'
    view.app.config.keymap = keymap.KeyMap({})
    view.app.suspend_fallback_key = None
    first, second = [mywid.SearchableText(text) for text in ('readme', 'reader')]
    view.listbox.body.extend((first, second))
    view.listbox.set_focus(0)

    for key in ('ctrl s', *'read'):
        view.keypress(SIZE, key)
    view.app.status.update.assert_called_with(title='Search: read · 2 matches')
    view.keypress(SIZE, 'z')
    view.app.status.update.assert_called_with(title='Search: readz · No matches')
    view.keypress(SIZE, 'backspace')
    view.keypress(SIZE, 'enter')
    view.app.status.update.assert_called_with(title='Search: read · 2 matches')
    view.keypress(SIZE, 'f3')
    view.app.status.update.assert_called_with(title='Search: read · 1 of 2')
    view.keypress(SIZE, 'shift f3')
    view.app.status.update.assert_called_with(title='Search: read · 2 of 2')
    view.listbox.body.remove(second)
    view.refreshSearch()
    view.app.status.update.assert_called_with(title='Search: read · 1 match')


@pytest.mark.parametrize('finish', [False, True], ids=['while-typing', 'after-enter'])
def test_escape_clears_the_search_without_leaving_the_screen(list_view, finish):
    view = list_view
    view.title = 'Results'
    view.app.config.keymap = keymap.KeyMap({})
    view.app.suspend_fallback_key = None
    view.listbox.body.extend(mywid.SearchableText(text) for text in ('match one', 'match two'))
    view.listbox.set_focus(0)
    for key in ('ctrl s', *'match', 'f3'):
        assert view.keypress(SIZE, key) is None
    if finish:
        assert view.keypress(SIZE, 'enter') is None
        assert view.search is None
        assert view.search_result_index == 0
        assert len(view.results) == 2

    assert view.keypress(SIZE, 'esc') is None
    assert view.search is None
    assert view.search_pattern is None
    assert not view.results
    assert view.last_search_result is None
    assert all(not row.get_text()[1] for row in view.listbox.body)
    view.app.status.update.assert_called_with(title='Results')
    assert view.keypress(SIZE, 'esc') == 'esc'


def test_next_match_uses_current_rows_after_reordering(list_view):
    view = list_view
    view.title = 'Results'
    view.app.config.keymap = keymap.KeyMap({})
    view.app.suspend_fallback_key = None
    first, second, third = [mywid.SearchableText(f'match {i}') for i in range(3)]
    view.listbox.body.extend((first, second, third))
    view.listbox.set_focus(0)
    for key in ('ctrl s', *'match', 'enter', 'f3'):
        view.keypress(SIZE, key)
    assert view.listbox.focus is first

    view.listbox.body[:] = [third, first, second]
    view.keypress(SIZE, 'f3')
    assert view.listbox.focus is second
    assert view.listbox.focus_position == 2

    view.listbox.body[:] = [mywid.SearchableText('other'), third]
    third.set_text('updated match')
    view.keypress(SIZE, 'f3')
    assert view.listbox.focus is third
    assert third.get_text()[1][-1] == ('current-search-result', 5)

    view.listbox.body.remove(third)
    view.keypress(SIZE, 'f3')
    assert view.results == []


def test_vi_pr_navigation_does_not_share_the_next_match_key():
    vi = keymap.KeyMap(keymap.VI_KEYMAP)
    assert vi.getCommands(['n']) == [keymap.NEXT_SEARCH_RESULT]
    assert vi.getCommands(['N']) == [keymap.PREV_SEARCH_RESULT]
    assert vi.getCommands([']', 'p']) == [keymap.NEXT_PR]
    assert vi.getCommands(['[', 'p']) == [keymap.PREV_PR]
    default = keymap.KeyMap({})
    assert default.getCommands(['n']) == [keymap.NEXT_PR]
    assert default.getCommands(['p']) == [keymap.PREV_PR]


def test_list_scrollbar_supports_track_click_and_drag_even_when_idle():
    app = mock_app()
    activate = Mock()
    rows = [urwid.Button(f'Row {i:02d}', on_press=activate) for i in range(25)]
    listbox = urwid.ListBox(mywid.IndexedListWalker(rows), wheel='view')
    viewport = mywid.ActivityScrollBar(listbox, app)
    size = (20, 6)
    col = size[0] - 1
    thumb = urwid.ScrollBar.Symbols.FULL_BLOCK
    lines = viewport.render(size, focus=True).decoded_text
    assert not any(thumb in line for line in lines)

    assert viewport.mouse_event(size, 'mouse press', 1, col, size[1] - 1, True)
    lines = viewport.render(size, focus=True).decoded_text
    assert 'Row 24' in lines[-1] and thumb in lines[-1]
    assert viewport.mouse_event(size, 'mouse drag', 1, col, 0, True)
    assert viewport.mouse_event(size, 'mouse release', 1, col, 0, True)
    lines = viewport.render(size, focus=True).decoded_text
    assert 'Row 00' in lines[0] and thumb in lines[0]
    activate.assert_not_called()


def test_scrollbar_ignores_focus_changes_until_keyboard_moves_the_view():
    app = mock_app()
    listbox = urwid.ListBox(mywid.IndexedListWalker([urwid.Button(f'Row {i}') for i in range(10)]))
    viewport = mywid.ActivityScrollBar(listbox, app)
    size = (20, 4)
    thumb = urwid.ScrollBar.Symbols.FULL_BLOCK
    viewport.render(size, focus=True)

    for _ in range(3):
        viewport.keypress(size, 'down')
        lines = viewport.render(size, focus=True).decoded_text
        assert 'Row 0' in lines[0] and not any(thumb in line for line in lines)
    app.loop.set_alarm_in.assert_not_called()

    viewport.keypress(size, 'down')
    lines = viewport.render(size, focus=True).decoded_text
    assert 'Row 1' in lines[0] and any(thumb in line for line in lines)
    app.loop.set_alarm_in.assert_called_once()


@pytest.mark.parametrize('description, fallback', [
    ('[Details](https://example.invalid/details)', 1),
    ('Plain description', 0),
])
def test_pr_detail_refresh_restores_focus_after_last_check_is_removed(monkeypatch, description, fallback):
    app = mock_app()
    app.header = urwid.Text('Header')
    check = SimpleNamespace(name='CI', url='https://example.invalid/check', message='Passed',
                            state='success', started=None, finished=None)
    commit = SimpleNamespace(key=1, sha='abc', checks=[check])
    pr = Mock(number=1, title='Title', body=description, branch='main', state='open',
              author_name='Author', commits=[commit], labels=[], approvals=[], messages=[])
    pr.author.email = None
    pr.repository.name = 'owner/repo'
    session = Mock()
    session.getPullRequest.return_value = pr
    app.db.getSession.return_value = nullcontext(session)
    monkeypatch.setattr(PullRequestView, 'checkGitRepo', lambda self: None)
    monkeypatch.setattr('hubtty.view.pull_request.gitrepo.get_repo', Mock())

    class StubCommitRow(urwid.Text):
        def __init__(self, app, view, repo, commit):
            super().__init__('Commit')

        def update(self, commit):
            pass

    monkeypatch.setattr('hubtty.view.pull_request.CommitRow', StubCommitRow)
    view = PullRequestView(app, 1)
    assert view.check_results.selectable()
    assert view.grid.contents[fallback][0].selectable()
    view.grid.focus_position = 3
    view.render(SIZE, focus=True)

    commit.checks.clear()
    view.refresh()

    assert not view.check_results.selectable()
    assert view.grid.focus_position == fallback


@pytest.fixture
def searchable_pr(monkeypatch):
    app = mock_app()
    app.header = urwid.Text('Header')
    app.input_buffer = []
    app.suspend_fallback_key = None
    app.config.keymap = keymap.KeyMap({})
    app.config.hide_generated_files = False
    app.config.hide_comments = [re.compile('bot')]
    app.config.reviewkeys = {}
    app.time.side_effect = lambda timestamp: timestamp
    commit = SimpleNamespace(key=1, sha='abcdef1', message='Needle commit', checks=[], files=[])
    pr = Mock(number=1, title='Title', body='', branch='Needle-branch', state='open',
              author_name='Author', commits=[commit], labels=[], approvals=[], messages=[])
    pr.author.email = None
    pr.repository.name = 'owner/repo'
    commit.pull_request = pr
    session = Mock()
    session.getPullRequest.return_value = pr
    app.db.getSession.return_value = nullcontext(session)
    monkeypatch.setattr(PullRequestView, 'checkGitRepo', lambda self: None)
    monkeypatch.setattr('hubtty.view.pull_request.gitrepo.get_repo', Mock())
    view = PullRequestView(app, 1)
    app.frame = urwid.Frame(view)
    return view, pr


@pytest.mark.parametrize('target', ['diff', 'repository'])
@pytest.mark.parametrize('interaction', ['keyboard', 'mouse'])
def test_pr_search_leaves_destination_title_intact(searchable_pr, monkeypatch, target, interaction):
    view, _ = searchable_pr
    app = view.app
    app.screens = []
    app._screenTitle = App._screenTitle
    app.changeScreen = partial(App.changeScreen, app)
    app.config.diff_view = 'side-by-side'
    size = (80, 30)
    destination = urwid.SolidFill()
    destination.title = 'Diff destination' if target == 'diff' else 'Query destination'
    if target == 'diff':
        monkeypatch.setattr('hubtty.view.pull_request.view_side_diff.SideDiffView',
                            Mock(return_value=destination))
    else:
        app.doSearch.side_effect = lambda query: app.changeScreen(destination)

    for key in ('ctrl s', *'Needle', 'enter'):
        assert view.keypress(size, key) is None
    search_title = view.searchTitle()
    if target == 'diff':
        commit = view.commit_rows[1]
        commit.expandContract(None)
        view.listbox.set_focus(view.listbox.body.index(commit))
        commit.pile.focus_position = 1
        commit.more.focus_position = len(commit.more.contents) - 1
        label = 'Diff'
    else:
        view.listbox.set_focus(0)
        view.grid.focus_position = 0
        info = view.grid.contents[0][0]._w
        info.focus_position = 1
        info.focus.focus_position = 1
        label = 'owner/repo'

    canvas = view.render(size, focus=True)
    if interaction == 'keyboard':
        assert view.keypress(size, 'enter') is None
    else:
        col, row = next((line.index(label), i) for i, line in enumerate(canvas.decoded_text) if label in line)
        for event in ('mouse press', 'mouse release'):
            view.mouse_event(size, event, urwid.MouseButton.LEFT, col, row, True)

    if target == 'repository':
        app.doSearch.assert_called_once_with('state:open repo:owner/repo')
    assert app.frame.body is destination
    app.status.update.assert_called_with(error=False, title=destination.title)
    App.backScreen(app)
    assert app.frame.body is view
    app.status.update.assert_called_with(title=search_title)


@pytest.mark.parametrize('width,bindings,start,advance,back', [
    (70, {}, 'ctrl s', 'f3', 'shift f3'), (168, keymap.VI_KEYMAP, '/', 'n', 'N'),
])
def test_pr_search_reveals_matches_inside_wrapped_content(searchable_pr, width, bindings, start, advance, back):
    view, pr = searchable_pr
    view.app.config.keymap = keymap.KeyMap(bindings)
    pr.body = '\n\n'.join([
        *('Description filler ' * 8 for _ in range(10)),
        'First [Nee](https://example.invalid/first)**dle** description',
        *('More description filler ' * 8 for _ in range(10)),
        'Second Needle description',
    ])
    view.refresh()
    inline = SimpleNamespace(file=SimpleNamespace(path='code.py'),
                             original_commit_id='abcdef1', original_line=30,
                             message='Inline Needle comment')
    view.listbox.body.append(pr_message(view.app, 'Review body', draft=False, comments=[inline]))
    size = (width, 8)
    view.app.config.search_case = 'smartcase'
    for key in (start, *'needle', 'enter'):
        assert view.keypress(size, key) is None
    matches = ('Needle-branch', 'First Needle description', 'Second Needle description',
               'Needle commit', 'Inline Needle comment')
    jumps = [(advance, expected) for expected in (*matches, matches[0])]
    jumps.extend((back, expected) for expected in reversed(matches))
    for key, expected in jumps:
        assert view.keypress(size, key) is None
        canvas = view.render(size, focus=True)
        highlighted = [attr.layers if isinstance(attr, urwid.LayeredAttr) else (attr,)
                       for line, content in zip(canvas.decoded_text, canvas.content()) if expected in line
                       for attr, _, text in content if b'Needle' in text]
        assert any('current-search-result' in layers for layers in highlighted), expected
    view.app.openURL.assert_not_called()


def test_pr_search_excludes_clipped_branch_suffix(searchable_pr):
    view, pr = searchable_pr
    prefix = 'branch-' + 'x' * 55
    pr.branch = prefix + 'needle'
    view.refresh()
    size = (49, 12)

    for key in ('ctrl s', *'needle', 'enter', 'f3'):
        assert view.keypress(size, key) is None
    assert view.results == []
    view.app.status.update.assert_called_with(title='Search: needle · No matches')

    pr.branch = 'needle-' + prefix
    view.refresh()
    assert len(view.results) == 1
    assert view.keypress(size, 'f3') is None
    assert view.search_result_index == 0
    assert any('needle-branch' in line for line in view.render(size, focus=True).decoded_text)


def test_pr_search_anchors_partial_match_to_visible_text(searchable_pr):
    view, pr = searchable_pr
    pr.branch = 'needle' + 'x' * 43
    view.branch_label.align = 'right'
    view.refresh()
    size = (60, 12)
    for key in ('ctrl s', *'needle', 'enter', 'f3'):
        assert view.keypress(size, key) is None
    assert len(view.results) == 1
    _, widget, start, anchor = view.results[0]
    assert widget is view.branch_label and start == 0 and anchor == 2
    canvas = view.render(size, focus=True)
    assert any('current-search-result' in (attr.layers if isinstance(attr, urwid.LayeredAttr) else (attr,))
               and text == b'edle' for line in canvas.content() for attr, _, text in line)


def test_pr_search_rechecks_ellipsized_filename_on_resize(searchable_pr):
    view, pr = searchable_pr
    path = 'filename-' + 'x' * 35 + '-needle.py'
    pr.commits[0].files = [SimpleNamespace(
        status='modified', inserted=1, deleted=0, display_path=path,
        draft_comments=[], current_comments=[],
    )]
    # Rebuild the commit row with the file, then expand it with the retained query.
    view.listbox.body.remove(view.commit_rows.pop(1))
    view.refresh()
    commit = view.commit_rows[1]
    view.listbox.set_focus(view.listbox.body.index(commit))
    narrow, wide = (41, 14), (90, 14)

    for key in ('ctrl s', *'needle', 'enter', 'enter'):
        assert view.keypress(narrow, key) is None
    assert commit.expanded
    assert any('filename-' in line and '…' in line for line in view.render(narrow, focus=True).decoded_text)
    assert view.results == []

    view.render(wide, focus=True)
    view.app.status.update.assert_called_with(title='Search: needle · 1 match')
    assert view.keypress(wide, 'f3') is None
    canvas = view.render(wide, focus=True)
    assert any(path in line for line in canvas.decoded_text)
    assert any('current-search-result' in (attr.layers if isinstance(attr, urwid.LayeredAttr) else (attr,))
               and text == b'needle' for line in canvas.content() for attr, _, text in line)

    view.render(narrow, focus=True)
    assert not view.results
    view.app.status.update.assert_called_with(title='Search: needle · No matches')


@pytest.mark.parametrize('key,expected', [('f3', 'Next token'), ('shift f3', 'Previous token')])
def test_first_pr_match_starts_inside_a_scrolled_description(searchable_pr, key, expected):
    view, pr = searchable_pr
    pr.body = '\n\n'.join([
        'First token', *('Before' for _ in range(10)), 'Previous token',
        'Scroll anchor', *('Between' for _ in range(10)), 'Next token',
        *('After' for _ in range(10)), 'Last token',
    ])
    view.refresh()
    size = (168, 8)
    list_size = view._w.listbox_size(size, True)
    view.listbox.set_focus(0)
    view.listbox.calculate_visible(list_size, focus=True)
    grid = view.grid.render(list_size[:1], focus=True)
    anchor = next(i for i, line in enumerate(grid.decoded_text) if 'Scroll anchor' in line)
    view.listbox.shift_focus(list_size, -anchor)
    visible = view.render(size, focus=True).decoded_text
    assert any('Scroll anchor' in line for line in visible)
    assert not any('token' in line for line in visible)

    for keypress in ('ctrl s', *'token', 'enter', key):
        assert view.keypress(size, keypress) is None
    assert any(expected in line for line in view.render(size, focus=True).decoded_text)
    assert view.search_result_index == (2 if key == 'f3' else 1)


def test_vi_pr_navigation_remains_available_after_a_search(searchable_pr):
    view, _ = searchable_pr
    app = view.app
    app.config.keymap = keymap.KeyMap(keymap.VI_KEYMAP)
    app.config.dashboards = {}
    app.config.custom_commands = {}
    app.getGlobalCommands.return_value = []
    app.clearInputBuffer = partial(App.clearInputBuffer, app)
    app.frame = urwid.Frame(body=view)
    loop = urwid.MainLoop(app.frame, screen=ScriptedScreen(size=SIZE),
                          unhandled_input=partial(App.unhandledInput, app))
    adjacent = app.findPullRequestList.return_value
    adjacent.getNextPullRequestKey.return_value = None
    adjacent.getPrevPullRequestKey.return_value = None

    loop.process_input(['/', *'Needle', 'enter', 'n'])
    app.findPullRequestList.assert_not_called()
    loop.process_input([']', 'p', '[', 'p'])
    adjacent.getNextPullRequestKey.assert_called_once_with(1)
    adjacent.getPrevPullRequestKey.assert_called_once_with(1)
    assert app.input_buffer == []


def test_pr_search_skips_hidden_comments_and_collapsed_details(searchable_pr):
    view, pr = searchable_pr
    pr.messages = [SimpleNamespace(
        key=1, commit=pr.commits[0], author=SimpleNamespace(name='Bot', username='bot', email=None),
        author_name='Bot', created=datetime(2025, 1, 1), draft=False, comments=[],
        message='Visible token\n\n<details>\n<summary>More</summary>\n\nCollapsed token\n\n</details>',
    )]
    view.refresh()
    size = (90, 10)
    for key in ('ctrl s', *'token', 'enter', 'f3'):
        view.keypress(size, key)
    assert not view.results

    view.keypress(size, 't')
    assert len(view.results) == 1
    view.keypress(size, 'f3')
    assert any('Visible token' in line for line in view.render(size, focus=True).decoded_text)
    message = view.message_rows[1].original_widget
    section = message.pile.contents[1][0]
    section.toggle(None)
    view.keypress(size, 'f3')
    assert len(view.results) == 2
    assert any('Collapsed token' in line for line in view.render(size, focus=True).decoded_text)

    section.toggle(None)
    view.keypress(size, 'f3')
    assert len(view.results) == 1
    assert not any('Collapsed token' in line for line in view.render(size, focus=True).decoded_text)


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


def test_pr_detail_scrollbar_can_return_to_top_of_clipped_description(monkeypatch):
    app = mock_app()
    app.header = urwid.Text('Header')
    monkeypatch.setattr(PullRequestView, 'checkGitRepo', lambda self: None)
    monkeypatch.setattr(PullRequestView, 'refresh', lambda self: None)
    view = PullRequestView(app, 1)
    description = '\n\n'.join(f'Paragraph {i}' for i in range(30))
    view.pr_description.set_description('Description heading', description)
    view.listbox.body.extend(pr_message(app, f'Comment {i}', draft=False) for i in range(30))
    size = (165, 10)  # Fit the metadata and description side by side.
    body_size = (size[0] - 1, size[1] - 2)
    assert view.listbox.require_relative_scroll(body_size)
    thumb = urwid.ScrollBar.Symbols.FULL_BLOCK
    col = size[0] - 1
    top = 2

    rows_max = Mock(wraps=view.listbox.rows_max)
    monkeypatch.setattr(view.listbox, 'rows_max', rows_max)
    assert 'Description heading' in view.render(size, focus=True).decoded_text[top]
    rows_max.assert_not_called()  # The unclipped endpoint still uses indexed geometry.
    for _ in range(5):
        assert view.mouse_event(size, 'mouse press', urwid.MouseButton.WHEEL_DOWN, 20, top, True)
    lines = view.render(size, focus=True).decoded_text
    assert view.listbox.get_first_visible_pos(body_size, focus=True) == 0
    assert not any('Description heading' in line for line in lines)
    thumb_row = next(i for i, line in enumerate(lines) if line[col] == thumb)
    assert thumb_row > top

    assert view.mouse_event(size, 'mouse press', 1, col, thumb_row, True)
    for pointer in (top + 2, top + 3, top + 4):
        assert view.mouse_event(size, 'mouse drag', 1, col, pointer, True)
        lines = view.render(size, focus=True).decoded_text
        first = view.listbox.get_first_visible_pos(body_size, focus=True)
        assert (first == 0) == (pointer == top + 2)
        assert lines[pointer][col] == thumb
    assert any('Comment' in line for line in lines)

    assert view.mouse_event(size, 'mouse drag', 1, col, top, True)
    assert view.mouse_event(size, 'mouse release', 1, col, top, True)
    rows_max.reset_mock()
    lines = view.render(size, focus=True).decoded_text
    assert 'Description heading' in lines[top]
    assert lines[top][col] == thumb
    rows_max.assert_not_called()  # Releasing the thumb restores indexed geometry.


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
