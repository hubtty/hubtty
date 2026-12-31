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

import re
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import urwid
from urwid.str_util import calc_width

from hubtty import mywid
from hubtty.markdown import Renderer
from hubtty.view.pull_request import CommitRow, PrDescriptionBox, PullRequestListBox
from tests.pr_widgets import mock_app, pr_message


HEIGHT = 8
CODE_LINES = [f'example line {i:02d}' for i in range(14)]
FENCE = '```\n' + '\n'.join(CODE_LINES) + '\n```'
TOP_URL = 'https://example.invalid/top'
TOP = f'[Top]({TOP_URL})'
BOTTOM = '[Bottom](https://example.invalid/bottom)'
REPLY = (b'< Reply >', 'focused-commit-button')


def test_search_highlights_preserve_link_markup_and_activation():
    link = mywid.Link('ab', 'link', 'focused-link')
    selected = Mock()
    urwid.connect_signal(link, 'selected', selected)
    text = mywid.HyperText([link, ('bold', 'aba'), ' tail'])

    pattern = mywid.compileSearchPattern('ABA', 'insensitive')
    assert text.search(pattern, 'search-result')
    assert text.search_offsets == [0, 2]
    assert text.get_text()[1][0] == ('search-result', 5)
    assert text.search(pattern, 'search-result', current_offset=0)
    assert text.get_text()[1][:2] == [('current-search-result', 3), ('search-result', 2)]
    assert text.search(pattern, 'search-result', current_offset=2)
    text.focusFirstItem()
    assert text.get_text()[1][:2] == [('search-result', 2), ('current-search-result', 3)]
    text.select()
    selected.assert_called_once_with(link)

    assert not text.search(None, 'search-result')
    assert text.get_text() == ('ababa tail', [('focused-link', 2), ('bold', 3)])


def description(app, body):
    widget = PrDescriptionBox(app, Renderer(app))
    widget.set_description('Title', body)
    return widget


@pytest.fixture
def wrapped_description():
    app = mock_app()
    desc = description(app, f'{TOP} ' + 'Prose between the links. ' * 16 + BOTTOM)
    return app, desc, (28, HEIGHT)


def visible_focus(canvas, label, attr='focused-link'):
    return any((style.layers[0] if isinstance(style, urwid.LayeredAttr) else style) == attr
               and text == label for row in canvas.content() for style, _, text in row)


def step_to_focus(box, size, key, label, attr='focused-link'):
    direction = 1 if key == 'down' else -1
    seen = set(box.render(size, focus=True).text)
    for _ in range(box.rows_max(size, focus=True)):
        before = box.get_scrollpos(size, focus=True)
        box.keypress(size, key)
        canvas = box.render(size, focus=True)
        seen.update(canvas.text)
        delta = direction * (box.get_scrollpos(size, focus=True) - before)
        if visible_focus(canvas, label, attr):
            assert delta in (0, 1)
            return {row.rstrip() for row in seen}
        assert delta == 1
    pytest.fail(f'Never focused {label!r} going {key}')


@pytest.mark.parametrize('width', [100, 180])
def test_description_arrows_reveal_links_and_reach_next_control(width):
    app = mock_app()
    tail = '\n\n'.join(f'Plain paragraph {i}' for i in range(10))
    desc = description(app, f'{TOP}\n\n{FENCE}\n\n{BOTTOM}\n\n{tail}')
    grid = urwid.GridFlow([urwid.Text('Metadata'), desc, urwid.Text('Votes'), mywid.HyperText('')],
                          cell_width=80, h_sep=2, v_sep=1, align='left', focus=desc)
    activated = Mock()
    commits = mywid.TextButton(('next', 'Commits'), on_press=activated,
                               focus_map={'next': 'focused-next'})
    box = PullRequestListBox([grid, commits])
    size = (width, HEIGHT)

    box.keypress(size, 'down')
    first = box.render(size, focus=True)
    assert visible_focus(first, b'Top')
    assert not any(b'Bottom' in row for row in first.text)

    seen = step_to_focus(box, size, 'down', b'Bottom')
    assert all(any(line.encode() in row for row in seen) for line in CODE_LINES)

    for _ in range(HEIGHT + 1):
        box.keypress(size, 'down')
    scrolled = box.render(size, focus=True)
    assert grid.focus is desc
    assert any(b'Plain paragraph' in row for row in scrolled.text)
    assert not any(b'Bottom' in row for row in scrolled.text)

    step_to_focus(box, size, 'down', b'Commits', 'focused-next')
    assert box.focus is commits
    box.keypress(size, 'enter')
    activated.assert_called_once_with(commits)

    step_to_focus(box, size, 'up', b'Bottom')
    step_to_focus(box, size, 'up', b'Top')
    box.keypress(size, 'enter')
    app.openURL.assert_called_once_with(TOP_URL)


def test_arrows_defer_focus_until_wrapped_text_links_are_visible(wrapped_description):
    _, desc, size = wrapped_description
    box = PullRequestListBox([desc])
    box.keypress(size, 'down')
    assert visible_focus(box.render(size, focus=True), b'Top')
    text = desc.pile.focus
    before = box.get_scrollpos(size, focus=True)
    remembered = text.last_focused_index

    box.keypress(size, 'down')
    assert box.get_scrollpos(size, focus=True) == before + 1
    assert visible_focus(box.render(size, focus=True), b'Top')
    assert text.last_focused_index == remembered

    step_to_focus(box, size, 'down', b'Bottom')
    step_to_focus(box, size, 'up', b'Top')


@pytest.mark.parametrize('focus_top', [False, True])
def test_down_keeps_scrolling_after_page_down(wrapped_description, focus_top):
    app, desc, size = wrapped_description
    box = PullRequestListBox([desc])
    if focus_top:
        box.keypress(size, 'down')
        assert visible_focus(box.render(size, focus=True), b'Top')
    box.keypress(size, 'page down')
    assert not any(b'Top' in row for row in box.render(size, focus=True).text)
    before = box.get_scrollpos(size, focus=True)

    if focus_top:
        box.keypress(size, 'enter')
        app.openURL.assert_not_called()
    box.keypress(size, 'down')
    assert box.get_scrollpos(size, focus=True) == before + 1
    step_to_focus(box, size, 'down', b'Bottom')


def test_down_skips_links_above_viewport_at_end_of_list():
    app = mock_app()
    tail = '\n\n'.join(f'Plain paragraph {i}' for i in range(8))
    message = pr_message(app, f'{TOP}\n\n{tail}', draft=False)
    next_message = pr_message(app, 'Next comment', draft=False)
    box = PullRequestListBox([message, next_message])
    size = (80, 7)

    box.keypress(size, 'down')
    assert visible_focus(box.render(size, focus=True), *REPLY)
    box.keypress(size, 'page down')
    box.keypress(size, 'page down')
    size = (80, HEIGHT)  # Reveal the final row without moving focus.
    canvas = box.render(size, focus=True)
    assert box.focus is message
    assert not visible_focus(canvas, *REPLY)
    assert not any(b'Top' in row for row in canvas.text)
    assert any(b'Next comment' in row for row in canvas.text)
    scroll = box.get_scrollpos(size, focus=True)
    assert scroll == box.rows_max(size, focus=True) - size[1]

    box.keypress(size, 'down')
    assert box.focus is next_message
    assert box.get_scrollpos(size, focus=True) == scroll
    assert visible_focus(box.render(size, focus=True), *REPLY)


def test_up_skips_links_below_viewport_after_page_up():
    app = mock_app()
    prose = '\n\n'.join(f'Plain paragraph {i}' for i in range(4))
    desc = description(app, f'{TOP}\n\n{prose}\n\n[Middle](https://example.invalid) {BOTTOM}')
    box = PullRequestListBox([desc])
    size = (80, HEIGHT)

    box.keypress(size, 'down')
    step_to_focus(box, size, 'down', b'Middle')
    step_to_focus(box, size, 'down', b'Bottom')
    box.keypress(size, 'page up')
    canvas = box.render(size, focus=True)
    assert not any(b'Middle' in row or b'Bottom' in row for row in canvas.text)
    assert any(b'Top' in row for row in canvas.text)

    box.keypress(size, 'up')
    assert visible_focus(box.render(size, focus=True), b'Top')
    assert box.get_scrollpos(size, focus=True) == 0


def test_enter_activates_wrapped_link_with_visible_continuation():
    app = mock_app()
    label = 'First ' + 'continuation ' * 17 + 'Last'
    tail = '\n\n'.join(f'Trailing paragraph {i}' for i in range(8))
    desc = description(app, f'[{label}]({TOP_URL})\n\n{tail}')
    box = PullRequestListBox([desc])
    size = (28, HEIGHT)

    box.keypress(size, 'down')
    assert visible_focus(box.render(size, focus=True), b'First continuation')
    box.keypress(size, 'page down')
    canvas = box.render(size, focus=True)
    assert not any(b'First' in row for row in canvas.text)
    assert visible_focus(canvas, b'continuation continuation')
    box.keypress(size, 'enter')
    app.openURL.assert_called_once_with(TOP_URL)

    box.keypress(size, 'page down')
    assert not any(attr == 'focused-link' for row in box.render(size, focus=True).content()
                   for attr, _, _ in row)
    box.keypress(size, 'enter')
    app.openURL.assert_called_once_with(TOP_URL)


def test_enter_activates_wrapped_button_with_visible_continuation():
    activated = Mock()
    label = 'First ' + 'continuation ' * 17 + 'Last'
    button = mywid.TextButton(('button', label), on_press=activated,
                              focus_map={'button': 'focused-button'})
    box = PullRequestListBox([button])
    size = (28, HEIGHT)
    assert visible_focus(box.render(size, focus=True), b'First continuation', 'focused-button')

    box.keypress(size, 'page down')
    canvas = box.render(size, focus=True)
    assert not any(b'First' in row for row in canvas.text)
    assert visible_focus(canvas, b'continuation continuation', 'focused-button')
    box.keypress(size, 'enter')
    activated.assert_called_once_with(button)


@pytest.mark.parametrize('width', [32, 80])
def test_expanded_commit_arrows_reveal_all_files_before_moving_focus(width):
    app = mock_app()
    app.config.hide_generated_files = False
    pr_view = Mock()
    pr = SimpleNamespace(repository=SimpleNamespace(name='owner/repo'), canMerge=lambda: False)
    paths = [f'src/file{i:02d}.py' for i in range(14)]
    files = [SimpleNamespace(display_path=path, status='modified', inserted=1, deleted=1,
                             draft_comments=[], current_comments=[]) for path in paths]
    commit = SimpleNamespace(key=1, sha='0123456789', message='Commit title',
                             pull_request=pr, files=files)
    row = CommitRow(app, pr_view, None, commit, expanded=True)
    box = PullRequestListBox([row])
    size = (width, HEIGHT)
    assert visible_focus(box.render(size, focus=True), b' Commit title', 'focused-commit-name')

    seen = step_to_focus(box, size, 'down', b'Diff', 'focused-commit-button')
    assert all(any(path.encode() in line for line in seen) for path in paths)
    box.keypress(size, 'enter')
    pr_view.diff.assert_called_once_with(commit.key)

    seen = step_to_focus(box, size, 'up', b' Commit title', 'focused-commit-name')
    assert all(any(path.encode() in line for line in seen) for path in paths)


def test_commit_file_summary_aligns_counts_and_preserves_generated_totals(monkeypatch):
    app = mock_app()
    app.config.hide_generated_files = True
    app.config.generated_files = []
    app.config.git_root = '/unused'
    filter_class = Mock(return_value=SimpleNamespace(is_generated=lambda path: path.endswith('.generated')))
    monkeypatch.setattr('hubtty.view.pull_request.GeneratedFileFilter', filter_class)
    pr = SimpleNamespace(repository=SimpleNamespace(name='owner/repo'), canMerge=lambda: False)
    long_path = 'src/日本語/' + 'nested/' * 10 + 'main.py'
    files = [SimpleNamespace(path=path, display_path=path, status=status, inserted=added, deleted=removed,
                             draft_comments=[], current_comments=[])
             for path, status, added, removed in [
                 (long_path, 'modified', 10, 2),
                 ('short.py', 'modified', 2, 21),
                 ('one.generated', 'added', 3, 4),
                 ('two.generated', 'modified', 100, 6),
                 ('ignored', None, 999, 999),
             ]]
    commit = SimpleNamespace(key=1, sha='0123456789', message='Commit title', pull_request=pr, files=files)
    row = CommitRow(app, Mock(), None, commit, expanded=True)

    for width in (120, 26, 120):
        lines = row.render((width,), focus=True).decoded_text
        assert len(lines) == 6
        if width == 120:
            assert lines[1].startswith(long_path)
            assert lines[3].startswith('2 generated files')
        else:
            assert lines[1].startswith('src/日本語/') and '…' in lines[1]
            assert lines[3].startswith('2 generated')
        counts = [re.search(r'(\+\d+), +(-\d+)\s*$', line) for line in lines[1:5]]
        assert all(counts), lines
        assert [match.groups() for match in counts] == [
            ('+10', '-2'), ('+2', '-21'), ('+103', '-10'), ('+115', '-33'),
        ]
        assert len({tuple(calc_width(match.string, 0, match.end(group)) for group in (1, 2))
                    for match in counts}) == 1
        assert '< Diff >' in lines[-1]


def test_message_arrows_reveal_reply_and_inline_link():
    app = mock_app()
    url = 'https://example.invalid/inline'
    comment = SimpleNamespace(file=SimpleNamespace(path='example.py'), original_commit_id='0123456789',
                              original_line=7, message=f'[Inline]({url})')
    message = pr_message(app, FENCE, draft=False, comments=[comment])
    message.reply = Mock()
    box = PullRequestListBox([urwid.Padding(message, width=80)])
    size = (100, HEIGHT)

    box.keypress(size, 'down')
    assert visible_focus(box.render(size, focus=True), *REPLY)
    step_to_focus(box, size, 'down', b'Inline')
    box.keypress(size, 'enter')
    app.openURL.assert_called_once_with(url)
    step_to_focus(box, size, 'up', *REPLY)
    box.keypress(size, 'enter')
    message.reply.assert_called_once_with()


def test_message_up_does_not_skip_body_between_list_items():
    message = pr_message(mock_app(), FENCE, draft=False)
    message.reply = Mock()
    box = PullRequestListBox([message, urwid.Button('Next comment')])
    box.set_focus(1)
    box.set_focus_valign('bottom')
    size = (80, HEIGHT)
    box.render(size, focus=True)

    box.keypress(size, 'up')
    box.keypress(size, 'enter')
    message.reply.assert_not_called()
    step_to_focus(box, size, 'up', *REPLY)
    box.keypress(size, 'enter')
    message.reply.assert_called_once_with()


def test_message_arrows_reveal_collapsible_control():
    message = pr_message(mock_app(), f'{FENCE}\n\n<details><summary>More</summary>Body</details>',
                         draft=False)
    box = PullRequestListBox([message])
    size = (80, HEIGHT)

    box.keypress(size, 'down')
    assert visible_focus(box.render(size, focus=True), *REPLY)
    step_to_focus(box, size, 'down', '▶ More'.encode(), 'focused-collapsible-title')
    step_to_focus(box, size, 'up', *REPLY)


def test_enter_toggles_markdown_details_from_wrapped_summary():
    app = mock_app()
    title = 'First ' + 'continuation ' * 17 + 'Last'
    tail = '\n\n'.join(f'Trailing paragraph {i}' for i in range(12))
    body = f'<details>\n<summary>{title}</summary>\n\nHidden body\n\n</details>\n\n{tail}'
    message = pr_message(app, body, draft=False)
    box = PullRequestListBox([message])
    size = (28, HEIGHT)

    box.keypress(size, 'down')
    assert visible_focus(box.render(size, focus=True), *REPLY)
    step_to_focus(box, size, 'down', '▶ First continuation'.encode(), 'focused-collapsible-title')
    box.keypress(size, 'page down')
    canvas = box.render(size, focus=True)
    assert not any(b'First' in row for row in canvas.text)
    assert visible_focus(canvas, b'continuation continuation', 'focused-collapsible-title')
    box.keypress(size, 'enter')
    assert any(b'Hidden body' in row for row in message.render(size[:1], focus=True).text)

    box.keypress(size, 'page down')
    assert not any(attr == 'focused-collapsible-title' for row in box.render(size, focus=True).content()
                   for attr, _, _ in row)
    box.keypress(size, 'enter')
    assert any(b'Hidden body' in row for row in message.render(size[:1], focus=True).text)


def test_message_keyboard_skips_code_blocks_and_blank_separator():
    app = mock_app()
    url = 'https://example.invalid'
    body = f'```python\nprint(1)\n```\n\n```python\nprint(2)\n```\n\n[Prose]({url})'
    widget = pr_message(app, body, draft=False)
    widget.reply = Mock()
    size = (80,)
    assert widget.move_cursor_to_coords(size, 0, 0)

    widget.keypress(size, 'down')
    widget.render(size, focus=True)
    widget.keypress(size, 'enter')
    app.openURL.assert_called_once_with(url)
    widget.reply.assert_not_called()

    widget.keypress(size, 'up')
    widget.render(size, focus=True)
    widget.keypress(size, 'enter')
    widget.reply.assert_called_once_with()


def test_message_keyboard_skips_prose_after_code_block():
    message = pr_message(mock_app(), '```python\nprint(1)\n```\n\nPlain prose', draft=False)
    message.reply = Mock()
    activated = Mock()
    next_row = urwid.Button('Next row', on_press=activated)
    pile = urwid.Pile([message, next_row])
    size = (80,)
    assert message.move_cursor_to_coords(size, 0, 0)

    pile.keypress(size, 'down')
    assert pile.focus is next_row
    pile.keypress(size, 'enter')
    activated.assert_called_once_with(next_row)
    message.reply.assert_not_called()
