# Copyright 2014 OpenStack Foundation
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
from time import monotonic

import urwid
from urwid.str_util import is_wide_char, move_next_char, move_prev_char
from urwid.text_layout import LayoutSegment, calc_coords

from hubtty import keymap

GLOBAL_HELP = (
    (keymap.HELP,
     "Display help"),
    (keymap.PREV_SCREEN,
     "Back to previous screen"),
    (keymap.TOP_SCREEN,
     "Back to repository list"),
    (keymap.QUIT,
     "Quit Hubtty"),
    (keymap.PR_SEARCH,
     "Search for pull requests"),
    (keymap.LIST_HELD,
     "List held pull requests"),
    (keymap.SYNC_TASKS,
     "Show sync task queue"),
    (keymap.UNDO,
     "Undo last edit (editing)"),
    (keymap.REDO,
     "Redo last edit (editing)"),
    (keymap.KILL,
     "Kill to end of line (editing)"),
    (keymap.YANK,
     "Yank from kill ring (editing)"),
    (keymap.YANK_POP,
     "Replace previous yank from kill ring (editing)"),
    (keymap.DELETE_SPACE_WORD_LEFT,
     "Kill the preceding whitespace-delimited word (editing)"),
    (keymap.WORD_LEFT,
     "Move backward one word (editing)"),
    (keymap.WORD_RIGHT,
     "Move forward one word (editing)"),
    )

NAVIGATION_TARGET = 'hubtty navigation'


class IndexedListWalker(urwid.SimpleFocusListWalker):
    # The scrollbar can locate rows without walking the body.
    def position_index(self, position):
        return position

    def position_at_index(self, index):
        return index if 0 <= index < len(self) else None


class ActivityScrollBar(urwid.ScrollBar):
    """Keep a fixed gutter and show the thumb briefly after the viewport moves."""

    def __init__(self, widget, app=None, *, scroll_by_focus=True):
        super().__init__(widget, visible=True, delegate_selectable=True,
                         scroll_by_focus=scroll_by_focus and isinstance(widget, urwid.ListBox))
        self.app = app
        self._last_view = None
        self._hide_alarm = None
        self._show_thumb = False

    def content_size(self, size):
        return (max(0, size[0] - self.scrollbar_width), *size[1:])

    def _hide_thumb(self, loop, data):
        self._hide_alarm = None
        self._show_thumb = False
        self._invalidate()

    def _show_for_movement(self):
        self._show_thumb = True
        loop = getattr(self.app, 'loop', None)
        if loop is not None:
            if self._hide_alarm is not None:
                loop.remove_alarm(self._hide_alarm)
            self._hide_alarm = loop.set_alarm_in(1, self._hide_thumb)

    def _view_position(self, size, focus):
        widget = self.original_widget
        if isinstance(widget, urwid.ListBox):
            middle, top, bottom = widget.calculate_visible(size, focus)
            if middle is None:
                return None, False
            # Include how much of a tall first item is clipped. Compare widgets,
            # not indexes, so inserting rows above the viewport is not a scroll.
            first = top.fill[-1].widget if top.fill else middle.focus_widget
            overflows = bool(top.trim or bottom.trim) or len(widget.ends_visible(size, focus)) < 2
            return (first, top.trim), overflows
        overflows = widget.rows_max(size, focus) > size[1]
        return (widget.get_scrollpos(size, focus) if overflows else 0), overflows

    def render(self, size, focus=False):
        canvas = super().render(size, focus)
        if len(size) == 2 and min(size) > 0:
            position, overflows = self._view_position(self.content_size(size), focus)
            previous_size, previous_pos = self._last_view or (None, None)
            self._last_view = (size, position)
            if overflows:
                if previous_pos is not None and size == previous_size and position != previous_pos:
                    self._show_for_movement()
                if self._show_thumb:
                    return canvas
        else:
            self._last_view = None
        if canvas.cols():
            canvas = urwid.CompositeCanvas(canvas)
            canvas.pad_trim_left_right(0, -self.scrollbar_width)
            canvas.pad_trim_left_right(0, self.scrollbar_width)
        return canvas

    def mouse_event(self, size, event, button, col, row, focus):
        # The gutter stays interactive while the thumb is hidden, but only if it can scroll.
        content_size = self.content_size(size)
        if (col >= content_size[0] and button == urwid.MouseButton.LEFT
                and urwid.util.is_mouse_press(event)
                and (len(size) == 1 or not self._view_position(content_size, focus)[1])):
            return False
        return super().mouse_event(size, event, button, col, row, focus)


class ListBoxPile(urwid.Pile):
    """Place fixed headers above a ListBox that fills the remaining rows."""

    def listbox_size(self, size, focus):
        list_size = self.get_rows_sizes(size, focus)[2][-1]
        viewport, _ = self.contents[-1]
        return viewport.content_size(list_size) if isinstance(viewport, ActivityScrollBar) else list_size

    def mouse_event(self, size, event, button, col, row, focus):
        if urwid.util.is_mouse_press(event) and button in (urwid.MouseButton.WHEEL_UP, urwid.MouseButton.WHEEL_DOWN):
            list_size = self.get_rows_sizes(size, focus)[2][-1]
            if row < size[1] - list_size[1]:
                if not list_size[1]:
                    return False
                listbox, _ = self.contents[-1]
                return listbox.mouse_event(list_size, event, button, col, 0, focus)
        return super().mouse_event(size, event, button, col, row, focus)


def mark_navigation_target(canvas, row, target, last_row=None):
    # Containers translate the first row without drawing a terminal cursor.
    canvas = urwid.CompositeCanvas(canvas)
    row_delta = 0 if last_row is None else last_row - row
    canvas.coords[NAVIGATION_TARGET] = (0, row, (target, row_delta))
    return canvas


class TextButton(urwid.Button):
    def selectable(self):
        return True

    def __init__(self, text, on_press=None, user_data=None, focus_map='focused'):
        super().__init__('', on_press=on_press, user_data=user_data)
        self.text = SearchableText(text)
        self._w = urwid.AttrMap(self.text, None, focus_map=focus_map)

    def render(self, size, focus=False):
        canvas = super().render(size, focus)
        if focus:
            return mark_navigation_target(canvas, 0, self, canvas.rows() - 1)
        return canvas

class KillRing:
    def __init__(self):
        self.ring = []

    def kill(self, text):
        self.ring.append(text)

    def yank(self, repeat=False):
        if not self.ring:
            return None
        if repeat:
            t = self.ring.pop()
            self.ring.insert(0, t)
        return self.ring[-1]

class MyEdit(urwid.Edit):
    DOUBLE_CLICK_SECONDS = 0.4

    def __init__(self, *args, **kw):
        self.ring = kw.pop('ring', None)
        if not self.ring:
            self.ring = KillRing()
        self.last_yank = None
        self._press_at = None
        self._last_click = None
        self._word_drag = None
        kw.setdefault('undo_limit', 100)
        kw.setdefault('allow_select', True)
        kw.setdefault('select_attr', 'edit-selection')
        super().__init__(*args, kill_buffer=self.ring.ring, **kw)

    def keypress(self, size, key):
        self._press_at = self._last_click = self._word_drag = None
        command = self._command_map[key]
        if command == keymap.YANK:
            self.last_yank = None
            text = self.ring.yank()
            if text:
                start = self.highlight[0] if self.highlight else self.edit_pos
                with self.editing():
                    self.insert_text(text)
                self.last_yank = (start, start + len(text))
            return None
        if command == keymap.YANK_POP:
            if not self.last_yank:
                return None
            text = self.ring.yank(True)
            if text:
                start, end = self.last_yank
                with self.editing():
                    self.set_edit_text(self.edit_text[:start] + text + self.edit_text[end:],
                                       edit_pos=start + len(text))
                self.last_yank = (start, start + len(text))
            return None
        self.last_yank = None
        if command == keymap.KILL:
            text = self.edit_text[self.edit_pos:]
            if text:
                with self.editing():
                    self.edit_text = self.edit_text[:self.edit_pos]
                self.ring.kill(text)
            return None
        unhandled = super().keypress(size, key)
        if command in (keymap.UNDO, keymap.REDO, keymap.DELETE_SPACE_WORD_LEFT,
                       keymap.WORD_LEFT, keymap.WORD_RIGHT):
            # Keep editor shortcuts local even when there is nothing to do.
            return None
        return unhandled

    def mouse_event(self, size, event, button, col, row, focus):
        press = button == urwid.MouseButton.LEFT and urwid.util.is_mouse_press(event)
        if press:
            self.last_yank = self._word_drag = self._press_at = None
            last_click, self._last_click = self._last_click, None
        handled = super().mouse_event(size, event, button, col, row, focus)
        if not handled or not self.allow_select:
            return handled

        location = (size, col, row)
        if press:
            click = (location, self.edit_pos)
            double = event == 'double mouse press' or (
                event == 'mouse press' and last_click is not None and last_click[0] == click
                and monotonic() - last_click[1] <= self.DOUBLE_CLICK_SECONDS
            )
            if double and self._startWordDrag(size[0], col, row):
                return True
            if event == 'mouse press':
                self._press_at = location
        elif event.endswith('mouse release'):
            if self.highlight is not None and self._word_drag is None:
                # End the typing run when Urwid commits the character selection.
                with self.editing():
                    pass
            self._word_drag = None
            if event == 'mouse release' and self._press_at == location and self.highlight is None:
                self._last_click = ((location, self.edit_pos), monotonic())
            self._press_at = None
        elif event.endswith('mouse drag'):
            self._press_at = None
        return handled

    def _startWordDrag(self, maxcol, col, row):
        start_col, start_row = self.position_coords(maxcol, 0)
        if self.mask is not None or (row, col) < (start_row, start_col):
            return False
        bounds = self._wordBounds(self.edit_pos)
        if bounds is None:
            return False
        self._word_drag = bounds
        # Replacing the selection must not join the previous typing run.
        with self.editing():
            self.highlight = bounds
        return True

    def _drag_range(self):
        # Let Urwid manage capture and cleanup, but snap the range to words.
        if self._word_drag is None or self._select_anchor is None:
            return super()._drag_range()
        start, end = self._word_drag
        pos = self.edit_pos
        if pos < start:
            bounds = self._wordBounds(pos)
            start = bounds[0] if bounds else pos
        elif pos >= end:
            bounds = self._wordBounds(pos)
            end = bounds[1] if bounds else pos
        return start, end

    def _wordBounds(self, pos):
        text = self.edit_text
        start = end = pos

        def is_word(pos):
            return text[pos:pos + 1].isalnum() or text[pos:pos + 1] in ('_', b'_')

        if start >= len(text) or not is_word(start):
            return
        while start:
            prev = move_prev_char(text, 0, start)
            if not is_word(prev):
                break
            start = prev
        while end < len(text) and is_word(end):
            end = move_next_char(text, end, len(text))
        return start, end

EDIT_FIELD_ATTR = 'edit-field'
FOCUSED_EDIT_FIELD_ATTR = 'focused-edit-field'

def highlightEdit(widget):
    """Wrap an editable text widget with an AttrMap so it is visually
    distinguishable from surrounding static text (used for MyEdit
    instances embedded in dialogs)."""
    return urwid.AttrMap(widget, EDIT_FIELD_ATTR,
                         focus_map=FOCUSED_EDIT_FIELD_ATTR)

# Number of terminal rows reserved for a dialog's chrome (title,
# other fields, divider, buttons, popup border) when computing how
# tall a GrowingEditBox is allowed to grow.  This is an approximation
# shared by all dialogs that use GrowingEditBox; it only needs to be
# roughly right since the box still scrolls internally past its cap.
GROWING_EDIT_RESERVED_ROWS = 12


class _EditListBox(urwid.ListBox):
    def mouse_event(self, size, event, button, col, row, focus):
        if (focus and urwid.util.is_mouse_press(event)
                and button in (urwid.MouseButton.WHEEL_UP, urwid.MouseButton.WHEEL_DOWN)):
            # Urwid's wheel fallback can report success even when the caret
            # pins this single-widget viewport. Let the parent scroll instead.
            before = self.get_scrollpos(size, focus)
            return (super().mouse_event(size, event, button, col, row, focus)
                    and self.get_scrollpos(size, focus) != before)
        return super().mouse_event(size, event, button, col, row, focus)


class GrowingEditBox(urwid.WidgetWrap):
    """Wrap a (typically multiline) editable text widget so it grows
    to fit its content, up to a limit based on the terminal's current
    size, scrolling internally if the text overflows that limit, and
    is highlighted as an editable field.

    This keeps short messages compact (sized with 'pack') while still
    preventing a large paste from growing the dialog past a sane
    fraction of the screen.

    If *md* (an object with a ``render(text)`` method returning urwid
    text markup, e.g. a ``markdown.Renderer``) is given, the box shows
    a live markdown-rendered, syntax-highlighted preview of the text
    instead of the raw editable widget whenever it does not have
    keyboard focus, switching back to raw editable text as soon as it
    regains focus. The switch is driven entirely by the ``focus`` flag
    urwid already passes to ``rows()``/``render()``, so no extra event
    wiring is needed. If the wrapped widget has a caption (e.g. a
    "Message: " label), the caption is kept in front of the rendered
    preview so it does not disappear while the box is unfocused.

    *attr*/*focus_attr* override the default unfocused/focused
    highlight styles (e.g. so diff inline comments can keep their own
    permanent 'draft-comment' tint instead of the focus-only default).
    """
    def __init__(self, app, widget, md=None, min_height=5,
                attr=EDIT_FIELD_ATTR, focus_attr=FOCUSED_EDIT_FIELD_ATTR):
        self.app = app
        self.edit_widget = widget
        self.md = md
        self.min_height = min_height
        # A track gesture cannot scroll the focused editor past its caret.
        self.box_adapter = urwid.BoxAdapter(
            ActivityScrollBar(_EditListBox([widget], wheel='view'), app, scroll_by_focus=False),
            min_height)
        self._edit_attrmap = urwid.AttrMap(self.box_adapter, attr,
                                           focus_map=focus_attr)
        if md is not None:
            self._preview_key = None
            self.preview_widget = HyperText('')
            self.preview_adapter = urwid.BoxAdapter(
                ActivityScrollBar(urwid.ListBox([self.preview_widget], wheel='view'), app), min_height)
            self._preview_attrmap = urwid.AttrMap(self.preview_adapter, attr)
        else:
            self.preview_widget = None
        super().__init__(self._edit_attrmap)

    def _activeContent(self, focus):
        """Return (box_adapter, content_widget, attrmap) for *focus*.

        While focused (or when no markdown renderer was given), the
        raw editable widget is active. Otherwise, the markdown preview
        is active and refreshed only when its text or caption changes.
        """
        if self.md is not None and not focus:
            text, caption = self.edit_widget.edit_text, self.edit_widget.caption
            preview_key = (text, caption)
            if preview_key != self._preview_key:
                rendered = self.md.render(text)
                if caption:
                    rendered = [caption] + rendered
                self.preview_widget.set_text(rendered)
                self._preview_key = preview_key
            return (self.preview_adapter, self.preview_widget,
                    self._preview_attrmap)
        return self.box_adapter, self.edit_widget, self._edit_attrmap

    def _updateHeight(self, maxcol, focus=False):
        box_adapter, content_widget, attrmap = self._activeContent(focus)
        natural = content_widget.rows(box_adapter.original_widget.content_size((maxcol,)), focus)
        screen_rows = self.app.loop.screen.get_cols_rows()[1]
        max_height = max(self.min_height, screen_rows - GROWING_EDIT_RESERVED_ROWS)
        height = min(max(natural, self.min_height), max_height)
        box_adapter.height = height
        self._w = attrmap
        return height

    def rows(self, size, focus=False):
        (maxcol,) = size
        return self._updateHeight(maxcol, focus)

    def render(self, size, focus=False):
        (maxcol,) = size
        self._updateHeight(maxcol, focus)
        return super().render(size, focus)

class LineBoxTitlePropertyMixin:

    @property
    def title(self):
        return self._w.title_widget.text.strip()

    @title.setter
    def title(self, text):
        return self._w.set_title(text)

class SystemMessage(urwid.WidgetWrap, LineBoxTitlePropertyMixin):
    def __init__(self, message):
        w = urwid.Filler(urwid.Text(message, align='center'))
        super().__init__(urwid.LineBox(w, 'System Message'))

class ButtonDialog(urwid.WidgetWrap, LineBoxTitlePropertyMixin):
    def __init__(self, title, message, entry_prompt=None,
                 entry_text='', buttons=[], ring=None):
        button_widgets = []
        for button in buttons:
            button_widgets.append(('pack', button))
        button_columns = urwid.Columns(button_widgets, dividechars=2)
        rows = []
        rows.append(urwid.Text(message))
        if entry_prompt:
            self.entry = MyEdit(entry_prompt, edit_text=entry_text, ring=ring)
            rows.append(highlightEdit(self.entry))
        else:
            self.entry = None
        rows.append(urwid.Divider())
        rows.append(button_columns)
        self.listbox = urwid.ListBox(rows, wheel='view')
        self.viewport = ActivityScrollBar(self.listbox)
        super().__init__(urwid.LineBox(self.viewport, title))

    def mouse_event(self, size, event, button, col, row, focus):
        if urwid.util.is_mouse_press(event) and button in (urwid.MouseButton.WHEEL_UP, urwid.MouseButton.WHEEL_DOWN):
            # The LineBox border occupies one cell on each side of the list.
            cols, rows = size[0] - 2, size[1] - 2
            if cols < 1 or rows < 1:
                return False
            return self.viewport.mouse_event((cols, rows), event, button,
                                            min(max(col - 1, 0), cols - 1),
                                            min(max(row - 1, 0), rows - 1), focus)
        return super().mouse_event(size, event, button, col, row, focus)

class LineEditDialog(ButtonDialog):
    signals = ['save', 'cancel']
    def __init__(self, app, title, message, entry_prompt=None,
                 entry_text='', ring=None):
        self.app = app
        save_button = urwid.Button('Save')
        cancel_button = urwid.Button('Cancel')
        urwid.connect_signal(save_button, 'click',
                             lambda button:self._emit('save'))
        urwid.connect_signal(cancel_button, 'click',
                             lambda button:self._emit('cancel'))
        super().__init__(title, message, entry_prompt,
                                             entry_text,
                                             buttons=[save_button,
                                                      cancel_button],
                                             ring=ring)

    def keypress(self, size, key):
        if not self.app.input_buffer:
            key = super().keypress(size, key)
        keys = self.app.input_buffer + [key]
        commands = self.app.config.keymap.getCommands(keys)
        if keymap.ACTIVATE in commands:
            self._emit('save')
            return None
        return key

class MessageDialog(ButtonDialog):
    signals = ['close']
    def __init__(self, title, message):
        ok_button = urwid.Button('OK')
        urwid.connect_signal(ok_button, 'click',
                             lambda button:self._emit('close'))
        super().__init__(title, message, buttons=[ok_button])

class YesNoDialog(ButtonDialog):
    signals = ['yes', 'no']
    def __init__(self, title, message):
        yes_button = urwid.Button('Yes')
        no_button = urwid.Button('No')
        urwid.connect_signal(yes_button, 'click',
                             lambda button:self._emit('yes'))
        urwid.connect_signal(no_button, 'click',
                             lambda button:self._emit('no'))
        super().__init__(title, message, buttons=[yes_button,
                                                                   no_button])
    def keypress(self, size, key):
        r = super().keypress(size, key)
        if r in ('Y', 'y'):
            self._emit('yes')
            return None
        if r in ('N', 'n'):
            self._emit('no')
            return None
        return r

SEARCH_TARGET = 'hubtty search target'
SEARCH_RESULT = 'search-result'
CURRENT_SEARCH_RESULT = 'current-search-result'


def compileSearchPattern(query, mode):
    if not query:
        return None
    ignore_case = mode == 'insensitive' or (mode == 'smartcase' and not any(c.isupper() for c in query))
    return re.compile(re.escape(query), re.IGNORECASE if ignore_case else 0)


class SearchableText(urwid.Text):
    _search_style = None
    _mark_search_layout = False

    def set_text(self, markup):
        super().set_text(markup)
        self._base_attrs = self._attrib
        previous = self._search_style
        self._search_style = None
        self.search_spans = []
        if previous is not None and previous[0]:
            self.search(*previous)

    @property
    def search_offsets(self):
        return [start for start, _ in self.search_spans]

    def search(self, pattern, attribute, current_offset=None):
        if self._search_style == (pattern, attribute, current_offset):
            return bool(self.search_spans)
        self._search_style = (pattern, attribute, current_offset)
        self.search_spans = []
        ranges = []
        current = None
        if pattern is not None and isinstance(self._text, str):
            match = pattern.search(self._text)
            while match is not None:
                start, end = match.span()
                self.search_spans.append((start, end))
                if start == current_offset:
                    current = (start, end)
                # Keep overlapping matches as separate targets but paint their union.
                if ranges and start <= ranges[-1][1]:
                    ranges[-1] = (ranges[-1][0], end)
                else:
                    ranges.append((start, end))
                match = pattern.search(self._text, start + 1)

        attrs = self._base_attrs
        if ranges:
            attrs = []
            original = iter(self._base_attrs)
            pos = run_end = 0
            style = None

            def advance(end, highlight=None):
                nonlocal pos, run_end, style
                while pos < end:
                    if pos == run_end:
                        style, length = next(original, (None, len(self._text) - pos))
                        run_end += length
                    stop = min(end, run_end)
                    if stop > pos:
                        urwid.util.rle_append_modify(attrs, (style if highlight is None else highlight, stop - pos))
                    pos = stop

            for start, end in ranges:
                advance(start)
                if current is not None and start <= current[0] < end:
                    advance(current[0], attribute)
                    advance(current[1], CURRENT_SEARCH_RESULT)
                advance(end, attribute)
            advance(len(self._text))
        if self._attrib != attrs:
            self._attrib = attrs
            self._invalidate()
        return bool(self.search_spans)

    def markSearchLayout(self, enabled):
        self._mark_search_layout = enabled
        self._invalidate()

    def render(self, size, focus=False):
        canvas = super().render(size, focus)
        if self._mark_search_layout and canvas.cols() and canvas.rows():
            layout = self.get_line_translation(canvas.cols())
            # Parent canvases translate the layout origin without moving the terminal cursor.
            canvas = urwid.CompositeCanvas(canvas)
            canvas.coords[SEARCH_TARGET, self] = (0, 0, (canvas.cols(), layout))
        return canvas

class Searchable:
    def searchInit(self):
        self.search = None
        self.search_query = ''
        self.search_pattern = None
        self.results = []
        self.last_search_result = None
        self.search_result_index = None

    def searchValidChar(self, ch):
        return is_wide_char(ch, 0) or (len(ch) == 1 and ord(ch) >= 32)

    def searchKeypress(self, size, key):
        if key == 'esc' and (self.search is not None or self.search_pattern is not None):
            self.search = None
            self.interactiveSearch('')
            self.app.clearInputBuffer()
            return True
        # Leave the search active when this key undoes an edit or suspends the app.
        if self.search is not None and key != self.app.suspend_fallback_key:
            if self.searchValidChar(key) or key == 'backspace':
                if key == 'backspace':
                    self.search = self.search[:-1]
                else:
                    self.search += key
                self.interactiveSearch(self.search)
                return True
            else:
                commands = self.app.config.keymap.getCommands([key])
                if self.handleSearchCommands(commands, size):
                    return True
                self.search = None
                self.app.status.update(title=self.searchTitle())
                if key == 'enter':
                    return True
        return False

    def handleSearchCommands(self, commands, size):
        if keymap.INTERACTIVE_SEARCH in commands:
            if self.search is None:
                self.searchStart()
            else:
                self.moveSearchResult(size, 1)
            return True
        if self.search_pattern is None:
            return False
        if keymap.NEXT_SEARCH_RESULT in commands:
            self.moveSearchResult(size, 1)
            return True
        if keymap.PREV_SEARCH_RESULT in commands:
            self.moveSearchResult(size, -1)
            return True
        return False

    def searchStart(self):
        self.search = ''
        if self.search_pattern is not None:
            self.interactiveSearch('')
        else:
            self.app.status.update(title=self.searchTitle())

    def searchTitle(self):
        if not self.search_query:
            return self.title if self.search is None else 'Search: '
        count = len(self.results)
        if self.search_result_index is not None:
            status = f'{self.search_result_index + 1} of {count}'
        elif count:
            status = '1 match' if count == 1 else f'{count} matches'
        else:
            status = 'No matches'
        return f'Search: {self.search_query} · {status}'

    def interactiveSearch(self, search):
        self.setCurrentSearchResult(None)
        self.search_query = search
        self.search_pattern = compileSearchPattern(search, self.app.config.search_case)
        self.refreshSearch()

    def highlightSearchResult(self, row, current):
        return row.search(self.search_pattern, CURRENT_SEARCH_RESULT if current else SEARCH_RESULT)

    def setCurrentSearchResult(self, result):
        previous = self.last_search_result
        if previous == result:
            return
        self.last_search_result = result
        if previous is not None:
            self.highlightSearchResult(previous, False)
        if result is not None:
            self.highlightSearchResult(result, True)

    def findSearchResults(self):
        return [i for i, row in enumerate(self.listbox.body)
                if hasattr(row, 'search') and self.highlightSearchResult(row, row is self.last_search_result)]

    def refreshSearch(self, update_status=True):
        self.results = self.findSearchResults()
        self.search_result_index = None
        if self.last_search_result is not None:
            self.search_result_index = next((i for i, result in enumerate(self.results)
                                             if self.searchResultKey(result) == self.last_search_result), None)
        if update_status:
            self.app.status.update(title=self.searchTitle())

    def searchResultKey(self, result):
        return self.listbox.body[result]

    def focusSearchResult(self, size, result):
        self.listbox.set_focus(result)

    def searchResultPosition(self, result):
        return result

    def firstSearchResultAtPosition(self, position, direction):
        indexes = range(len(self.results))
        if direction < 0:
            indexes = reversed(indexes)
        for index in indexes:
            if direction * (self.searchResultPosition(self.results[index]) - position) >= 0:
                return index
        return 0 if direction > 0 else len(self.results) - 1

    def firstSearchResultIndex(self, size, direction):
        return self.firstSearchResultAtPosition(self.listbox.focus_position, direction)

    def ensureSearchResults(self):
        self.refreshSearch(update_status=False)

    def moveSearchResult(self, size, direction):
        if self.search_pattern is None:
            return
        self.ensureSearchResults()
        if self.results:
            if self.search_result_index is None:
                index = self.firstSearchResultIndex(size, direction)
            else:
                index = (self.search_result_index + direction) % len(self.results)
            dest = self.results[index]
            self.setCurrentSearchResult(self.searchResultKey(dest))
            self.search_result_index = index
            self.focusSearchResult(size, dest)
        self.app.status.update(title=self.searchTitle())

class HyperText(SearchableText):
    def selectable(self):
        return bool(self.selectable_items)

    def sizing(self):
        """Explicit declare flow sizing due to the custom pack method.

        Normal Text can be rendered as FIXED.
        """
        return frozenset((urwid.FLOW,))

    def __init__(self, markup, align=urwid.LEFT, wrap=urwid.SPACE, layout=None,
                 *, link_attr_map=None):
        self._link_attr_map = link_attr_map or {}
        self._mouse_press_item = None
        self.selectable_items = []
        self.focused_index = None
        self.last_focused_index = 0
        super().__init__(markup, align, wrap, layout)

    def focusFirstItem(self):
        if len(self.selectable_items) == 0:
            return False
        self.focusItem(0)
        return True

    def focusLastItem(self):
        if len(self.selectable_items) == 0:
            return False
        self.focusItem(len(self.selectable_items)-1)
        return True

    def _move_link_focus(self, direction):
        if not self.selectable_items:
            return False
        if self.focused_index is None:
            item = min(self.last_focused_index, len(self.selectable_items) - 1)
        else:
            item = self.focused_index + direction
            if not 0 <= item < len(self.selectable_items):
                return False
        self.focusItem(item)
        return True

    def focusItem(self, item):
        if self.focused_index is not None:
            self.last_focused_index = self.focused_index
        self.focused_index = item
        self.set_text(self._markup)
        self._invalidate()

    def select(self):
        if self.focused_index is not None:
            self.selectable_items[self.focused_index][0].select()

    def keypress(self, size, key):
        command = self._command_map[key]
        if command in (urwid.CURSOR_UP, urwid.CURSOR_DOWN):
            direction = -1 if command == urwid.CURSOR_UP else 1
            if self._move_link_focus(direction):
                return None
        elif command == urwid.ACTIVATE:
            self.select()
            return None
        return key

    def getPosAtCoords(self, maxcol, col, row):
        trans = self.get_line_translation(maxcol)
        colpos = 0
        line = None
        try:
            line = trans[row]
        except IndexError:
            return None
        for t in line:
            if len(t) == 2:
                width, pos = t
                if colpos <= col < colpos + width:
                    return pos
            else:
                width, start, end = t
                if colpos <= col < colpos + width:
                    return start + (col - colpos)
            colpos += width
        return None

    def getItemAtCoords(self, maxcol, col, row):
        pos = self.getPosAtCoords(maxcol, col, row)
        index = 0
        for item, start, end in self.selectable_items:
            if pos is not None and start <= pos <= end:
                return index
            index += 1
        return None

    def mouse_event(self, size, event, button, col, row, focus):
        if ((button not in [0, 1]) or
            (event not in ['mouse press', 'mouse release'])):
            return False
        item = self.getItemAtCoords(size[0], col, row)
        if item is None:
            if self.focused_index is None:
                self.focusFirstItem()
            return False
        if event == 'mouse press':
            self.focusItem(item)
            self._mouse_press_item = item
        if event == 'mouse release':
            if self._mouse_press_item == item:
                self.select()
            self._mouse_press_item = None
        return True

    def processLinks(self, markup, data=None):
        if data is None:
            data = dict(pos=0)
        if isinstance(markup, list):
            return [self.processLinks(i, data) for i in markup]
        if isinstance(markup, tuple):
            return (markup[0], self.processLinks(markup[1], data))
        if isinstance(markup, Link):
            self.selectable_items.append((markup, data['pos'], data['pos']+len(markup.text)))
            data['pos'] += len(markup.text)
            focused = len(self.selectable_items)-1 == self.focused_index
            link_attr = markup.getAttr(focused)
            if link_attr:
                return (self._link_attr_map.get(link_attr, link_attr), markup.text)
            else:
                return markup.text
        data['pos'] += len(markup)
        return markup

    @property
    def markup(self):
        """The original markup passed to :meth:`set_text`."""
        return self._markup

    def set_text(self, markup):
        self._markup = markup
        self.selectable_items = []
        super().set_text(self.processLinks(markup))
        if self.focused_index is not None and self.focused_index >= len(self.selectable_items):
            self.focused_index = None

    def move_cursor_to_coords(self, size, col, row):
        if not self.selectable():
            return False
        if self.focused_index is None:
            if row:
                self.focusLastItem()
            else:
                self.focusFirstItem()
        return True

    def render(self, size, focus=False):
        if not focus and self.focused_index is not None:
            self.focusItem(None)
        canvas = super().render(size, focus)
        if focus and self.focused_index is not None:
            link, start, end = self.selectable_items[self.focused_index]
            layout = self.get_line_translation(size[0])
            visible_rows = []
            for row, line in enumerate(layout):
                for segment in map(LayoutSegment, line):
                    if segment.sc <= 0 or segment.offs is None:
                        continue
                    segment_end = segment.end if segment.end is not None else segment.offs + 1
                    if max(start, segment.offs) < min(end, segment_end):
                        visible_rows.append(row)
                        break
            if visible_rows:
                return mark_navigation_target(canvas, visible_rows[0], link, visible_rows[-1])
            # Keep a position for links that have no rendered label.
            _, row = calc_coords(self.get_text()[0], layout, start)
            return mark_navigation_target(canvas, row, link)
        return canvas

class CollapsibleSection(urwid.WidgetWrap):
    """An expandable/collapsible section widget.

    Shows a clickable summary line with a disclosure triangle
    (▶ collapsed, ▼ expanded). The title's navigation marker lets the
    PR view activate a wrapped summary while any of its rows are visible.
    """
    _focus_map = {
        'collapsible-title': 'focused-collapsible-title',
    }

    def __init__(self, title, body, expanded=False):
        self.title_text = title
        self.body = body
        self._title_widget = TextButton(
            self._make_label(expanded),
            on_press=self.toggle,
            focus_map=self._focus_map)
        self.pile = urwid.Pile([self._title_widget])
        if expanded:
            self.pile.contents.append((self.body, ('pack', None)))
        super().__init__(self.pile)
        self.expanded = expanded

    def _make_label(self, expanded):
        indicator = '▼ ' if expanded else '▶ '
        return ('collapsible-title', indicator + self.title_text)

    def toggle(self, button):
        if self.expanded:
            self.pile.contents.pop()
            self.expanded = False
        else:
            self.pile.contents.append(
                (self.body, ('pack', None)))
            self.expanded = True
        self._title_widget.text.set_text(
            self._make_label(self.expanded))


class Link(urwid.Widget):
    signals = ['selected']

    def __init__(self, text, attr=None, focused_attr=None):
        self.text = text
        self.attr = attr
        self.focused_attr = focused_attr

    def select(self):
        self._emit('selected')

    def getAttr(self, focus):
        if focus:
            return self.focused_attr
        return self.attr
