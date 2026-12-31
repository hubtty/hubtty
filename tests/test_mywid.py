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

"""Tests for editor widgets and overlays."""

from unittest.mock import Mock

import pytest
import urwid

from hubtty import keymap
from hubtty import markdown
from hubtty import mywid


@pytest.fixture
def editor_keymap(monkeypatch):
    monkeypatch.setattr(urwid.command_map, '_command', urwid.command_map._command.copy())
    keymap.KeyMap({}).updateCommandMap()


class FakeScreen:
    def __init__(self, cols=100, rows=40):
        self.cols = cols
        self.rows = rows

    def get_cols_rows(self):
        return (self.cols, self.rows)


class FakeApp:
    def __init__(self, cols=100, rows=40):
        self.loop = Mock(spec=urwid.MainLoop, screen=FakeScreen(cols, rows))

    def openURL(self, url):
        pass


class StubRenderer:
    """A minimal stand-in for markdown.Renderer with a render(text)
    method, so GrowingEditBox doesn't need the real mistune-based
    parser for pure sizing/focus-switching tests."""

    def __init__(self, prefix='PREVIEW: '):
        self.prefix = prefix
        self.calls = 0

    def render(self, text):
        self.calls += 1
        return [(self.prefix + text)]


def make_edit(text=''):
    return mywid.MyEdit('Message: \n', edit_text=text, multiline=True)


def test_ctrl_w_kills_a_whitespace_delimited_word_and_undoes(editor_keymap):
    ring = mywid.KillRing()
    text = 'alpha foo/bar  tail'
    entry = mywid.MyEdit(edit_text=text, edit_pos=text.index('tail'), ring=ring)
    size = (40,)

    assert entry.keypress(size, 'ctrl w') is None
    assert entry.edit_text == 'alpha tail'
    assert entry.edit_pos == len('alpha ')
    entry.keypress(size, 'ctrl z')
    assert entry.edit_text == text
    assert entry.edit_pos == text.index('tail')
    entry.keypress(size, 'ctrl r')
    assert entry.edit_text == 'alpha tail'

    other = mywid.MyEdit(ring=ring)
    other.keypress(size, 'ctrl y')
    assert other.edit_text == 'foo/bar  '
    assert entry.edit_text == 'alpha tail'


def test_yank_pop_postchange_observes_final_caret(editor_keymap):
    ring = mywid.KillRing()
    ring.kill('long ')
    ring.kill('a ')
    entry = mywid.MyEdit(edit_text='one three', edit_pos=4, ring=ring)
    size = (40,)
    entry.keypress(size, 'ctrl y')
    assert entry.edit_text == 'one a three'

    changes = []

    def record_change(widget, old_text):
        changes.append((widget.edit_text, widget.edit_pos))

    urwid.connect_signal(entry, 'postchange', record_change)
    entry.keypress(size, 'meta y')

    assert changes == [('one long three', len('one long '))]


def test_alt_b_and_f_move_by_words_and_extend_selection(editor_keymap):
    entry = mywid.MyEdit(edit_text='one two three')
    size = (40,)
    for pos in (8, 4, 0, 0):
        assert entry.keypress(size, 'meta b') is None
        assert entry.edit_pos == pos
    assert entry.keypress(size, 'meta f') is None
    assert entry.edit_pos == 3
    assert entry.keypress(size, 'shift meta f') is None
    assert entry.highlight == (3, 7)
    assert entry.edit_text == 'one two three'


@pytest.mark.parametrize(('clicks', 'times', 'selected'), [
    ((5, 5), (0, 0.2), 'cafe\u0301_two'),
    ((5, 5), (0, 0.5), ''),
    ((5, 6), (0, 0.2), ''),
    ((3, 3), (0, 0.2), ''),  # Whitespace
])
def test_editor_double_click_uses_two_clicks_at_the_same_location(monkeypatch, clicks, times, selected):
    now = 0
    monkeypatch.setattr(mywid, 'monotonic', lambda: now)
    entry = mywid.MyEdit(edit_text='one cafe\u0301_two three')
    for col, now in zip(clicks, times):
        assert entry.mouse_event((40,), 'mouse press', 1, col, 0, True)
        assert entry.mouse_event((40,), 'mouse release', 1, col, 0, True)
    assert entry.selected_text == selected
    if selected:
        entry.keypress((40,), 'X')
        assert entry.edit_text == 'one X three'
        assert entry.undo()
        assert entry.edit_text == 'one cafe\u0301_two three'


@pytest.mark.parametrize('release_button', [urwid.MouseButton.LEFT, urwid.MouseButton.UNKNOWN])
@pytest.mark.parametrize(('drag_col', 'drag_row', 'selected'), [
    (1, 0, 'alpha bravo'),
    (1, 1, 'bravo\ncharlie'),
])
def test_editor_double_click_selects_on_press_and_drags_by_word(monkeypatch, drag_col, drag_row,
                                                              selected, release_button):
    now = 0
    monkeypatch.setattr(mywid, 'monotonic', lambda: now)
    entry = mywid.MyEdit(edit_text='alpha bravo\ncharlie delta', multiline=True)
    size = (40,)
    assert entry.mouse_event(size, 'mouse press', 1, 7, 0, True)
    assert entry.mouse_event(size, 'mouse release', 1, 7, 0, True)
    assert entry.highlight is None
    now = 0.2
    assert entry.mouse_event(size, 'mouse press', 1, 7, 0, True)
    assert entry.selected_text == 'bravo'
    assert not entry.mouse_event(size, 'mouse release', urwid.MouseButton.RIGHT, 7, 0, True)
    assert entry.mouse_event(size, 'mouse drag', 1, drag_col, drag_row, True)
    assert entry._drag_range() == (entry.edit_text.index(selected),
                                   entry.edit_text.index(selected) + len(selected))
    # Holding the second press past the double-click interval must not cancel the drag.
    now = 1
    assert entry.mouse_event(size, 'mouse release', release_button, drag_col, drag_row, True)
    assert entry.selected_text == selected


def test_editor_undo_restores_a_recently_typed_word_after_replacement(monkeypatch):
    monkeypatch.setattr(mywid, 'monotonic', lambda: 0)
    entry = mywid.MyEdit()
    for key in 'draft':
        entry.keypress((40,), key)
    for event in ('mouse press', 'mouse release') * 2:
        entry.mouse_event((40,), event, 1, 2, 0, True)
    assert entry.selected_text == 'draft'
    entry.keypress((40,), 'X')
    assert entry.edit_text == 'X'
    assert entry.undo()
    assert entry.edit_text == 'draft'


def test_editor_undo_separates_character_drag_replacement_from_typing():
    entry = mywid.MyEdit()
    size = (40,)
    for key in 'draft':
        entry.keypress(size, key)

    assert entry.mouse_event(size, 'mouse press', 1, 2, 0, True)
    assert entry.mouse_event(size, 'mouse drag', 1, 5, 0, True)
    assert entry.mouse_event(size, 'mouse release', 1, 5, 0, True)
    assert entry.selected_text == 'aft'
    entry.keypress(size, 'X')
    assert entry.edit_text == 'drX'
    assert entry.undo()
    assert entry.edit_text == 'draft'
    assert entry.undo()
    assert entry.edit_text == ''


def test_editor_handles_an_explicit_double_click_but_does_not_select_a_caption():
    entry = mywid.MyEdit('Label: ', 'alpha beta')
    assert entry.mouse_event((40,), 'double mouse press', 1, 1, 0, True)
    assert entry.highlight is None
    assert entry.mouse_event((40,), 'double mouse press', 1, 9, 0, True)
    assert entry.selected_text == 'alpha'


class TestGrowingEditBoxSizing:
    def test_min_height_floor(self):
        app = FakeApp(cols=100, rows=40)
        edit = make_edit('')
        box = mywid.GrowingEditBox(app, edit, min_height=5)
        assert box.rows((60,), focus=True) == 5

    def test_grows_with_content_up_to_cap(self):
        app = FakeApp(cols=100, rows=40)
        edit = make_edit('\n'.join('line %d' % i for i in range(50)))
        box = mywid.GrowingEditBox(app, edit, min_height=5)
        # Capped at screen_rows - GROWING_EDIT_RESERVED_ROWS.
        expected_max = max(5, 40 - mywid.GROWING_EDIT_RESERVED_ROWS)
        assert box.rows((60,), focus=True) == expected_max

    def test_floors_to_min_height_on_tiny_screen(self):
        app = FakeApp(cols=100, rows=10)
        edit = make_edit('\n'.join('line %d' % i for i in range(50)))
        box = mywid.GrowingEditBox(app, edit, min_height=5)
        assert box.rows((60,), focus=True) == 5


def test_growing_edit_box_scrolls_when_caret_can_stay_visible():
    edit = make_edit('\n'.join(f'line {n}' for n in range(20)))
    edit.edit_pos = len('line 0')
    box = mywid.GrowingEditBox(FakeApp(rows=13), edit)
    size = (60,)
    before = box.render(size, focus=True)
    assert before.decoded_text[0].startswith('Message:')

    assert box.mouse_event(size, 'mouse press', urwid.MouseButton.WHEEL_DOWN, *before.cursor, True)
    after = box.render(size, focus=True)
    assert after.decoded_text[0].startswith('line 0')
    assert edit.edit_pos == len('line 0')


def test_growing_edit_box_gutter_displays_position_without_handling_track_gestures():
    edit = make_edit('\n'.join(f'line {n:02}' for n in range(20)))
    box = mywid.GrowingEditBox(FakeApp(rows=13), edit)
    size = (60,)
    edit.edit_pos = 0
    box.render(size, focus=True)
    edit.edit_pos = len(edit.edit_text)
    before = box.render(size, focus=True)
    assert 'line 19' in before.decoded_text[-1]
    assert before.decoded_text[-1][-1] == urwid.ScrollBar.Symbols.FULL_BLOCK

    for event, row in [('mouse press', 0), ('mouse drag', 1), ('mouse release', 1)]:
        assert not box.mouse_event(size, event, 1, size[0] - 1, row, True)
    after = box.render(size, focus=True)
    assert after.decoded_text == before.decoded_text
    assert after.cursor == before.cursor
    assert edit.edit_pos == len(edit.edit_text)


class TestGrowingEditBoxPreview:
    def test_no_md_always_shows_edit_widget(self):
        app = FakeApp()
        edit = make_edit('hello')
        box = mywid.GrowingEditBox(app, edit)
        box.rows((60,), focus=False)
        assert box._w is box._edit_attrmap

    def test_unfocused_shows_rendered_preview(self):
        app = FakeApp()
        edit = make_edit('hello world')
        stub = StubRenderer()
        box = mywid.GrowingEditBox(app, edit, md=stub)

        box.rows((60,), focus=False)
        assert box._w is box._preview_attrmap
        assert stub.calls == 1

        box.rows((60,), focus=True)
        assert box._w is box._edit_attrmap

        box.rows((60,), focus=False)
        assert box._w is box._preview_attrmap
        assert stub.calls == 1

    def test_reuses_preview_across_layout_passes(self, monkeypatch):
        stub = StubRenderer()
        box = mywid.GrowingEditBox(FakeApp(), make_edit('hello world'), md=stub)
        set_text = Mock(wraps=box.preview_widget.set_text)
        monkeypatch.setattr(box.preview_widget, 'set_text', set_text)

        for size in ((60,), (25,), (60,)):
            box.rows(size, focus=False)
            canvas = box.render(size, focus=False)
            assert canvas.decoded_text[1].rstrip() == 'PREVIEW: hello world'

        assert stub.calls == 1
        set_text.assert_called_once()

    def test_refreshes_preview_when_text_or_caption_changes(self):
        edit = make_edit('hello')
        stub = StubRenderer()
        box = mywid.GrowingEditBox(FakeApp(), edit, md=stub)
        size = (60,)
        box.rows(size, focus=False)
        assert box.preview_widget.get_text()[0] == 'Message: \nPREVIEW: hello'

        edit.set_edit_text('updated')
        box.rows(size, focus=False)
        assert box.preview_widget.get_text()[0] == 'Message: \nPREVIEW: updated'
        assert stub.calls == 2

        edit.set_caption('Draft: \n')
        box.rows(size, focus=False)
        assert box.preview_widget.get_text()[0] == 'Draft: \nPREVIEW: updated'
        assert stub.calls == 3

    def test_attr_and_focus_attr_override(self):
        app = FakeApp()
        edit = make_edit('hello')
        box = mywid.GrowingEditBox(app, edit, attr='draft-comment',
                                   focus_attr='draft-comment')
        assert box._edit_attrmap.get_attr_map() == {None: 'draft-comment'}


class TestGrowingEditBoxMarkdownLinks:
    """Regression test: the preview widget must be able to display
    markdown links (rendered as mywid.Link objects) without raising.
    A plain urwid.Text cannot hold a Link object in its markup."""

    def test_markdown_link_in_preview_does_not_raise(self):
        app = FakeApp()
        renderer = markdown.Renderer(app)
        edit = make_edit('See [the docs](https://example.com) for details')
        box = mywid.GrowingEditBox(app, edit, md=renderer)

        box.rows((60,), focus=False)

        flattened = box.preview_widget.get_text()[0]
        assert 'the docs' in flattened
        assert isinstance(box.preview_widget, mywid.HyperText)


class FakeRowsWidget(urwid.Text):
    """A minimal flow widget whose row count depends on width, like a
    wrapping text box: narrower widths need more rows."""

    def __init__(self, base_cols, base_rows):
        super().__init__('x')
        self.base_cols = base_cols
        self.base_rows = base_rows

    def rows(self, size, focus=False):
        (maxcol,) = size
        return max(1, (self.base_cols * self.base_rows + maxcol - 1) // maxcol)

    def render(self, size, focus=False):
        (maxcol,) = size
        return urwid.SolidCanvas(' ', maxcol, self.rows(size, focus))


class TestOverlayPackHeightSizing:
    """Regression coverage for a crash ('top canvas of overlay not the
    size expected') seen when opening the review dialog with a long
    draft message: urwid.Overlay used to measure a 'pack' height-type
    widget's needed rows using the full screen width, not the
    narrower width a relative (or min_width-clamped) overlay actually
    renders at, so width-sensitive content (e.g. a wrapping/growing
    text box) could be measured and rendered at different heights.

    This was Urwid issue #471, fixed in 4.0.13 by PR #1250.
    Keep these tests to catch regressions in packed overlay sizing.
    """

    def test_does_not_crash(self):
        for screen_cols, screen_rows in (
            (160, 45), (180, 48), (199, 50), (220, 55),
        ):
            widget = FakeRowsWidget(base_cols=158, base_rows=20)
            pile = urwid.Pile([widget])
            dialog = urwid.LineBox(pile, 'Review')
            width = ('relative', 60)
            background = urwid.SolidFill(' ')
            overlay = urwid.Overlay(dialog, background, 'center', width,
                                    'middle', 'pack', min_width=60)

            size = (screen_cols, screen_rows)
            # Render twice, as urwid's main loop may redraw an
            # unchanged screen more than once (e.g. from its idle
            # callback).
            canvas1 = overlay.render(size, focus=True)
            canvas2 = overlay.render(size, focus=True)
            assert canvas1.rows() == screen_rows
            assert canvas2.rows() == screen_rows

    def test_adapts_to_growing_content(self):
        """'pack' height is re-measured on every render, so it must
        keep working as content grows interactively (not just at the
        moment the dialog is first shown)."""
        widget = FakeRowsWidget(base_cols=50, base_rows=3)
        pile = urwid.Pile([widget])
        dialog = urwid.LineBox(pile, 'Review')
        width = ('relative', 60)
        background = urwid.SolidFill(' ')
        overlay = urwid.Overlay(dialog, background, 'center', width,
                                'middle', 'pack', min_width=60)
        size = (160, 45)

        canvas1 = overlay.render(size, focus=True)
        assert canvas1.rows() == 45

        # Simulate the content growing substantially (e.g. a user
        # pasting a long comment into a GrowingEditBox).
        widget.base_rows = 20
        canvas2 = overlay.render(size, focus=True)
        assert canvas2.rows() == 45
