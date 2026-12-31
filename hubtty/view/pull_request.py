# Copyright 2014 OpenStack Foundation
# Copyright 2014 Hewlett-Packard Development Company, L.P.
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

import collections
import datetime
import logging
import os
import textwrap
from bisect import bisect_left
from functools import partial
from itertools import groupby

import urwid
from urwid.text_layout import LayoutSegment, calc_coords, trim_line
from urwid.widget.table import TableColumn, TableLayout

from hubtty import gitrepo
from hubtty import keymap
from hubtty import mywid
from hubtty import sync
from hubtty import markdown
from hubtty.generated import GeneratedFileFilter
from hubtty.view.diff import apply_commentlinks
from hubtty.view import side_diff as view_side_diff
from hubtty.view import unified_diff as view_unified_diff
import hubtty.view

class EditLabelsDialog(urwid.WidgetWrap, mywid.LineBoxTitlePropertyMixin):
    signals = ['save', 'cancel']
    def __init__(self, app, pr):
        self.app = app
        save_button = urwid.Button('Save')
        cancel_button = urwid.Button('Cancel')
        urwid.connect_signal(save_button, 'click',
                             lambda button:self._emit('save'))
        urwid.connect_signal(cancel_button, 'click',
                             lambda button:self._emit('cancel'))

        button_widgets = [('pack', save_button),
                          ('pack', cancel_button)]
        button_columns = urwid.Columns(button_widgets, dividechars=2)
        rows = []
        self.labels_checkboxes = []

        rows.append(urwid.Text("Labels:"))
        truecolors = (os.environ.get('COLORTERM') == 'truecolor')
        for label in pr.repository.labels:
            b = urwid.CheckBox(label.name, state=(label in pr.labels))
            if truecolors:
                palette_item = "label_" + str(label.id)
                b.set_label((palette_item, label.name))
            rows.append(b)
            self.labels_checkboxes.append(b)
        rows.append(urwid.Divider())
        rows.append(button_columns)
        pile = urwid.Pile(rows)
        fill = urwid.Filler(pile, valign='top')
        super().__init__(urwid.LineBox(fill,
                                                             'Set pull request labels'))

class _DialogMessage(urwid.WidgetWrap):
    """Let the dialog scroll the editor and its unfocused preview."""

    def __init__(self, app, entry):
        self.entry = entry
        self.renderer = markdown.Renderer(app)
        self.preview = mywid.HyperText('')
        self.preview_text = None
        self.styled_preview = urwid.AttrMap(self.preview, mywid.EDIT_FIELD_ATTR)
        super().__init__(mywid.highlightEdit(entry))
        urwid.connect_signal(entry, 'postchange', self._entryChanged)

    def _entryChanged(self, entry, old_text):
        self._invalidate()

    def _content(self, focus):
        if focus:
            return self._w
        text = self.entry.edit_text
        if text != self.preview_text:
            self.preview.set_text([self.entry.caption, *self.renderer.render(text)])
            self.preview_text = text
        return self.styled_preview

    def rows(self, size, focus=False):
        return self._content(focus).rows(size, focus)

    def render(self, size, focus=False):
        return self._content(focus).render(size, focus)


class _PullRequestForm(urwid.WidgetWrap, mywid.LineBoxTitlePropertyMixin):
    def __init__(self, app, title, rows, buttons):
        self.app = app
        body = urwid.Pile(rows, select_navigation=True)
        self._viewport = mywid.ActivityScrollBar(urwid.Scrollable(body, flow=True, page_keys='cursor'), app)
        footer = urwid.GridFlow([], 1, h_sep=2, v_sep=0, align='left',
                                select_navigation=True)
        footer.contents.extend((button, footer.options('pack')) for button in buttons)
        footer.focus_position = 0
        self._footer = footer
        self._compact = urwid.Padding(urwid.Filler(footer, valign='middle'), left=1, right=1)
        self._layout = urwid.Pile([self._viewport, ('pack', footer)], select_navigation=True,
                                  focus_item=self._viewport if body.selectable() else footer)
        super().__init__(urwid.LineBox(self._layout, title))

    def _layout_for(self, size):
        if len(size) == 2:
            cols, rows = size
            # If the borders and footer leave no body row, show the actions alone.
            if rows <= self._footer.rows((max(0, cols - 2),), True) + 2:
                return self._compact
        return self._w

    def _hides_focus(self, layout):
        return layout is self._compact and self._layout.focus is not self._footer

    def render(self, size, focus=False):
        layout = self._layout_for(size)
        return urwid.CompositeCanvas(layout.render(size, focus and not self._hides_focus(layout)))

    def get_cursor_coords(self, size):
        layout = self._layout_for(size)
        if not self._hides_focus(layout):
            return layout.get_cursor_coords(size)

    def _focused_editor(self):
        widget = self._layout.focus
        while widget is not None:
            widget = widget.base_widget
            if isinstance(widget, _DialogMessage):
                return widget.entry
            if isinstance(widget, mywid.MyEdit):
                return widget
            widget = widget.focus

    def _shortcut_action(self, commands):
        if keymap.PREV_SCREEN in commands:
            return 'cancel'
        return None

    def keypress(self, size, key):
        layout = self._layout_for(size)
        hidden = self._hides_focus(layout)
        pending = self.app.input_buffer if self.app is not None else []
        action = None
        if self.app is not None:
            commands = self.app.config.keymap.getCommands(pending + [key])
            action = self._shortcut_action(commands)
        # Otherwise let the normal layout dispatch, so the viewport tracks editing.
        if not pending and (hidden or action):
            editor = self._focused_editor()
            if editor is not None:
                width, = self._viewport.content_size((size[0] - 2,))
                key = editor.keypress((max(1, width),), key)
                if key is None:
                    return None
        if action:
            self._emit(action)
            return None
        if pending:
            return key
        if hidden:
            command = self._command_map[key]
            if command in (keymap.NEXT_SELECTABLE, keymap.PREV_SELECTABLE):
                self._layout.focus = self._footer
                self._footer.enter_selectable(reverse=command == keymap.PREV_SELECTABLE)
                return None
            return key
        return layout.keypress(size, key)

    def open(self):
        self.app.popup(self, relative_width=60, min_width=40, height='pack',
                       shrink_to_fit=True)

    def mouse_event(self, size, event, button, col, row, focus):
        layout = self._layout_for(size)
        wheel = (len(size) == 2 and urwid.util.is_mouse_press(event)
                 and button in (urwid.MouseButton.WHEEL_UP, urwid.MouseButton.WHEEL_DOWN))
        if layout is self._w and (wheel or button == urwid.MouseButton.LEFT):
            inner_size = tuple(n - 2 for n in size)
            if min(inner_size) < 1:
                return False
            viewport = self._viewport
            _, heights, sizes = self._layout.get_rows_sizes(inner_size, focus)
            viewport_size, body_height = sizes[0], heights[0]
            body_focus = focus and self._layout.focus is viewport
            body_size = viewport.content_size(viewport_size)
            if not wheel and 1 <= row <= body_height and body_size[0] <= col - 1 < viewport_size[0]:
                # Bypass the Pile so even a rejected gutter press cannot take footer focus.
                return viewport.mouse_event(viewport_size, event, button, col - 1, row - 1, body_focus)
            if wheel:
                # Send wheel events over the fixed footer and border to the viewport too.
                # ScrollBar measures without focus, which can count the shorter Markdown preview.
                if not body_height:
                    return False
                scrollable = viewport.original_widget
                limit = scrollable.rows_max(body_size, body_focus) - body_height
                if limit <= 0:
                    return False
                step = -1 if button == urwid.MouseButton.WHEEL_UP else 1
                pos = scrollable.get_scrollpos(body_size, body_focus)
                scrollable.set_scrollpos(max(0, min(pos + step, limit)))
                return True
        hidden = self._hides_focus(layout)
        handled = layout.mouse_event(size, event, button, col, row, focus and not hidden)
        if hidden and handled and button == 1 and urwid.util.is_mouse_press(event):
            self._layout.focus = self._footer
        return handled


class ReviewDialog(_PullRequestForm):
    signals = ['merge', 'save', 'cancel']
    def __init__(self, app, commit_key, message=''):
        self.commit_key = commit_key
        save_button = urwid.Button('Save')
        merge_button = urwid.Button('Save and Merge')
        cancel_button = urwid.Button('Cancel')
        urwid.connect_signal(save_button, 'click',
            lambda button:self._emit('save'))
        urwid.connect_signal(merge_button, 'click',
            lambda button:self._emit('merge'))
        urwid.connect_signal(cancel_button, 'click',
            lambda button:self._emit('cancel'))

        rows = []
        review_states = {
            'REQUEST_CHANGES': 'Request Changes',
            'COMMENT': 'Comment',
            'APPROVE': 'Approve'
        }
        self.button_group = []
        with app.db.getSession() as session:
            commit = session.getCommit(self.commit_key)
            pr = commit.pull_request
            self.can_merge = (commit.pull_request.canMerge() or
                               commit.pull_request.canEnqueue())
            buttons = [save_button]
            if self.can_merge:
                buttons.append(merge_button)
            buttons.append(cancel_button)
            if commit == pr.commits[-1]:
                current = None
                for approval in pr.approvals:
                    if approval.sha != commit.sha:
                        continue
                    if app.isOwnAccount(approval.reviewer):
                        current = approval.state
                        if current == 'APPROVED':
                            current = 'APPROVE'
                        elif current == 'CHANGES_REQUESTED':
                            current = 'REQUEST_CHANGES'
                        elif current == 'COMMENTED':
                            current = 'COMMENT'
                        break
                if current is None or current == '':
                    current = 'COMMENT'

                rows.append(urwid.Text('Review changes:'))
                for state in review_states:
                    b = urwid.RadioButton(self.button_group, review_states[state], state=(state == current))
                    b._value = state
                    if state == 'APPROVE':
                        b = urwid.AttrMap(b, 'positive-label')
                    elif state == 'REQUEST_CHANGES':
                        b = urwid.AttrMap(b, 'negative-label')
                    rows.append(b)
                rows.append(urwid.Divider())
            m = commit.getDraftMessage()
            if m:
                if message:
                    message = message + "\n" + m.message
                else:
                    message = m.message
        self.message = mywid.MyEdit("Message: \n", edit_text=message,
                                    multiline=True, ring=app.ring)
        rows.append(_DialogMessage(app, self.message))
        super().__init__(app, 'Review', rows, buttons)

    def getValues(self):
        approval = ''
        for button in self.button_group:
            if button.state:
                approval = button._value
        message = self.message.edit_text.strip()
        return (approval, message)

    def _shortcut_action(self, commands):
        action = super()._shortcut_action(commands)
        if action is None and self.can_merge and keymap.MERGE_PR in commands:
            return 'merge'
        return action

# Merge methods that create a brand new commit on the base branch,
# and for which GitHub's merge API honours a custom commit
# title/message. 'rebase' replays the existing commits verbatim and
# creates no new commit, so GitHub ignores commit_title/commit_message
# for it.
MERGE_METHODS_WITH_COMMIT_MESSAGE = ('merge', 'squash')

class _MergeCommitFields(urwid.Collapsible):
    """Include the disclosure and its expanded fields in the dialog's Tab order."""

    def enter_selectable(self, *, reverse=False):
        if reverse and self.expanded:
            self.focus_position = 'body'
            self.body.enter_selectable(reverse=True)
        else:
            self.focus_position = 'title'

    def keypress(self, size, key):
        key = super().keypress(size, key)
        if key is None or not self.expanded:
            return key
        command = self._command_map[key]
        if command == keymap.NEXT_SELECTABLE and self.focus_position == 'title':
            self.focus_position = 'body'
            self.body.enter_selectable()
            return None
        if command == keymap.PREV_SELECTABLE and self.focus_position == 'body':
            self.focus_position = 'title'
            return None
        return key


class MergeDialog(_PullRequestForm):
    signals = ['merge', 'cancel']
    def __init__(self, app, pr, title='', message=''):
        self.queue_mode = pr.canEnqueue()
        methods = pr.availableMergeMethods()

        merge_button_label = 'Add to merge queue' if self.queue_mode else 'Merge'
        merge_button = urwid.Button(merge_button_label)
        cancel_button = urwid.Button('Cancel')
        urwid.connect_signal(merge_button, 'click',
            lambda button:self._emit('merge'))
        urwid.connect_signal(cancel_button, 'click',
            lambda button:self._emit('cancel'))

        rows = []
        self.button_group = []
        buttons = []
        # In queue mode the enqueue API enforces its own method.
        if pr.canEnqueue() or (pr.canMerge() and methods):
            buttons.append(merge_button)
        buttons.append(cancel_button)

        self.commit_title = None
        self.commit_message = None
        self.commit_fields_section = None
        self.commit_fields_pile = None
        self.current_method = None

        if self.queue_mode:
            # Show the queue's enforced merge method for information.
            if methods:
                rows.append(urwid.Text(
                    'This branch requires a merge queue.'))
                rows.append(urwid.Text(
                    'Queue merge method: %s' % methods[0][1]))
            else:
                rows.append(urwid.Text(
                    'This branch requires a merge queue, but its '
                    'configured merge method is unknown.'))
                rows.append(urwid.Text(
                    '(Hubtty could not read branch rules; try again '
                    'after the next sync.)'))
            rows.append(urwid.Divider())
            # GitHub's enqueue API takes no commit title/message, so
            # there's nothing else to configure here.
        elif methods and pr.canMerge():
            default = methods[0][0]
            self.current_method = default
            rows.append(urwid.Text('Merge method:'))
            for value, label in methods:
                b = urwid.RadioButton(self.button_group, label, state=(value == default),
                                      on_state_change=self._onMethodChange,
                                      user_data=value)
                b._value = value
                rows.append(b)
            rows.append(urwid.Divider())

            # Collapsed by default since most merges don't need to
            # override GitHub's auto-generated commit title/message.
            self.commit_title = mywid.MyEdit("Commit title (Optional): \n", edit_text=title,
                                        multiline=False, ring=app.ring)
            self.commit_message = mywid.MyEdit("Commit message (Optional): \n", edit_text=message,
                                        multiline=True, ring=app.ring)
            self._commit_title_field = mywid.highlightEdit(self.commit_title)
            self._commit_message_field = _DialogMessage(app, self.commit_message)
            self.commit_fields_section = _MergeCommitFields(
                'Customize commit title/message',
                urwid.Pile([self._commit_title_field, self._commit_message_field],
                           select_navigation=True),
                expanded=bool(title.strip() or message.strip()),
                indicators=('▶', '▼'), attr_map='collapsible-title',
                focus_map='focused-collapsible-title')
            self.commit_fields_pile = urwid.Pile([], select_navigation=True)
            self._updateCommitFields()
            rows.append(self.commit_fields_pile)
        elif methods:
            rows.append(urwid.Text(
                'You do not have permission to merge this '
                'pull request.'))
            rows.append(urwid.Divider())
            self.commit_title = None
            self.commit_message = None
        else:
            rows.append(urwid.Text(
                'This repository does not allow any merge method '
                '(merge commit, squash, or rebase) for Hubtty to use.'))
            rows.append(urwid.Divider())

        super().__init__(app, 'Merge pull request', rows, buttons)

    def _onMethodChange(self, radiobutton, new_state, value):
        if not new_state:
            # Each selection change fires this once for the button
            # losing selection (new_state=False) and once for the one
            # gaining it; only react to the latter.
            return
        self.current_method = value
        self._updateCommitFields()

    def _updateCommitFields(self):
        """Show or hide the collapsible commit title/message section.

        It's only shown when the selected merge method actually
        creates a new commit (GitHub ignores commit_title and
        commit_message for 'rebase'); its own expanded/collapsed
        state is otherwise left alone.
        """
        contents = []
        if self.current_method in MERGE_METHODS_WITH_COMMIT_MESSAGE:
            contents.append((self.commit_fields_section, ('pack', None)))
            contents.append((urwid.Divider(), ('pack', None)))
        self.commit_fields_pile.contents = contents

    def getValues(self):
        if self.queue_mode:
            return ('queue', None, None)
        strategy = ''
        for button in self.button_group:
            if button.state:
                strategy = button._value
        title = ''
        if (self.commit_title is not None and
                strategy in MERGE_METHODS_WITH_COMMIT_MESSAGE):
            title = self.commit_title.edit_text.strip()
        title = title or None
        message = ''
        if (self.commit_message is not None and
                strategy in MERGE_METHODS_WITH_COMMIT_MESSAGE):
            message = self.commit_message.edit_text.strip()
        message = message or None
        return (strategy, title, message)


class _SaveCancelPullRequestForm(_PullRequestForm):
    signals = ['save', 'cancel']

    def __init__(self, app, title, rows, action='Save'):
        save_button = urwid.Button(action, on_press=lambda button: self._emit('save'))
        cancel_button = urwid.Button('Cancel', on_press=lambda button: self._emit('cancel'))
        super().__init__(app, title, rows, [save_button, cancel_button])


class CloseReopenDialog(_SaveCancelPullRequestForm):
    def __init__(self, app, state, message=''):
        action = 'Close pull request' if state == 'closed' else 'Reopen pull request'
        self.entry = mywid.MyEdit('Message:\n', edit_text=message, multiline=True, ring=app.ring)
        super().__init__(app, action, [_DialogMessage(app, self.entry)], action=action)


class EditPullRequestDialog(_SaveCancelPullRequestForm):
    def __init__(self, app, pr):
        self.pr_title = mywid.MyEdit('Title:\n', edit_text=pr.title, ring=app.ring)
        self.pr_description = mywid.MyEdit('Description:\n', edit_text=pr.body,
                                           multiline=True, ring=app.ring)
        rows = [mywid.highlightEdit(self.pr_title), urwid.Divider(),
                _DialogMessage(app, self.pr_description)]
        super().__init__(app, 'Edit Pull Request', rows)

class InterdiffDialog(urwid.WidgetWrap, mywid.LineBoxTitlePropertyMixin):
    signals = ['diff', 'cancel']

    def __init__(self, app, pr):
        self.app = app
        self.from_group = []
        self.to_group = []
        # Store commit data: list of (key, sha, first-line-of-message)
        self.commits = []
        # The parent of the first commit is the PR base.
        self.base_sha = pr.commits[0].parent

        for commit in pr.commits:
            self.commits.append((
                commit.key,
                commit.sha,
                commit.message.split('\n')[0],
            ))

        diff_button = urwid.Button('Diff')
        cancel_button = urwid.Button('Cancel')
        urwid.connect_signal(diff_button, 'click',
            lambda button: self._emit('diff'))
        urwid.connect_signal(cancel_button, 'click',
            lambda button: self._emit('cancel'))

        rows = []
        rows.append(urwid.Text('From:'))
        # "Base" option in the from-group (selected by default)
        b = urwid.RadioButton(self.from_group,
            'Base (%s)' % self.base_sha[0:7], state=True)
        b._value = None  # sentinel: means "use base_sha"
        urwid.connect_signal(b, 'change', self._fromChanged)
        rows.append(b)
        # Exclude the last commit — it can never be a valid From
        # because there are no later commits to select as To.
        for i, (key, sha, subject) in enumerate(self.commits[:-1]):
            label = '%s %s' % (sha[0:7], subject)
            b = urwid.RadioButton(self.from_group, label, state=False)
            b._value = i
            urwid.connect_signal(b, 'change', self._fromChanged)
            rows.append(b)
        rows.append(urwid.Divider())

        # The To section is rebuilt dynamically when From changes.
        self._to_pile = urwid.Pile([])
        self._rebuildToGroup()
        rows.append(self._to_pile)

        button_widgets = [('pack', diff_button), ('pack', cancel_button)]
        button_columns = urwid.Columns(button_widgets, dividechars=2)
        rows.append(button_columns)
        pile = urwid.Pile(rows)
        fill = urwid.Filler(pile, valign='top')
        super().__init__(urwid.LineBox(fill, 'Select Commit Range'))

    def _getFromIdx(self):
        """Return the _value of the selected From button."""
        for button in self.from_group:
            if button.state:
                return button._value
        return None

    def _fromChanged(self, button, state):
        if state:  # Only rebuild when a button becomes selected.
            self._rebuildToGroup(from_idx=button._value)

    def _rebuildToGroup(self, from_idx=None):
        min_to = 0 if from_idx is None else from_idx + 1

        self.to_group = []
        widgets = [urwid.Text('To:')]
        for i in range(min_to, len(self.commits)):
            key, sha, subject = self.commits[i]
            label = '%s %s' % (sha[0:7], subject)
            is_last = (i == len(self.commits) - 1)
            b = urwid.RadioButton(self.to_group, label, state=is_last)
            b._value = i
            widgets.append(b)
        widgets.append(urwid.Divider())

        del self._to_pile.contents[:]
        for w in widgets:
            self._to_pile.contents.append(
                (w, self._to_pile.options()))

    def getValues(self):
        """Return (old_commit_key_or_None, new_commit_key, base_sha_or_None).

        When the user selects 'Base' as from, old_commit_key is None and
        base_sha is the parent of the first commit.  Otherwise base_sha
        is the sha of the selected from-commit.
        """
        from_idx = self._getFromIdx()
        to_idx = None
        for button in self.to_group:
            if button.state:
                to_idx = button._value
                break
        if to_idx is None:
            to_idx = len(self.commits) - 1

        new_commit_key = self.commits[to_idx][0]

        if from_idx is None:
            # "Base" selected
            return (None, new_commit_key, self.base_sha)
        else:
            old_commit_key = self.commits[from_idx][0]
            base_sha = self.commits[from_idx][1]
            return (old_commit_key, new_commit_key, base_sha)

    def validate(self):
        """Return True if the selection is valid."""
        return len(self.to_group) > 0

    def keypress(self, size, key):
        if not self.app.input_buffer:
            key = super().keypress(size, key)
        keys = self.app.input_buffer + [key]
        commands = self.app.config.keymap.getCommands(keys)
        if keymap.PREV_SCREEN in commands:
            self._emit('cancel')
            return None
        return key


class ReviewButton(urwid.Button):
    def __init__(self, commit_row):
        super().__init__(('commit-button', 'Review'))
        self.commit_row = commit_row
        self.pr_view = commit_row.pr_view
        urwid.connect_signal(self, 'click',
            lambda button: self.openReview())

    def openReview(self, message=''):
        self.dialog = ReviewDialog(self.pr_view.app,
                                   self.commit_row.commit_key,
                                   message=message)
        urwid.connect_signal(self.dialog, 'save',
            lambda button: self.closeReview(upload=True, merge=False))
        urwid.connect_signal(self.dialog, 'merge',
            lambda button: self.closeReview(upload=True, merge=True))
        urwid.connect_signal(self.dialog, 'cancel',
            lambda button: self.closeReview(upload=False, merge=False))
        self.dialog.open()

    def closeReview(self, upload=False, merge=False):
        approval, message = self.dialog.getValues()
        self.pr_view.saveReview(self.commit_row.commit_key, approval,
                                    message, upload, False)
        self.pr_view.app.backScreen()
        if merge:
            self.pr_view.mergePullRequest()

def _searchable_table_row(layout, cells):
    return layout.row([
        mywid.SearchableText(text, align=column.align, wrap=column.wrap)
        for text, column in zip(cells, layout.columns, strict=True)
    ], selectable=False)


class CommitRow(urwid.WidgetWrap):
    commit_focus_map = {
                          'commit-name': 'focused-commit-name',
                          'commit-sha': 'focused-commit-sha',
                          'commit-comments': 'focused-commit-comments',
                          'commit-drafts': 'focused-commit-drafts',
                          }

    def __init__(self, app, pr_view, repo, commit, expanded=False):
        super().__init__(urwid.Pile([]))
        self.app = app
        self.pr_view = pr_view
        self.commit_key = commit.key
        self.repository_name = commit.pull_request.repository.name
        self.commit_sha = commit.sha
        self.can_merge = commit.pull_request.canMerge()
        self.title = mywid.TextButton('', on_press = self.expandContract)
        layout = TableLayout([
            TableColumn(wrap='ellipsis', priority=1),
            TableColumn(align='right', min_width='pack'),
            TableColumn(align='right', min_width='pack'),
        ], dividechars=2)
        file_rows = []

        def add_file_row(label, added, removed):
            file_rows.append(_searchable_table_row(layout, [
                label,
                [('lines-added', f'+{added}'), ','],
                ('lines-removed', f'-{removed}'),
            ]))

        total_added = 0
        total_removed = 0
        generated_count = 0
        generated_added = 0
        generated_removed = 0
        hide_generated = app.config.hide_generated_files
        if hide_generated:
            repo_path = os.path.join(app.config.git_root,
                                     self.repository_name)
            generated_filter = GeneratedFileFilter(
                repo_path=repo_path,
                commit_sha=commit.sha,
                user_patterns=app.config.generated_files,
            )
        for rfile in commit.files:
            if rfile.status is None:
                continue
            added = rfile.inserted or 0
            removed = rfile.deleted or 0
            total_added += added
            total_removed += removed
            if hide_generated and generated_filter.is_generated(rfile.path):
                generated_count += 1
                generated_added += added
                generated_removed += removed
                continue
            add_file_row(('filename', rfile.display_path), added, removed)
        if generated_count:
            label = '%i generated file%s' % (
                generated_count, 's' if generated_count != 1 else '')
            add_file_row(('generated-filename', label), generated_added, generated_removed)
        add_file_row('', total_added, total_removed)

        focus_map = {'commit-button': 'focused-commit-button'}
        self.review_button = ReviewButton(self)
        diff_button = mywid.TextButton(['< ', ('commit-button', 'Diff'), ' >'],
                                       on_press=self.diff, focus_map=focus_map)
        buttons = urwid.Columns([('pack', diff_button), urwid.Text('')], dividechars=2)
        buttons = urwid.AttrMap(buttons, 'commit-button')
        self.more = urwid.Pile([*file_rows, buttons])
        padded_title = urwid.Padding(self.title, width='pack')
        self.pile = urwid.Pile([padded_title])
        self._w = urwid.AttrMap(self.pile, None, focus_map=self.commit_focus_map)
        self.expanded = False
        self.update(commit)
        if expanded:
            self.expandContract(None)

    def update(self, commit):
        line = [('commit-sha', commit.sha[0:7]),
                ('commit-name', ' %s' % commit.message.split('\n')[0])]
        num_drafts = sum([len(f.draft_comments) for f in commit.files])
        if num_drafts:
            if not commit.pull_request.hasPendingMessage():
                line.append(('commit-drafts', ' ({} draft{})'.format(
                            num_drafts, num_drafts>1 and 's' or '')))
        num_comments = sum([len(f.current_comments) for f in commit.files]) - num_drafts
        if num_comments:
            line.append(('commit-comments', ' ({} inline comment{})'.format(
                        num_comments, num_comments>1 and 's' or '')))
        self.title.text.set_text(line)

    def expandContract(self, button):
        if self.expanded:
            self.pile.contents.pop()
            self.expanded = False
        else:
            self.pile.contents.append((self.more, ('pack', None)))
            self.expanded = True

    def diff(self, button):
        self.pr_view.diff(self.commit_key)


class PullRequestButton(urwid.Button):
    button_left = urwid.Text(' ')
    button_right = urwid.Text(' ')

    def __init__(self, pr_view, pr_key, text):
        super().__init__('')
        self.set_label(text)
        self.pr_view = pr_view
        self.pr_key = pr_key
        urwid.connect_signal(self, 'click',
            lambda button: self.openPullRequest())

    def set_label(self, text):
        super().set_label(text)

    def openPullRequest(self):
        try:
            self.pr_view.app.changeScreen(PullRequestView(self.pr_view.app, self.pr_key))
        except hubtty.view.DisplayError as e:
            self.pr_view.app.error(e.message)

class PullRequestMessageBox(urwid.WidgetWrap):
    """A PR comment rendered as a Pile of widgets.

    Wraps an ``urwid.Pile`` (not a ``HyperText`` subclass) so that
    messages containing ``<details>`` blocks can include collapsible
    sections alongside regular text widgets.
    """

    def __init__(self, pr_view, pr, message):
        self.pr_view = pr_view
        self.app = pr_view.app
        self.md = pr_view.md
        self.pile = urwid.Pile([])
        super().__init__(self.pile)
        self.refresh(pr, message)

    def formatReply(self):
        text = self.message_text
        pgraphs = []
        pgraph_accumulator = []
        wrap = True
        for line in text.split('\n'):
            if line.startswith('> '):
                wrap = False
                line = '> ' + line
            if not line:
                if pgraph_accumulator:
                    pgraphs.append((wrap, '\n'.join(pgraph_accumulator)))
                    pgraph_accumulator = []
                    wrap = True
                continue
            pgraph_accumulator.append(line)
        if pgraph_accumulator:
            pgraphs.append((wrap, '\n'.join(pgraph_accumulator)))
            pgraph_accumulator = []
            wrap = True
        wrapper = textwrap.TextWrapper(initial_indent='> ',
                                       subsequent_indent='> ')
        wrapped_pgraphs = []
        for wrap, pgraph in pgraphs:
            if wrap:
                wrapped_pgraphs.append('\n'.join(wrapper.wrap(pgraph)))
            else:
                wrapped_pgraphs.append(pgraph)
        return '\n>\n'.join(wrapped_pgraphs)

    def reply(self):
        reply_text = self.formatReply()
        if reply_text:
            reply_text = self.message_author + ' wrote:\n\n' + reply_text + '\n'
        row = self.pr_view.commit_rows[self.commit_key]
        row.review_button.openReview(reply_text)

    @staticmethod
    def _merge_header_body(header_markup, body):
        """Combine header markup and body markup into a single list.

        Joins the two so that the body text appears on the line after
        the header.  Handles the case where the first body element is
        not a plain string (e.g. a styled tuple or a Link widget)
        and cannot be string-concatenated.
        """
        combined = list(header_markup)
        if body:
            if not isinstance(body[0], str):
                combined.append("\n")
                combined.extend(body)
            else:
                combined.append("\n" + body[0])
                combined.extend(body[1:])
        return combined

    def _build_inline_comments(self, message, transform):
        """Build widgets for inline comments attached to this message."""
        inline_comments = {}
        for comment in message.comments:
            if comment.file:
                path = comment.file.path
            else:
                path = "outdated"
            inline_comments.setdefault(path, [])
            inline_comments[path].append(
                (comment.original_commit_id[0:7],
                 comment.original_line or 0, comment.message))
        for v in inline_comments.values():
            v.sort()

        widgets = []
        for path, comments in inline_comments.items():
            widgets.append(
                mywid.SearchableText(('filename-inline-comment', path)))
            for sha, line, comment_text in comments:
                location_str = ''
                if sha:
                    location_str += sha
                    if line:
                        location_str += ", "
                if line:
                    location_str += str(line)
                if location_str:
                    location_str += ": "

                segments = self.md.render_structured(
                    comment_text, code_line_transform=transform)
                widgets.extend(markdown.build_segment_widgets(
                    segments, transform, prefix=f'\n  {location_str}'))
        return widgets

    def refresh(self, pr, message):
        self.commit_key = self.pr_view.last_commit_key
        self.message_created = message.created
        self.message_author = message.author_name
        self.message_text = message.message
        created = self.app.time(message.created)
        if self.app.isOwnAccount(message.author):
            name_style = 'pr-message-own-name'
            header_style = 'pr-message-own-header'
            reviewer_string = message.author_name
        else:
            name_style = 'pr-message-name'
            header_style = 'pr-message-header'
            if message.author.email:
                reviewer_string = "{} <{}>".format(
                    message.author_name,
                    message.author.email)
            else:
                reviewer_string = message.author_name

        header_markup = [(name_style, reviewer_string),
                         (header_style,
                          created.strftime(' (%Y-%m-%d %H:%M:%S%z)'))]
        if message.draft and not message.pending:
            header_markup.append(('pr-message-draft', ' (draft)'))
        else:
            link = mywid.Link('< Reply >',
                              'commit-button',
                              'focused-commit-button')
            urwid.connect_signal(link, 'selected',
                                 lambda link:self.reply())
            header_markup.append(' ')
            header_markup.append(link)

        context = (
            {'repository': self.pr_view.repository_name}
            if hasattr(self.pr_view, 'repository_name') else None)

        transform = partial(apply_commentlinks, self.app, context=context)
        segments = self.md.render_structured(message.message, code_line_transform=transform)

        if segments[0][0] == 'text':
            header_markup = self._merge_header_body(header_markup, segments[0][1])
            header_markup = transform(header_markup)
            segments = segments[1:]

        widgets = [mywid.HyperText(header_markup)]
        widgets.extend(markdown.build_segment_widgets(segments, transform))
        widgets.extend(self._build_inline_comments(message, transform))

        self._w = self.pile = urwid.Pile([('pack', w) for w in widgets])

class PrDescriptionBox(urwid.WidgetWrap):
    def __init__(self, app, renderer):
        self.app = app
        self.md = renderer
        self.pile = urwid.Pile([])
        self._description = None
        super().__init__(self.pile)

    def set_description(self, title, body, repository_name=None):
        description = (title, body, repository_name)
        if description == self._description:
            return

        context = {'repository': repository_name} if repository_name else None
        transform = partial(apply_commentlinks, self.app, context=context)
        segments = self.md.render_structured(
            body, code_line_transform=transform, collapse_details=False)

        if segments[0][0] == 'text':
            heading = [title + '\n\n', *segments[0][1]]
            segments = segments[1:]
        else:
            # The code widget supplies the line break after the blank row.
            heading = [title + '\n']

        widgets = [mywid.HyperText(transform(heading))]
        widgets.extend(markdown.build_segment_widgets(segments, transform))
        self._w = self.pile = urwid.Pile([('pack', w) for w in widgets])
        self._description = description


class PullRequestListBox(urwid.ListBox):
    def searchLayouts(self, width, position, widgets):
        for widget in widgets:
            widget.markSearchLayout(True)
        try:
            canvas = self.body[position].render((width,), focus=True)
        finally:
            for widget in widgets:
                widget.markSearchLayout(False)
        return {widget: canvas.coords[mywid.SEARCH_TARGET, widget]
                for widget in widgets if (mywid.SEARCH_TARGET, widget) in canvas.coords}

    def revealSearchMatch(self, size, position, widget, offset):
        if not all(size):
            self.set_focus(position)
            return
        middle, _, _ = self.calculate_visible(size, focus=True)
        marker = self.searchLayouts(size[0], position, (widget,)).get(widget)
        row = 0
        if marker is not None:
            _, origin, (_, layout) = marker
            row = origin + calc_coords(widget.get_text()[0], layout, offset)[1]
        if middle is not None and position == middle[2] and 0 <= middle[0] + row < size[1]:
            return
        self.change_focus(size, position, -row, snap_rows=0)

    def _navigation_target(self, size):
        if self.focus is None:
            return None
        canvas = self.focus.render(size[:1], focus=True)
        marker = canvas.coords.get(mywid.NAVIGATION_TARGET)
        if marker is not None:
            _, row, (target, row_delta) = marker
            return row, row + row_delta, target

    def _save_focus(self):
        position = self.focus_position
        widget = self.focus
        # Urwid's focus path stops at WidgetWrap, outside the Markdown piles.
        containers = []
        while widget is not None and not isinstance(widget, mywid.HyperText):
            if widget.focus is not None:
                containers.append((widget, widget.focus_position))
                widget = widget.focus
            elif isinstance(widget, urwid.WidgetDecoration):
                widget = widget.original_widget
            elif isinstance(widget, urwid.WidgetWrap):
                widget = widget._w
            else:
                break
        hypertext = widget if isinstance(widget, mywid.HyperText) else None
        if hypertext is not None:
            index = hypertext.focused_index
            last_index = hypertext.last_focused_index

        def restore():
            if self.focus_position != position:
                self.body.set_focus(position)
            for container, old_position in containers:
                container.focus_position = old_position
            if hypertext is not None:
                if hypertext.focused_index != index:
                    hypertext.focusItem(index)
                hypertext.last_focused_index = last_index

        return restore

    def _target_offset(self, size, position, offset):
        # Locate the new focus widget relative to the viewport before Urwid scrolled.
        new_position = self.focus_position
        start, end = sorted((position, new_position))
        distance = sum(self.body[i].rows(size[:1]) for i in range(start, end))
        return offset + distance if new_position >= position else offset - distance

    def _activate(self, size, key, offset):
        target = self._navigation_target(size)
        if target is not None:
            first, last, _ = target
            if offset + last < 0 or offset + first >= size[1]:
                return None
        return super().keypress(size, key)

    def _move(self, size, key, direction, middle):
        offset, _, position, rows, _ = middle
        before = self._navigation_target(size)
        restore_focus = self._save_focus()
        height = size[1]
        while True:
            result = super().keypress(size, key)
            target = self._navigation_target(size)
            if target is None or (before is not None and before[2] is target[2]):
                return result  # Keep Urwid's scroll when it found no new target.

            new_offset = self._target_offset(size, position, offset)
            first, last, _ = target
            first += new_offset
            last += new_offset
            if (direction > 0 and last < 0) or (direction < 0 and first >= height):
                # Skip controls already passed, for example after paging.
                before = target
                continue
            break

        if last >= 0 and first < height:
            self.shift_focus(size, new_offset)
        elif last - direction >= 0 and first - direction < height:
            self.shift_focus(size, new_offset - direction)
        elif -rows < offset - direction < height:
            # Keep the old focus while scrolling through intervening text.
            restore_focus()
            self.shift_focus(size, offset - direction)
        elif -self.focus.rows(size[:1], True) < new_offset - direction < height:
            # The old item would leave the viewport on this step.
            self.shift_focus(size, new_offset - direction)
        return result

    def keypress(self, size, key):
        command = self._command_map[key]
        if size[1] and command in (keymap.CURSOR_UP, keymap.CURSOR_DOWN, keymap.ACTIVATE):
            middle, _, _ = self.calculate_visible(size, focus=True)
            if middle is not None:
                if command == keymap.ACTIVATE:
                    return self._activate(size, key, middle[0])
                direction = -1 if command == keymap.CURSOR_UP else 1
                return self._move(size, key, direction, middle)
        return super().keypress(size, key)


def _build_approval_grid(app, pr):
    headers = ('Name', 'Changes Requested', 'Comment', 'Approved')
    layout = TableLayout([
        TableColumn(min_width=4, max_width=40, wrap='ellipsis', priority=1),
        *(TableColumn(min_width=3, align='center', wrap='ellipsis') for _ in headers[1:]),
    ], dividechars=2)
    rows = [_searchable_table_row(layout, [('table-header', header) for header in headers])]
    reviewers = {}
    pending_message = pr.hasPendingMessage()
    for approval in pr.approvals:
        reviewer = approval.reviewer
        cells = reviewers.get(reviewer.id)
        if cells is None:
            style = 'reviewer-own-name' if app.isOwnAccount(reviewer) else 'reviewer-name'
            cells = reviewers[reviewer.id] = {'Name': (style, approval.reviewer_name)}

        if approval.sha != pr.commits[-1].sha:
            continue
        match approval.state:
            case 'APPROVED' | 'APPROVE':
                column, style, mark, draft_state = 'Approved', 'positive-label', '✓', 'APPROVE'
            case 'CHANGES_REQUESTED' | 'REQUEST_CHANGES':
                column, style, mark, draft_state = 'Changes Requested', 'negative-label', '✗', 'REQUEST_CHANGES'
            case _:
                column, style, mark, draft_state = 'Comment', None, '•', 'COMMENT'
        if approval.state == draft_state and not pending_message:
            mark = f'({mark})'
        cells[column] = (style, mark) if style else mark

    rows.extend(_searchable_table_row(layout, [cells.get(header, '') for header in headers])
                for cells in reviewers.values())
    return urwid.Pile(rows)


class _PullRequestScrollBar(mywid.ActivityScrollBar):
    _drag_relative = None

    def _end_track_drag(self, _event):
        if self._drag_relative is not None:
            self._drag_relative = None
            self._invalidate()

    def mouse_event(self, size, event, button, col, row, focus):
        # Also reset on local events when there is no main loop dispatching them.
        if button == urwid.MouseButton.LEFT and urwid.util.is_mouse_press(event):
            self._end_track_drag(None)
        handled = super().mouse_event(size, event, button, col, row, focus)
        if event.endswith('mouse release') and button in (urwid.MouseButton.LEFT, urwid.MouseButton.UNKNOWN):
            self._end_track_drag(None)
        return handled

    def _move_thumb(self, layout, event, row, focus):
        if urwid.util.is_mouse_press(event):
            # Keep the scale Urwid used to calculate the grab offset.
            self._drag_relative = layout.relative
            if (loop := getattr(self.app, 'loop', None)) is not None:
                loop.subscribe_mouse_release(self._end_track_drag)
        return super()._move_thumb(layout, event, row, focus)

    def _scrollbar_layout(self, size, focus=False, *, shows_all=False, overflows=False):
        shows_all = shows_all or self._drag_relative is False
        layout = super()._scrollbar_layout(size, focus, shows_all=shows_all, overflows=overflows)
        if self._drag_relative is not None:
            return layout
        if layout is not None and layout.relative and (layout.start_visible or layout.end_visible):
            _, top, bottom = self.original_widget.calculate_visible(layout.ow_size, focus)
            if (layout.start_visible and top.trim) or (layout.end_visible and bottom.trim):
                # The item-based thumb reaches the end even when that item is clipped.
                # Use line geometry for both drawing and track gestures at that endpoint.
                return super()._scrollbar_layout(size, focus, shows_all=True, overflows=True)
        return layout


class _PullRequestGridCell(urwid.WidgetWrap):
    def pack(self, size=(), focus=False):
        # Let GridFlow fit a cell on narrow terminals without a fixed-width warning.
        width = min(size[0], 80) if size else 80
        return width, self.rows((width,), focus)


class PullRequestView(urwid.WidgetWrap, mywid.Searchable):
    def getCommands(self):
        return [
            (keymap.INTERACTIVE_SEARCH,
             "Interactive search"),
            (keymap.NEXT_SEARCH_RESULT,
             "Jump to the next search match"),
            (keymap.PREV_SEARCH_RESULT,
             "Jump to the previous search match"),
            (keymap.DIFF,
             "Diff this pull request (configurable via diff-default)"),
            (keymap.INTERDIFF,
             "Select commit range to diff"),
            (keymap.TOGGLE_HIDDEN,
             "Toggle the hidden flag for the current pull request"),
            (keymap.NEXT_PR,
             "Go to the next pull request in the list"),
            (keymap.PREV_PR,
             "Go to the previous pull request in the list"),
            (keymap.REVIEW,
             "Leave a review for the pull request"),
            (keymap.TOGGLE_HELD,
             "Toggle the held flag for the current pull request"),
            (keymap.TOGGLE_HIDDEN_COMMENTS,
             "Toggle display of hidden comments"),
            (keymap.SEARCH_RESULTS,
             "Back to the list of pull requests"),
            (keymap.TOGGLE_REVIEWED,
             "Toggle the reviewed flag for the current pull request"),
            (keymap.TOGGLE_STARRED,
             "Toggle the starred flag for the current pull request"),
            (keymap.CLOSE_PR,
             "Close this pull request"),
            (keymap.EDIT_PULL_REQUEST,
             "Edit the commit message of this pull request"),
            (keymap.REBASE_PR,
             "Rebase this pull request (remotely)"),
            (keymap.REOPEN_PR,
             "Reopen pull request"),
            (keymap.REFRESH,
             "Refresh this pull request"),
            (keymap.EDIT_LABELS,
             "Edit the labels of this pull request"),
            (keymap.MERGE_PR,
             "Merge this pull request"),
            (keymap.APPROVE_WORKFLOW_RUNS,
             "Approve pending GitHub Actions workflow runs"),
            ]

    def help(self):
        key = self.app.config.keymap.formatKeys
        commands = self.getCommands()
        ret = [(c[0], key(c[0]), c[1]) for c in commands]
        for k in self.app.config.reviewkeys.values():
            if k.get('description'):
                action = k['description']
            else:
                action = k['approval']
                if k.get('message'):
                    action = action + ": " + k.get('message')
            ret.append(('', keymap.formatKey(k['key']), action))
        return ret

    def getCustomCommandContext(self):
        return {
            'repository': self.repository_name,
            'number': str(self.pr_number),
            'branch': self.pr_branch or '',
            'author': self.pr_author or '',
            'sha': self.pr_sha or '',
            'title': self.pr_title or '',
            'url': self.pr_url or '',
            'repo_path': os.path.join(self.app.config.git_root,
                                      self.repository_name),
        }

    def __init__(self, app, pr_key):
        super().__init__(mywid.ListBoxPile([]))
        self.log = logging.getLogger('hubtty.view.pull_request')
        self.app = app
        self.searchInit()
        self._highlighted_widgets = set()
        self._search_width = None
        self.pr_key = pr_key
        self.commit_rows = {}
        self.message_rows = {}
        self.first_commit_key = None
        self.last_commit_key = None
        self.hide_comments = True
        self.marked_seen = False
        self.author_label = mywid.TextButton('', on_press=self.searchAuthor)
        self.repository_label = mywid.TextButton('', on_press=self.searchRepository)
        self.branch_label = mywid.SearchableText('', wrap='clip')
        self.labels_label = mywid.HyperText('')
        self.created_label = mywid.SearchableText('', wrap='clip')
        self.updated_label = mywid.SearchableText('', wrap='clip')
        self.status_label = mywid.SearchableText('', wrap='clip')
        self.permalink_label = mywid.TextButton('', on_press=self.openPermalink)
        self.md = markdown.Renderer(self.app)
        pr_info = []
        pr_info_map={'pr-data': 'focused-pr-data'}
        for l, v in [("Author", urwid.Padding(urwid.AttrMap(self.author_label, None,
                                                           focus_map=pr_info_map),
                                             width='pack')),
                     ("Repository", urwid.Padding(urwid.AttrMap(self.repository_label, None,
                                                           focus_map=pr_info_map),
                                             width='pack')),
                     ("Branch", self.branch_label),
                     ("Labels", self.labels_label),
                     ("Created", self.created_label),
                     ("Updated", self.updated_label),
                     ("Status", self.status_label),
                     ("Permalink", urwid.Padding(urwid.AttrMap(self.permalink_label, None,
                                                               focus_map=pr_info_map),
                                                 width='pack')),
                     ]:
            row = urwid.Columns([(12, mywid.SearchableText(('pr-header', l), wrap='clip')), v])
            pr_info.append(row)
        pr_info = urwid.Pile(pr_info)
        self.pr_description = PrDescriptionBox(app, self.md)
        self.depends_on = urwid.Pile([])
        self.depends_on_rows = {}
        self.needed_by = urwid.Pile([])
        self.needed_by_rows = {}
        self.related_prs = urwid.Pile([self.depends_on, self.needed_by])
        self.check_results = mywid.HyperText('') # because it scrolls better than a table
        self.results_cell = _PullRequestGridCell(self.check_results)
        self.grid = urwid.GridFlow([], cell_width=80, h_sep=2, v_sep=1, align='left')
        for cell in (pr_info, self.pr_description, urwid.Text('')):
            self.grid.contents.append((_PullRequestGridCell(cell), self.grid.options('pack')))
        self.grid.contents.append((self.results_cell, self.grid.options('pack')))
        self.listbox = PullRequestListBox(mywid.IndexedListWalker([]), wheel='view')
        self._w.contents.append((self.app.header, ('pack', 1)))
        self._w.contents.append((urwid.Divider(), ('pack', 1)))
        self._w.contents.append((_PullRequestScrollBar(self.listbox, self.app), ('weight', 1)))
        self._w.focus_position = 2

        self.listbox.body.append(self.grid)
        self.listbox.body.append(urwid.Divider())
        self.listbox.body.append(self.related_prs)
        self.listbox.body.append(urwid.Divider())
        self.listbox_patchset_start = len(self.listbox.body)

        self.checkGitRepo()
        self.refresh()
        self.listbox.set_focus(0)
        if self.pr_description.selectable():
            self.grid.focus_position = 1

    def checkGitRepo(self):
        missing_commits = set()
        pr_number = None
        pr_id = None
        shas = set()
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            pr_repository_name = pr.repository.name
            pr_number = pr.number
            pr_id = pr.pr_id
            for commit in pr.commits:
                shas.add(commit.parent)
                shas.add(commit.sha)
        shas.discard(gitrepo.EMPTY_TREE_SHA)
        repo = gitrepo.get_repo(pr_repository_name, self.app.config)
        missing_commits = repo.checkCommits(shas)
        if missing_commits:
            if self.app.sync.offline:
                raise hubtty.view.DisplayError("Git commits not present in local repository")
            self.app.log.warning("Missing some commits for pull request %s %s",
                pr_number, missing_commits)
            task = sync.SyncPullRequestTask(pr_id, force_fetch=True,
                                       priority=sync.HIGH_PRIORITY)
            self.app.sync.submitTask(task)
            succeeded = task.wait(300)
            if not succeeded:
                raise hubtty.view.DisplayError("Git commits not present in local repository")

    def interested(self, event):
        if not ((isinstance(event, sync.PullRequestAddedEvent) and
                 self.pr_key in event.related_pr_keys)
                or
                (isinstance(event, sync.PullRequestUpdatedEvent) and
                 self.pr_key in event.related_pr_keys)):
            self.log.debug("Ignoring refresh pull request due to event %s", event)
            return False
        self.log.debug("Refreshing pull request due to event %s", event)
        return True

    def refresh(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key, lazy=False)
            # When we first open the pr, update its last_seen time.
            if not self.marked_seen:
                pr.last_seen = datetime.datetime.utcnow()
                self.marked_seen = True
            self.pending_edit_message = pr.pending_edit_message or ''
            reviewed = hidden = starred = held = ''
            if pr.reviewed:
                reviewed = ' (reviewed)'
            if pr.hidden:
                hidden = ' (hidden)'
            if pr.starred:
                starred = '* '
            if pr.held:
                held = ' (held)'
            self.title = '{}Pull request {}{}{}{}'.format(starred, pr.number, reviewed,
                                                hidden, held)
            self.app.status.update(title=self.searchTitle())
            self.repository_key = pr.repository.key
            self.repository_name = pr.repository.name
            self.pr_rest_id = pr.pr_id
            self.pr_number = pr.number
            self.pr_branch = pr.branch
            self.pr_author = pr.author_name
            self.pr_title = pr.title
            self.pr_url = str(pr.html_url)
            self.pr_sha = pr.commits[-1].sha
            if pr.author:
                self.author_login = pr.author.username
            else:
                self.author_login = None

            if pr.author.email:
                author_string = '{} <{}>'.format(pr.author_name,
                                             pr.author.email)
            else:
                author_string = pr.author_name
            self.author_label.text.set_text(('pr-data', author_string))
            self.repository_label.text.set_text(('pr-data', pr.repository.name))
            self.branch_label.set_text(('pr-data', pr.branch))
            label_buttons = []
            for x in pr.labels:
                if label_buttons:
                    label_buttons.append(', ')
                label_name = "label_" + str(x.id)
                link = mywid.Link(x.name, label_name, 'focused-pr-data')
                urwid.connect_signal(
                    link, 'selected',
                    lambda link, x=x: self.searchLabel(x.name))
                label_buttons.append(link)
            self.labels_label.set_text(('pr-data', label_buttons or ''))
            self.created_label.set_text(('pr-data', str(self.app.time(pr.created))))
            self.updated_label.set_text(('pr-data', str(self.app.time(pr.updated))))
            stat = pr.draft and ('state-draft', 'Draft') or pr.state
            self.status_label.set_text(('pr-data', stat))
            self.permalink_url = str(pr.html_url)
            self.permalink_label.text.set_text(('pr-data', self.permalink_url))
            self.pr_description.set_description(pr.title, pr.body, self.repository_name)

            self.grid.contents[2] = (_PullRequestGridCell(_build_approval_grid(self.app, pr)),
                                     self.grid.options('pack'))

            # self.refreshDependencies(session, pr)

            repo = gitrepo.get_repo(pr.repository.name, self.app.config)
            # The listbox has both commits and messages in it (and
            # may later contain the vote table and pull request header), so
            # keep track of the index separate from the loop.
            listbox_index = self.listbox_patchset_start
            self.first_commit_key = pr.commits[0].key
            for commit in pr.commits:
                self.last_commit_key = commit.key
                row = self.commit_rows.get(commit.key)
                if not row:
                    row = CommitRow(self.app, self, repo, commit)
                    self.listbox.body.insert(listbox_index, row)
                    self.commit_rows[commit.key] = row
                row.update(commit)
                # Revisions are extremely unlikely to be deleted, skip
                # that case.
                listbox_index += 1
            if len(self.listbox.body) == listbox_index:
                self.listbox.body.insert(listbox_index, urwid.Divider())
            listbox_index += 1
            # Get the set of messages that should be displayed
            display_messages = []
            result_systems = {}
            for message in pr.messages:
                if (message.commit == pr.commits[-1] and
                    message.author and message.author.name):
                    for commentlink in self.app.config.commentlinks:
                        results = commentlink.getTestResults(self.app, message.message,
                                                            context={'repository': self.repository_name})
                        if results:
                            result_system = result_systems.get(message.author.name,
                                                               collections.OrderedDict())
                            result_systems[message.author.name] = result_system
                            result_system.update(results)
                skip = False
                if self.hide_comments and message.author and message.author.username:
                    for regex in self.app.config.hide_comments:
                        if regex.match(message.author.username):
                            skip = True
                            break
                if not skip:
                    display_messages.append(message)
            # The set of message keys currently displayed
            unseen_keys = set(self.message_rows.keys())
            # Make sure all of the messages that should be displayed are
            for message in display_messages:
                row = self.message_rows.get(message.key)
                if not row:
                    box = PullRequestMessageBox(self, pr, message)
                    row = urwid.Padding(box, width=80)
                    self.listbox.body.insert(listbox_index, row)
                    self.message_rows[message.key] = row
                else:
                    unseen_keys.remove(message.key)
                    if message.draft or message.created != row.original_widget.message_created:
                        row.original_widget.refresh(pr, message)
                listbox_index += 1
            # Remove any messages that should not be displayed
            for key in unseen_keys:
                row = self.message_rows.get(key)
                self.listbox.body.remove(row)
                del self.message_rows[key]
                listbox_index -= 1
            self._updateTestResults(pr, result_systems)
        if self.search_pattern is not None:
            self.refreshSearch()

    def _add_link(self, name, url):
        link = mywid.Link('{:<40}'.format(name[:38] + (name[38:] and '…')), 'link', 'focused-link')
        if url:
            urwid.connect_signal(link, 'selected', lambda link:self.app.openURL(url))
        return link

    def _updateTestResults(self, pr, result_systems):
        text = []
        for system, results in result_systems.items():
            for job, result in results.items():
                text.append(result)

        # Add check results
        commit = pr.commits[-1]
        for check in commit.checks:
            if not (check.url or check.message):
                continue
            # link check name/url, color result, in time
            color = 'check-%s' % check.state
            result = (color, check.message[:39] + (check.message[39:] and '…'))
            line = [self._add_link(check.name, check.url), result]
            if check.finished and check.started and check.state not in ('skipped', 'cancelled'):
                line.append(' in %s' % (check.finished-check.started))
            line.append('\n')
            text.append(line)

        self.check_results.set_text(text)
        if self.grid.focus is self.results_cell and not self.check_results.selectable():
            self.grid.focus_position = 1 if self.pr_description.selectable() else 0

    def _updateDependenciesWidget(self, prs, widget, widget_rows, header):
        if not prs:
            if len(widget.contents) > 0:
                widget.contents[:] = []
            return

        if len(widget.contents) == 0:
            widget.contents.append((urwid.Text(('table-header', header)),
                                    widget.options()))

        unseen_keys = set(widget_rows.keys())
        i = 1
        for key, title in prs.items():
            row = widget_rows.get(key)
            if not row:
                row = urwid.AttrMap(urwid.Padding(PullRequestButton(self, key, title), width='pack'),
                                    'link', focus_map={None: 'focused-link'})
                row = (row, widget.options('pack'))
                widget.contents.insert(i, row)
                if not widget.selectable():
                    widget.focus_position = i
                if not self.related_prs.selectable():
                    self.related_prs.focus = widget
                widget_rows[key] = row
            else:
                row[0].original_widget.original_widget.set_label(title)
                unseen_keys.remove(key)
            i += 1
        for key in unseen_keys:
            row = widget_rows[key]
            widget.contents.remove(row)
            del widget_rows[key]

    def refreshDependencies(self, session, pr):
        commit = pr.commits[-1]

        # Handle depends-on
        parents = {}
        parent = pr.getCommitBySha(commit.parent)
        if parent:
            title = parent.pull_request.title
            show_merged = False
            if parent != parent.pull_request.commits[-1]:
                title += ' [OUTDATED]'
                show_merged = True
            if parent.pull_request.state == 'closed' and not parent.pull_request.merged:
                title += ' [CLOSED]'
            if show_merged or parent.pull_request.merged:
                parents[parent.pull_request.key] = title
        self._updateDependenciesWidget(parents,
                                       self.depends_on, self.depends_on_rows,
                                       header='Depends on:')

        # Handle needed-by
        children = {}
        children.update((r.pull_request.key, r.pull_request.title)
                        for r in session.getCommitsByParent([commit.sha for commit in pr.commits])
                        if (r.pull_request.state == 'open' and r == r.pull_request.commits[-1]))
        self._updateDependenciesWidget(children,
                                       self.needed_by, self.needed_by_rows,
                                       header='Needed by:')


    def toggleReviewed(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            pr.reviewed = not pr.reviewed
            self.app.repository_cache.clear(pr.repository)

    def toggleHidden(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            pr.hidden = not pr.hidden
            self.app.repository_cache.clear(pr.repository)

    def toggleStarred(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            pr.starred = not pr.starred
            self.app.repository_cache.clear(pr.repository)

    def toggleHeld(self):
        return self.app.toggleHeldPullRequest(self.pr_key)

    @staticmethod
    def _searchableText(widget):
        match widget:
            case mywid.SearchableText():
                yield widget
            case urwid.Pile() | urwid.Columns() | urwid.GridFlow():
                for child, _ in widget.contents:
                    yield from PullRequestView._searchableText(child)
            case urwid.WidgetDecoration():
                yield from PullRequestView._searchableText(widget.original_widget)
            case urwid.WidgetWrap():
                yield from PullRequestView._searchableText(widget._w)

    @staticmethod
    def _visibleSearchAnchors(widget, layout_marker, width):
        if layout_marker is None:
            return {}
        col, _, (cols, layout) = layout_marker
        left, right = max(0, -col), min(cols, width - col)
        if left >= right:
            return {}
        text, _ = widget.get_text()
        # Use the same clipping as the text canvas, ignoring inserted ellipses
        # and padding. These segments have no visible source text.
        visible = []
        for line in layout:
            for part in trim_line(line, text, left, right):
                segment = LayoutSegment(part)
                if segment.end is not None:
                    visible.append((segment.offs, segment.end))

        anchors = {}
        index = 0
        for start, end in widget.search_spans:
            while index < len(visible) and visible[index][1] <= start:
                index += 1
            if index < len(visible) and visible[index][0] < end:
                anchors[start] = max(start, visible[index][0])
        return anchors

    def findSearchResults(self):
        results = []
        highlighted = set()
        current_widget, current_offset = self.last_search_result or (None, None)
        width = self._search_width
        for position, row in enumerate(self.listbox.body):
            candidates = []
            for widget in self._searchableText(row):
                offset = current_offset if widget is current_widget else None
                if widget.search(self.search_pattern, mywid.SEARCH_RESULT, offset):
                    candidates.append(widget)
            clipped = {widget for widget in candidates if widget.wrap in ('clip', 'ellipsis')}
            layouts = self.listbox.searchLayouts(width, position, clipped) if width and clipped else {}
            for widget in candidates:
                if widget in clipped and width is not None:
                    anchors = self._visibleSearchAnchors(widget, layouts.get(widget), width)
                else:
                    anchors = {start: start for start, _ in widget.search_spans}
                if widget is current_widget and current_offset not in anchors:
                    self.last_search_result = None
                    if anchors:
                        widget.search(self.search_pattern, mywid.SEARCH_RESULT)
                if anchors:
                    highlighted.add(widget)
                    results.extend((position, widget, start, anchor) for start, anchor in anchors.items())
                else:
                    widget.search(None, mywid.SEARCH_RESULT)
        for widget in self._highlighted_widgets - highlighted:
            widget.search(None, mywid.SEARCH_RESULT)
        self._highlighted_widgets = highlighted
        return results

    def highlightSearchResult(self, result, current):
        widget, offset = result
        return widget.search(self.search_pattern, mywid.SEARCH_RESULT, offset if current else None)

    def searchResultKey(self, result):
        return result[1:3]

    def focusSearchResult(self, size, result):
        position, widget, _, anchor = result
        self.listbox.revealSearchMatch(self._w.listbox_size(size, True), position, widget, anchor)

    def searchResultPosition(self, result):
        return result[0]

    def firstSearchResultIndex(self, size, direction):
        size = self._w.listbox_size(size, True)
        if not all(size):
            return super().firstSearchResultIndex(size, direction)
        middle, _, _ = self.listbox.calculate_visible(size, focus=True)
        view_offset, _, position, _, _ = middle
        matches = [(i, widget, anchor) for i, (pos, widget, _, anchor) in enumerate(self.results)
                   if pos == position]
        if matches:
            layouts = self.listbox.searchLayouts(size[0], position, {widget for _, widget, _ in matches})
            edge = 0 if direction > 0 else size[1] - 1
            ordered = matches if direction > 0 else reversed(matches)
            for widget, group in groupby(ordered, key=lambda match: match[1]):
                if widget not in layouts:
                    continue
                _, origin, (_, layout) = layouts[widget]
                text, _ = widget.get_text()
                entries = list(group)

                def match_row(match):
                    return direction * (view_offset + origin + calc_coords(text, layout, match[2])[1])

                index = bisect_left(entries, direction * edge, key=match_row)
                if index < len(entries):
                    return entries[index][0]
        return self.firstSearchResultAtPosition(position + direction, direction)

    def _updateSearchWidth(self, size, focus):
        width = self._w.listbox_size(size, focus)[0]
        if width != self._search_width:
            self._search_width = width
            if self.search_pattern is not None:
                self.refreshSearch(update_status=self.app.frame.body is self)

    def render(self, size, focus=False):
        self._updateSearchWidth(size, focus)
        return super().render(size, focus)

    def mouse_event(self, size, event, button, col, row, focus):
        self._updateSearchWidth(size, focus)
        handled = super().mouse_event(size, event, button, col, row, focus)
        if (handled and button == urwid.MouseButton.LEFT and self.search_pattern is not None
                and self.app.frame.body is self):
            self.refreshSearch()
        return handled

    def keypress(self, size, key):
        self._updateSearchWidth(size, True)
        if self.searchKeypress(size, key):
            return None
        if not self.app.input_buffer:
            activation = urwid.command_map[key] == keymap.ACTIVATE
            key = super().keypress(size, key)
            if (key is None and activation and self.search_pattern is not None
                    and self.app.frame.body is self):
                self.refreshSearch()
        keys = self.app.input_buffer + [key]
        commands = self.app.config.keymap.getCommands(keys)
        if self.handleSearchCommands(commands, size):
            self.app.clearInputBuffer()
            return None
        if keymap.TOGGLE_REVIEWED in commands:
            self.toggleReviewed()
            self.refresh()
            return None
        if keymap.TOGGLE_HIDDEN in commands:
            self.toggleHidden()
            self.refresh()
            return None
        if keymap.TOGGLE_STARRED in commands:
            self.toggleStarred()
            self.refresh()
            return None
        if keymap.TOGGLE_HELD in commands:
            self.toggleHeld()
            self.refresh()
            return None
        if keymap.REVIEW in commands:
            row = self.commit_rows[self.last_commit_key]
            row.review_button.openReview()
            return None
        if keymap.DIFF in commands:
            if self.app.config.diff_default == 'full':
                self.openFullDiff()
            else:
                row = self.commit_rows[self.first_commit_key]
                row.diff(None)
            return None
        if keymap.INTERDIFF in commands:
            self.openInterdiffDialog()
            return None
        if keymap.SEARCH_RESULTS in commands:
            widget = self.app.findPullRequestList()
            if widget:
                self.app.backScreen(widget)
            return None
        if ((keymap.NEXT_PR in commands) or
            (keymap.PREV_PR in commands)):
            self.app.clearInputBuffer()
            widget = self.app.findPullRequestList()
            if widget:
                if keymap.NEXT_PR in commands:
                    new_pr_key = widget.getNextPullRequestKey(self.pr_key)
                else:
                    new_pr_key = widget.getPrevPullRequestKey(self.pr_key)
                if new_pr_key:
                    try:
                        view = PullRequestView(self.app, new_pr_key)
                        self.app.changeScreen(view, push=False)
                    except hubtty.view.DisplayError as e:
                        self.app.error(e.message)
            return None
        if keymap.TOGGLE_HIDDEN_COMMENTS in commands:
            self.hide_comments = not self.hide_comments
            self.refresh()
            return None
        if keymap.CLOSE_PR in commands:
            self.closePullRequest()
            return None
        if keymap.EDIT_PULL_REQUEST in commands:
            self.editPullRequest()
            return None
        if keymap.REBASE_PR in commands:
            self.rebasePullRequest()
            return None
        if keymap.REOPEN_PR in commands:
            self.reopenPullRequest()
            return None
        if keymap.REFRESH in commands:
            self.app.sync.submitTask(
                sync.SyncPullRequestTask(self.pr_rest_id, priority=sync.HIGH_PRIORITY))
            self.app.status.update()
            return None
        if keymap.MERGE_PR in commands:
            self.mergePullRequest()
            return None
        if keymap.APPROVE_WORKFLOW_RUNS in commands:
            self.approveWorkflowRuns()
            return None
        if keymap.EDIT_LABELS in commands:
            self.editLabels()
            return None
        if key in self.app.config.reviewkeys:
            self.reviewKey(self.app.config.reviewkeys[key])
            return None
        return key

    def diff(self, commit_key, old_commit_key=None, base_sha=None):
        if self.app.config.diff_view == 'unified':
            screen = view_unified_diff.UnifiedDiffView(
                self.app, commit_key,
                old_commit_key=old_commit_key, base_sha=base_sha)
        else:
            screen = view_side_diff.SideDiffView(
                self.app, commit_key,
                old_commit_key=old_commit_key, base_sha=base_sha)
        self.app.changeScreen(screen)

    def openFullDiff(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            base_sha = pr.commits[0].parent
            last_commit_key = pr.commits[-1].key
        self.diff(last_commit_key, base_sha=base_sha)

    def openInterdiffDialog(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            if not pr.commits:
                self.app.error('No commits synced for this pull request')
                return
            dialog = InterdiffDialog(self.app, pr)
        urwid.connect_signal(dialog, 'cancel',
            lambda button: self.app.backScreen())
        urwid.connect_signal(dialog, 'diff',
            lambda button: self.doInterdiff(dialog))
        self.app.popup(dialog,
                       relative_width=60, relative_height=50,
                       min_width=40, min_height=12)

    def doInterdiff(self, dialog):
        if not dialog.validate():
            self.app.error('"From" must be before "To"')
            return
        old_commit_key, new_commit_key, base_sha = dialog.getValues()
        self.app.backScreen()
        self.diff(new_commit_key, old_commit_key=old_commit_key,
                  base_sha=base_sha)

    def closePullRequest(self):
        self._closeReopenPullRequest('closed')

    def reopenPullRequest(self):
        self._closeReopenPullRequest('open')

    def _closeReopenPullRequest(self, state):
        dialog = CloseReopenDialog(self.app, state, self.pending_edit_message)
        urwid.connect_signal(dialog, 'cancel', lambda button: self.app.backScreen())
        urwid.connect_signal(dialog, 'save', lambda button:
                             self.doCloseReopenPullRequest(dialog, state))
        dialog.open()

    def doCloseReopenPullRequest(self, dialog, state):
        pr_key = None
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            pr.state = state
            pr.pending_edit = True
            pr.pending_edit_message = dialog.entry.edit_text
            pr_key = pr.key
        self.app.sync.submitTask(
            sync.EditPullRequestTask(pr_key, priority=sync.HIGH_PRIORITY))
        self.app.backScreen()
        self.refresh()

    def editPullRequest(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            dialog = EditPullRequestDialog(self.app, pr)
        urwid.connect_signal(dialog, 'cancel',
                    lambda button: self.app.backScreen())
        urwid.connect_signal(dialog, 'save', lambda button:
                                 self.doEditPullRequest(dialog))
        dialog.open()

    def doEditPullRequest(self, dialog):
        pr_key = None
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            pr.title = dialog.pr_title.edit_text
            pr.body = dialog.pr_description.edit_text
            pr.pending_edit = True
            pr_key = pr.key
        self.app.sync.submitTask(
            sync.EditPullRequestTask(pr_key, priority=sync.HIGH_PRIORITY))
        self.app.backScreen()
        self.refresh()

    def rebasePullRequest(self):
        dialog = mywid.YesNoDialog('Rebase pull request',
                                   'Perform a remote rebase of this pull request?')
        urwid.connect_signal(dialog, 'no', self.app.backScreen)
        urwid.connect_signal(dialog, 'yes', self.doRebasePullRequest)
        self.app.popup(dialog)

    def doRebasePullRequest(self, button=None):
        pr_key = None
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            pr.pending_rebase = True
            pr_key = pr.key
        self.app.sync.submitTask(
            sync.RebasePullRequestTask(pr_key, priority=sync.HIGH_PRIORITY))
        self.app.backScreen()
        self.refresh()

    def mergePullRequest(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            dialog = MergeDialog(self.app, pr)
        urwid.connect_signal(dialog, 'cancel',
                    lambda button: self.app.backScreen())
        urwid.connect_signal(dialog, 'merge', lambda button:
                                 self.doMergePullRequest(dialog))
        dialog.open()

    def doMergePullRequest(self, dialog):
        pending_merge = None

        strategy, title, message = dialog.getValues()

        if not strategy:
            self.app.backScreen()
            return

        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)

            if not (pr.canMerge() or pr.canEnqueue()):
                error_dialog = mywid.MessageDialog('Error', 'You cannot merge this pull request.')
                urwid.connect_signal(error_dialog, 'close',
                    lambda button: self.app.backScreen())
                self.app.popup(error_dialog)
                return

            sha = pr.commits[-1].sha
            pending_merge = pr.createPendingMerge(sha, strategy,
                    commit_title=title, commit_message=message)

        if pending_merge:
            self.app.sync.submitTask(
                    sync.SendMergeTask(pending_merge.key, priority=sync.HIGH_PRIORITY))

        self.app.backScreen()
        self.refresh()

    def approveWorkflowRuns(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            if not pr.commits:
                return
            pending = [c for c in pr.commits[-1].checks
                      if c.state == 'action_required' and c.run_id]
            count = len(pending)
            max_shown = 3
            if count > max_shown:
                names = ', '.join(c.name for c in pending[:max_shown])
                names += ', and %d more' % (count - max_shown)
            else:
                names = ', '.join(c.name for c in pending)

        if not count:
            info_dialog = mywid.MessageDialog(
                'Approve workflow runs',
                'No workflow runs pending approval.')
            urwid.connect_signal(info_dialog, 'close',
                lambda button: self.app.backScreen())
            self.app.popup(info_dialog)
            return

        dialog = mywid.YesNoDialog(
            'Approve workflow runs',
            'Approve %d pending workflow run(s) (%s)?' % (count, names))
        urwid.connect_signal(dialog, 'no', self.app.backScreen)
        urwid.connect_signal(dialog, 'yes', self.doApproveWorkflowRuns)
        self.app.popup(dialog)

    def doApproveWorkflowRuns(self, button=None):
        self.app.sync.submitTask(
            sync.ApproveWorkflowRunsTask(self.pr_key, priority=sync.HIGH_PRIORITY))
        self.app.backScreen()
        self.refresh()

    def editLabels(self):
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            dialog = EditLabelsDialog(self.app, pr)
        urwid.connect_signal(dialog, 'save',
            lambda button: self.closeEditLabels(dialog, True))
        urwid.connect_signal(dialog, 'cancel',
            lambda button: self.closeEditLabels(dialog, False))
        self.app.popup(dialog)

    def closeEditLabels(self, dialog, save):
        if save:
            pr_key = None
            labels_to_set = [ cb.label for cb in dialog.labels_checkboxes if cb.state ]
            with self.app.db.getSession() as session:
                pr = session.getPullRequest(self.pr_key)
                for label in pr.repository.labels:
                    if label.name in labels_to_set and label not in pr.labels:
                        pr.addLabel(label)
                    if label.name not in labels_to_set and label in pr.labels:
                        pr.removeLabel(label)
                pr.pending_labels = True
                pr_key = pr.key
            self.app.sync.submitTask(
                sync.SetLabelsTask(pr_key, priority=sync.HIGH_PRIORITY))
        self.app.backScreen()
        self.refresh()

    def openPermalink(self, widget):
        self.app.openURL(self.permalink_url)

    def searchAuthor(self, widget):
        if self.author_login:
            self.app.doSearch(f"state:open author:{self.author_login}")

    def searchRepository(self, widget):
        self.app.doSearch(f"state:open repo:{self.repository_name}")

    def searchLabel(self, name):
        self.app.doSearch(f"state:open repo:{self.repository_name} label:{name}")

    def reviewKey(self, reviewkey):
        approval = reviewkey.get('approval', 'COMMENT')
        self.app.log.debug("Reviewkey %s with approval %s" %
                           (reviewkey['key'], approval))
        row = self.commit_rows[self.last_commit_key]
        message = reviewkey.get('message', '')
        merge = reviewkey.get('merge', False)
        upload = not reviewkey.get('draft', False)
        self.saveReview(row.commit_key, approval, message, upload, merge)

    def saveReview(self, commit_key, approval, message, upload, merge):
        message_keys = self.app.saveReviews([commit_key], approval,
                                            message, upload, merge)
        if upload:
            for message_key in message_keys:
                self.app.sync.submitTask(
                    sync.UploadReviewTask(message_key, priority=sync.HIGH_PRIORITY))
        self.refresh()
        if self.app.config.close_pr_on_review:
            self.app.backScreen()
