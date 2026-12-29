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

import urwid
from urwid.str_util import is_wide_char
from urwid.text_layout import LayoutSegment, calc_coords

from hubtty import keymap
from hubtty.view import mouse_scroll_decorator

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
    (keymap.KILL,
     "Kill to end of line (editing)"),
    (keymap.YANK,
     "Yank from kill ring (editing)"),
    (keymap.YANK_POP,
     "Replace previous yank from kill ring (editing)"),
    )

NAVIGATION_TARGET = 'hubtty navigation'


def mark_navigation_target(canvas, row, target, last_row=None):
    # Containers translate the first row without drawing a terminal cursor.
    canvas = urwid.CompositeCanvas(canvas)
    row_delta = 0 if last_row is None else last_row - row
    canvas.coords[NAVIGATION_TARGET] = (0, row, (target, row_delta))
    return canvas


class TextButton(urwid.Button):
    def selectable(self):
        return True

    def __init__(self, text, on_press=None, user_data=None, focus_map='focused', *,
                 show_cursor=False):
        super().__init__('', on_press=on_press, user_data=user_data)
        self.text = urwid.SelectableIcon(text, 0) if show_cursor else urwid.Text(text)
        self._w = urwid.AttrMap(self.text, None, focus_map=focus_map)

    def render(self, size, focus=False):
        canvas = super().render(size, focus)
        if focus:
            return mark_navigation_target(canvas, 0, self, canvas.rows() - 1)
        return canvas

class FixedButton(urwid.Button):
    def sizing(self):
        return frozenset([urwid.FIXED])

    def pack(self, size, focus=False):
        return (len(self.get_label())+4, 1)

class FixedRadioButton(urwid.RadioButton):
    def sizing(self):
        return frozenset([urwid.FIXED])

    def pack(self, size, focus=False):
        return (len(self.get_label())+4, 1)

class FixedCheckBox(urwid.CheckBox):
    def sizing(self):
        return frozenset([urwid.FIXED])

    def pack(self, size, focus=False):
        return (len(self.get_label())+4, 1)

class TableColumn(urwid.Pile):
    def sizing(self):
        """Explicit declare flow sizing due to the custom pack method."""
        return frozenset((urwid.FLOW,))

    def pack(self, size, focus=False):
        maxcol = size[0]
        mx = max([i[0].pack((maxcol,), focus)[0] for i in self.contents])
        return (min(mx+2, maxcol), len(self.contents))

class Table(urwid.WidgetWrap):
    def __init__(self, headers=[], columns=None):
        if columns is None:
            cols = [('pack', TableColumn([('pack', w)])) for w in headers]
        else:
            cols = [('pack', TableColumn([])) for x in range(columns)]
        super().__init__(
            urwid.Columns(cols))

    def addRow(self, cells=[]):
        for i, widget in enumerate(cells):
            self._w.contents[i][0].contents.append((widget, ('pack', None)))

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
    def __init__(self, *args, **kw):
        self.ring = kw.pop('ring', None)
        if not self.ring:
            self.ring = KillRing()
        self.last_yank = None
        super().__init__(*args, **kw)

    def keypress(self, size, key):
        if self._command_map[key] == keymap.YANK:
            text = self.ring.yank()
            if text:
                self.last_yank = (self.edit_pos, self.edit_pos+len(text))
                self.insert_text(text)
            return
        if self._command_map[key] == keymap.YANK_POP:
            if not self.last_yank:
                return
            text = self.ring.yank(True)
            if text:
                self.edit_text = (self.edit_text[:self.last_yank[0]] +
                                  self.edit_text[self.last_yank[1]:])
                self.last_yank = (self.edit_pos, self.edit_pos+len(text))
                self.insert_text(text)
            return
        self.last_yank = None
        if self._command_map[key] == keymap.KILL:
            text = self.edit_text[self.edit_pos:]
            self.edit_text = self.edit_text[:self.edit_pos]
            self.ring.kill(text)
            return None
        return super().keypress(size, key)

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
        self.box_adapter = urwid.BoxAdapter(urwid.ListBox([widget]), min_height)
        self._edit_attrmap = urwid.AttrMap(self.box_adapter, attr,
                                           focus_map=focus_attr)
        if md is not None:
            self.preview_widget = HyperText('')
            self.preview_adapter = urwid.BoxAdapter(
                urwid.ListBox([self.preview_widget]), min_height)
            self._preview_attrmap = urwid.AttrMap(self.preview_adapter, attr)
        else:
            self.preview_widget = None
        super().__init__(self._edit_attrmap)

    def _activeContent(self, focus):
        """Return (box_adapter, content_widget, attrmap) for *focus*.

        While focused (or when no markdown renderer was given), the
        raw editable widget is active. Otherwise, the rendered
        markdown preview is refreshed and made active instead.
        """
        if self.md is not None and not focus:
            rendered = self.md.render(self.edit_widget.edit_text)
            caption = self.edit_widget.caption
            if caption:
                rendered = [caption] + rendered
            self.preview_widget.set_text(rendered)
            return (self.preview_adapter, self.preview_widget,
                    self._preview_attrmap)
        return self.box_adapter, self.edit_widget, self._edit_attrmap

    def _updateHeight(self, maxcol, focus=False):
        box_adapter, content_widget, attrmap = self._activeContent(focus)
        natural = content_widget.rows((maxcol,), focus)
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

@mouse_scroll_decorator.ScrollByWheel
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
        listbox = urwid.ListBox(rows)
        super().__init__(urwid.LineBox(listbox, title))

class LineEditDialog(ButtonDialog):
    signals = ['save', 'cancel']
    def __init__(self, app, title, message, entry_prompt=None,
                 entry_text='', ring=None):
        self.app = app
        save_button = FixedButton('Save')
        cancel_button = FixedButton('Cancel')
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

class TextEditDialog(urwid.WidgetWrap, LineBoxTitlePropertyMixin):
    signals = ['save', 'cancel']
    def __init__(self, title, prompt, button, text, ring=None,
                app=None, md=None):
        save_button = FixedButton(button)
        cancel_button = FixedButton('Cancel')
        urwid.connect_signal(save_button, 'click',
                             lambda button:self._emit('save'))
        urwid.connect_signal(cancel_button, 'click',
                             lambda button:self._emit('cancel'))
        button_widgets = [('pack', save_button),
                          ('pack', cancel_button)]
        button_columns = urwid.Columns(button_widgets, dividechars=2)
        rows = []
        self.entry = MyEdit(edit_text=text, multiline=True, ring=ring)
        rows.append(urwid.Text(prompt))
        if app is not None:
            rows.append(GrowingEditBox(app, self.entry, md=md))
        else:
            rows.append(highlightEdit(self.entry))
        rows.append(urwid.Divider())
        rows.append(button_columns)
        pile = urwid.Pile(rows)
        fill = urwid.Filler(pile, valign='top')
        super().__init__(urwid.LineBox(fill, title))

class MessageDialog(ButtonDialog):
    signals = ['close']
    def __init__(self, title, message):
        ok_button = FixedButton('OK')
        urwid.connect_signal(ok_button, 'click',
                             lambda button:self._emit('close'))
        super().__init__(title, message, buttons=[ok_button])

class YesNoDialog(ButtonDialog):
    signals = ['yes', 'no']
    def __init__(self, title, message):
        yes_button = FixedButton('Yes')
        no_button = FixedButton('No')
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

class SearchableText(urwid.Text):
    def set_text(self, markup):
        self._markup = markup
        super().set_text(markup)

    def search(self, search, attribute):
        if not search:
            self.set_text(self._markup)
            return
        (text, attrs) = urwid.util.decompose_tagmarkup(self._markup)
        last = 0
        found = False
        while True:
            start = text.find(search, last)
            if start < 0:
                break
            found = True
            end = start + len(search)
            i = 0
            newattrs = []
            for attr, al in attrs:
                if i + al <= start:
                    i += al
                    newattrs.append((attr, al))
                    continue
                if i >= end:
                    i += al
                    newattrs.append((attr, al))
                    continue
                before = max(start - i, 0)
                after = max(i + al - end, 0)
                if before:
                    newattrs.append((attr, before))
                newattrs.append((attribute, len(search)))
                if after:
                    newattrs.append((attr, after))
                i += al
            if i < start:
                newattrs.append((None, start-i))
                i += start-i
            if i < end:
                newattrs.append((attribute, len(search)))
            last = start + 1
            attrs = newattrs
        self._text = text
        self._attrib = attrs
        self._invalidate()
        return found

class Searchable:
    def searchInit(self):
        self.search = None
        self.results = []
        self.current_result = 0

    def searchValidChar(self, ch):
        return is_wide_char(ch, 0) or (len(ch) == 1 and ord(ch) >= 32)

    def searchKeypress(self, size, key):
        if self.search is not None:
            if self.searchValidChar(key) or key == 'backspace':
                if key == 'backspace':
                    self.search = self.search[:-1]
                else:
                    self.search += key
                self.interactiveSearch(self.search)
                return True
            else:
                commands = self.app.config.keymap.getCommands([key])
                if keymap.INTERACTIVE_SEARCH in commands:
                    self.nextSearchResult()
                    return True
                else:
                    self.app.status.update(title=self.title)
                    if not self.search:
                        self.interactiveSearch(None)
                    self.search = None
                    if key in ['enter', 'esc']:
                        return True
        return False

    def searchStart(self):
        self.search = ''
        self.app.status.update(title=("Search: "))

    def interactiveSearch(self, search):
        if search is not None:
            self.app.status.update(title=("Search: " + search))
        self.results = []
        self.current_result = 0
        for i, line in enumerate(self.listbox.body):
            if hasattr(line, 'search'):
                if line.search(search, 'search-result'):
                    self.results.append(i)

    def nextSearchResult(self):
        if not self.results:
            return
        dest = self.results[self.current_result]
        self.listbox.set_focus(dest)
        self.listbox._invalidate()
        self.current_result += 1
        if self.current_result >= len(self.results):
            self.current_result = 0

class HyperText(urwid.Text):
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
    (▶ collapsed, ▼ expanded).  Clicking toggles visibility of the
    body widget.  Collapsed by default.
    """
    _focus_map = {
        'collapsible-title': 'focused-collapsible-title',
    }

    def __init__(self, title, body, expanded=False, *, select_navigation=False):
        self.title_text = title
        self.body = body
        self._title_widget = TextButton(
            self._make_label(expanded),
            on_press=self.toggle,
            focus_map=self._focus_map,
            show_cursor=select_navigation)  # Scrollable follows the focused cursor.
        self.pile = urwid.Pile([self._title_widget], select_navigation=select_navigation)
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
