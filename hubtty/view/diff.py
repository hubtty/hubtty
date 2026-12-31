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

import datetime
import logging
import os
from functools import partial

import urwid

from hubtty import gitrepo
from hubtty import keymap
from hubtty import markdown
from hubtty import mywid
from hubtty import sync
from hubtty.generated import GeneratedFileFilter


def apply_commentlinks(app, markup, context):
    for commentlink in app.config.commentlinks:
        markup = commentlink.run(app, markup, context)
    return markup


def _group_comment_replies(comments):
    """Group replies with visible top-level comments in one diff location."""
    replies = {comment['id']: [] for _, comment in comments
               if comment['id'] is not None and comment['in_reply_to'] is None}
    standalone = []
    for key, comment in comments:
        parent_id = comment['in_reply_to']
        if parent_id in replies:
            replies[parent_id].append((key, dict(comment, indent_reply=True)))
        else:
            standalone.append((key, comment))

    ordered = []
    for key, comment in standalone:
        ordered.append((key, comment))
        ordered.extend(replies.get(comment['id'], ()))
    return ordered


def _comment_header(app, comment, *, inline=True):
    """Return the author + date header markup for a comment dict."""
    author = comment['author']
    created = comment.get('created')
    if comment.get('is_own'):
        name_style = 'pr-message-own-name'
        date_style = 'pr-message-own-header'
    else:
        name_style = 'pr-message-name'
        date_style = 'pr-message-header'
    header = [(name_style, author)]
    if created is not None:
        date_str = app.time(created).strftime('%Y-%m-%d %H:%M')
        header.append((date_style, f' ({date_str})'))
    header.append(('comment', ': ' if inline else ':'))
    return header


def _wrap_with_border(content_widget, indent_reply=False):
    """Wrap a comment content widget with a full-height left border.

    Uses ``urwid.SolidFill`` so the border spans every row of the
    comment, including wrapped lines. Grouped replies get extra left
    padding to indent them under their parent.
    """
    border = urwid.AttrMap(urwid.SolidFill(' '), 'comment-border')
    cols = [(1, border)]
    box_cols = [0]
    if indent_reply:
        indent = urwid.AttrMap(urwid.SolidFill(' '), 'comment')
        cols = [(2, indent), (1, border)]
        box_cols = [0, 1]
    cols.append(urwid.Padding(content_widget, left=1))
    return urwid.Columns(cols, box_columns=box_cols)


def build_comment_widget(app, comment, md=None, repository_name=None):
    """Build a urwid widget for a diff inline comment.

    *comment* is either a plain string (draft) or a dict with
    ``'author'``, ``'body'``, and optionally ``'created'``,
    ``'is_own'``, and ``'indent_reply'`` keys (non-draft).  Returns a
    widget suitable for embedding in a ``Columns`` row.

    A full-height coloured border is drawn on the left edge of the
    comment.  Replies grouped under a visible parent are indented.

    An optional *md* ``markdown.Renderer`` instance can be passed to
    avoid creating a new parser for every call.  *repository_name* is
    used as context for commentlink processing.
    """
    if isinstance(comment, str):
        return urwid.AttrMap(urwid.Text(comment), 'comment')

    body = comment['body']
    indent_reply = comment.get('indent_reply', False)
    if md is None:
        md = markdown.Renderer(app)
    context = ({'repository': repository_name}
               if repository_name else None)
    transform = partial(apply_commentlinks, app, context=context)
    segments = md.render_structured(body, code_line_transform=transform)
    starts_with_text = segments[0][0] == 'text'
    header = _comment_header(app, comment, inline=starts_with_text)
    if starts_with_text:
        header = transform(header + list(segments[0][1]))
        segments = segments[1:]

    content = mywid.HyperText(header)
    if segments:
        widgets = [content]
        widgets.extend(markdown.build_segment_widgets(segments, transform))
        content = urwid.Pile(widgets)
    return _wrap_with_border(urwid.AttrMap(content, 'comment'), indent_reply)


class LineContext:
    def __init__(self, old_file_key, new_file_key,
                 old_fn, new_fn, old_ln, new_ln,
                 header=False):
        self.old_file_key = old_file_key
        self.new_file_key = new_file_key
        self.old_fn = old_fn
        self.new_fn = new_fn
        self.old_ln = old_ln
        self.new_ln = new_ln
        self.header = header

class BaseDiffCommentEdit(urwid.Columns):
    pass

class BaseDiffComment(urwid.Columns):
    pass

class BaseDiffLine(urwid.Button):
    def selectable(self):
        return True

    def search(self, search, attribute):
        pass

class BaseFileHeader(urwid.Button):
    def selectable(self):
        return True

    def search(self, search, attribute):
        pass

class BaseFileReminder(urwid.WidgetWrap):
    pass

class DiffContextButton(urwid.WidgetWrap):
    def selectable(self):
        return True

    def __init__(self, view, diff, chunk):
        focus_map={'context-button':'focused-context-button'}
        buttons = [urwid.Button(('context-button', "Expand previous 10"),
                                on_press=self.prev),
                   urwid.Button(('context-button', "Expand"),
                                on_press=self.all),
                   urwid.Button(('context-button', "Expand next 10"),
                                on_press=self.next)]
        self._buttons = buttons
        buttons = [('pack', urwid.AttrMap(b, None, focus_map=focus_map)) for b in buttons]
        buttons = urwid.Columns([urwid.Text('')] + buttons + [urwid.Text('')],
                                dividechars=4)
        buttons = urwid.AttrMap(buttons, 'context-button')
        super().__init__(buttons)
        self.view = view
        self.diff = diff
        self.chunk = chunk
        self.update()

    def update(self):
        self._buttons[1].set_label("Expand %s lines of context" %
                                   (len(self.chunk.lines)),)

    def prev(self, button):
        self.view.expandChunk(self.diff, self.chunk, from_start=10)

    def all(self, button):
        self.view.expandChunk(self.diff, self.chunk, expand_all=True)

    def next(self, button):
        self.view.expandChunk(self.diff, self.chunk, from_end=-10)

class DiffCommitEntry(urwid.WidgetWrap):
    """An expandable commit entry for the diff view's commit summary."""
    _focus_map = {
        'commit-name': 'focused-commit-name',
        'commit-sha': 'focused-commit-sha',
    }

    def __init__(self, app, sha, message, repository_name=None):
        subject = message.split('\n')[0]
        self.title = mywid.TextButton(
            [('commit-sha', '  ' + sha[0:7]),
             ('commit-name', ' ' + subject)],
            on_press=self.expandContract)
        self.title._w = urwid.AttrMap(
            self.title.text, None, focus_map=self._focus_map)
        # Build the detail body: rendered commit message or placeholder.
        body_text = message.split('\n', 1)[1].rstrip() if '\n' in message else ''
        if body_text:
            md = markdown.Renderer(app)
            context = {'repository': repository_name} if repository_name else None
            transform = partial(apply_commentlinks, app, context=context)
            segments = md.render_structured(
                body_text, code_line_transform=transform, collapse_details=False)
            widgets = markdown.build_segment_widgets(segments, transform)
            body_content = widgets[0] if len(widgets) == 1 else urwid.Pile(widgets)
        else:
            body_content = urwid.Text(('md-emphasis', 'Empty commit message'))
        self.body = urwid.Padding(body_content, left=10)
        self.pile = urwid.Pile([self.title])
        super().__init__(self.pile)
        self.expanded = False

    def expandContract(self, button):
        if self.expanded:
            self.pile.contents.pop()
            self.expanded = False
        else:
            self.pile.contents.append((self.body, ('pack', None)))
            self.expanded = True


class BaseDiffView(urwid.WidgetWrap, mywid.Searchable):
    def getCommands(self):
        return [
            (keymap.ACTIVATE,
             "Add an inline comment"),
        ] + ([
            (keymap.NEXT_COMMIT,
             "Diff the next commit"),
            (keymap.PREV_COMMIT,
             "Diff the previous commit"),
        ] if not self._multi_commit else []) + [
            (keymap.INTERACTIVE_SEARCH,
             "Interactive search"),
            (keymap.NEXT_SEARCH_RESULT,
             "Jump to the next search match"),
            (keymap.PREV_SEARCH_RESULT,
             "Jump to the previous search match"),
            (keymap.TOGGLE_DIFF_VIEW,
             "Toggle between unified and side-by-side diff"),
            (keymap.TOGGLE_GENERATED_FILES,
             "Toggle diff content of generated files"),
            (keymap.INTERDIFF,
             "Select commit range to diff"),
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
            'sha': self.sha,
            'repo_path': os.path.join(self.app.config.git_root,
                                      self.repository_name),
        }

    def __init__(self, app, new_commit_key, old_commit_key=None,
                 base_sha=None):
        super().__init__(mywid.ListBoxPile([]))
        self.log = logging.getLogger('hubtty.view.diff')
        self.app = app
        self.old_commit_key = old_commit_key
        self.new_commit_key = new_commit_key
        self._explicit_base_sha = base_sha
        self.hide_generated = app.config.hide_generated_files
        self._init()

    def _init(self):
        del self._w.contents[:]
        self.searchInit()
        self._search_results_dirty = True
        with self.app.db.getSession() as session:
            new_commit = session.getCommit(self.new_commit_key)
            old_comments = []
            new_comments = []
            self.old_file_keys = {}
            self.new_file_keys = {}
            if self._explicit_base_sha is not None:
                old_commit = None
                self.base_sha = self._explicit_base_sha
                show_old_commit = False
                # Use the new commit's file info for old-side lookup,
                # same as the single-commit case.
                for f in new_commit.files:
                    if f.old_path:
                        self.old_file_keys[f.old_path] = f.key
                    else:
                        self.old_file_keys[f.path] = f.key
            elif self.old_commit_key is not None:
                old_commit = session.getCommit(self.old_commit_key)
                self.base_sha = old_commit.sha
                for f in old_commit.files:
                    old_comments += f.comments
                    self.old_file_keys[f.path] = f.key
                show_old_commit = True
            else:
                old_commit = None
                self.base_sha = new_commit.parent
                show_old_commit = False
                # The old files are the same as the new files since we
                # are diffing from base -> change, however, we should
                # use the old file names for file lookup.
                for f in new_commit.files:
                    if f.old_path:
                        self.old_file_keys[f.old_path] = f.key
                    else:
                        self.old_file_keys[f.path] = f.key
            repo_name = new_commit.pull_request.repository.name
            pr = new_commit.pull_request
            self._multi_commit = (self._explicit_base_sha is not None)
            if self._multi_commit:
                # Build commit summary for the range.
                self._commit_summary = []
                found_base = False
                for c in pr.commits:
                    if c.sha == self.base_sha:
                        found_base = True
                        continue
                    if not found_base:
                        continue
                    self._commit_summary.append(
                        (c.key, c.sha, c.message))
                    if c.key == self.new_commit_key:
                        break
                # If base_sha is the first commit's parent (full PR
                # diff), include all commits up to new_commit.
                if not self._commit_summary:
                    for c in pr.commits:
                        self._commit_summary.append(
                            (c.key, c.sha, c.message))
                        if c.key == self.new_commit_key:
                            break
                # If still empty (data inconsistency), include all
                # commits so we don't crash on an empty list.
                if not self._commit_summary:
                    self.log.warning(
                        "Could not find commit %s in PR commits; "
                        "showing all commits", self.new_commit_key)
                    self._commit_summary = [
                        (c.key, c.sha, c.message)
                        for c in pr.commits]
                n = len(self._commit_summary)
                # A range that resolved to a single commit is
                # effectively a normal single-commit view.
                self._multi_commit = (n > 1)
                if n == 1:
                    # Single commit in range — use the normal
                    # single-commit title format.
                    subject = self._commit_summary[0][2].split('\n')[0]
                    self.title = 'Diff of {} — {} {}'.format(
                        repo_name,
                        new_commit.sha[0:7], subject)
                    self.short_title = f'Diff of {new_commit.sha[0:7]}'
                else:
                    self.title = 'Diff of {} — {}{}'.format(
                        repo_name,
                        '{} commits'.format(n),
                        ' ({}..{})'.format(
                            self.base_sha[0:7], new_commit.sha[0:7]))
                    self.short_title = 'Diff {}..{}'.format(
                        self.base_sha[0:7], new_commit.sha[0:7])
            else:
                subject = new_commit.message.split('\n')[0]
                self._commit_summary = [
                    (new_commit.key, new_commit.sha, new_commit.message)]
                self.title = 'Diff of {} — {} {}'.format(
                    repo_name,
                    new_commit.sha[0:7], subject)
                self.short_title = f'Diff of {new_commit.sha[0:7]}'
            # Compute 1-based positions within the full PR commit list.
            all_shas = [c.sha for c in pr.commits]
            self._total_commits = len(all_shas)
            first_sha = self._commit_summary[0][1]
            last_sha = self._commit_summary[-1][1]
            try:
                self._range_start = all_shas.index(first_sha) + 1
            except ValueError:
                self._range_start = 1
            try:
                self._range_end = all_shas.index(last_sha) + 1
            except ValueError:
                self._range_end = self._total_commits
            self.pr_key = new_commit.pull_request.key
            self.repository_name = new_commit.pull_request.repository.name
            self._md = markdown.Renderer(self.app)
            self.sha = new_commit.sha
            self._files_with_comments = set()
            repo_path = os.path.join(self.app.config.git_root,
                                     self.repository_name)
            self._generated_filter = GeneratedFileFilter(
                repo_path=repo_path,
                commit_sha=self.sha,
                user_patterns=self.app.config.generated_files,
            )
            for f in new_commit.files:
                new_comments += f.current_comments
                self.new_file_keys[f.path] = f.key
                if f.current_comments or f.draft_comments:
                    self._files_with_comments.add(f.path)
                    if f.old_path:
                        self._files_with_comments.add(f.old_path)
            comment_lists = {}
            comment_filenames = set()
            for comment in new_comments:
                path = comment.file.path
                if comment.parent:
                    if old_commit:  # we're not looking at the base
                        continue
                    key = 'old'
                    if comment.file.old_path:
                        path = comment.file.old_path
                else:
                    key = 'new'
                if comment.draft:
                    key += 'draft'
                key += '-' + str(comment.line)
                key += '-' + path
                comment_list = comment_lists.get(key, [])
                if comment.draft:
                    message = comment.message
                else:
                    message = {
                        'author': comment.author.name or comment.author.username,
                        'body': comment.message,
                        'created': comment.created,
                        'in_reply_to': comment.in_reply_to,
                        'id': comment.id,
                        'is_own': self.app.isOwnAccount(comment.author),
                    }
                comment_list.append((comment.key, message))
                comment_lists[key] = comment_list
                comment_filenames.add(path)
            for comment in old_comments:
                if comment.parent:
                    continue
                path = comment.file.path
                key = 'old'
                if comment.draft:
                    key += 'draft'
                key += '-' + str(comment.line)
                key += '-' + path
                comment_list = comment_lists.get(key, [])
                if comment.draft:
                    message = comment.message
                else:
                    message = {
                        'author': comment.author.name or comment.author.username,
                        'body': comment.message,
                        'created': comment.created,
                        'in_reply_to': comment.in_reply_to,
                        'id': comment.id,
                        'is_own': self.app.isOwnAccount(comment.author),
                    }
                comment_list.append((comment.key, message))
                comment_lists[key] = comment_list
                comment_filenames.add(path)
        for key, comments in comment_lists.items():
            if key.startswith(('old-', 'new-')):
                comment_lists[key] = _group_comment_replies(comments)
        repo = gitrepo.get_repo(self.repository_name, self.app.config)
        self._w.contents.append((self.app.header, ('pack', 1)))
        self.file_reminder = self.makeFileReminder()
        self._w.contents.append((urwid.Padding(self.file_reminder, right=1), ('pack', 1)))
        lines = []  # The initial set of lines to display
        if self._commit_summary:
            if self._range_start == self._range_end:
                label = 'Commit (%d/%d):' % (
                    self._range_start, self._total_commits)
            else:
                label = 'Commits (%d-%d/%d):' % (
                    self._range_start, self._range_end,
                    self._total_commits)
            commit_label = mywid.TextButton(
                ('filename', label),
                on_press=lambda b: self.openInterdiffDialog())
            commit_label._w = urwid.AttrMap(
                commit_label.text, None,
                focus_map={None: 'focused-filename',
                           'filename': 'focused-filename'})
            lines.append(commit_label)
            single_commit = (len(self._commit_summary) == 1)
            for commit_key, sha, message in self._commit_summary:
                entry = DiffCommitEntry(
                    self.app, sha, message,
                    repository_name=self.repository_name)
                if single_commit:
                    entry.expandContract(None)
                lines.append(entry)
            lines.append(urwid.Text(''))
        self.file_diffs = [{}, {}]  # Mapping of fn -> DiffFile object (old, new)
        # this is a list of files:
        diffs = repo.diff(self.base_sha, self.sha,
                          show_old_commit=show_old_commit,
                          syntax_highlighting=self.app.config.syntax_highlighting,
                          max_highlight_size=self.app.config.max_highlight_size,
                          tab_marker=self.app.config.tab_marker)
        # Filter out synthetic /COMMIT_MSG entries that can appear in
        # combined (multi-commit) diffs.  Harmless for single-commit
        # diffs since git does not produce these entries.
        diffs = [d for d in diffs
                 if d.oldname != '/COMMIT_MSG'
                 and d.newname != '/COMMIT_MSG']
        for diff in diffs:
            comment_filenames.discard(diff.oldname)
            comment_filenames.discard(diff.newname)
        # There are comments referring to these files which do not
        # appear in the diff so we should create fake diff objects
        # that contain the full text.
        for filename in comment_filenames:
            diff = repo.getFile(self.base_sha, self.sha, filename,
                                syntax_highlighting=self.app.config.syntax_highlighting,
                                max_highlight_size=self.app.config.max_highlight_size,
                                tab_marker=self.app.config.tab_marker)
            if diff:
                diffs.append(diff)
            else:
                self.log.debug("Unable to find file %s in commit %s", filename, self.sha)
        for i, diff in enumerate(diffs):
            if i > 0:
                lines.append(urwid.Text(''))
            self.file_diffs[gitrepo.OLD][diff.oldname] = diff
            self.file_diffs[gitrepo.NEW][diff.newname] = diff
            is_gen = self._is_generated_diff(diff)
            # Show file header (with [generated] marker when applicable).
            lines.extend(self.makeFileHeader(diff, comment_lists,
                                             generated=is_gen))
            # Collapse diff content for generated files when hiding is
            # enabled, unless the file has inline comments.
            if (self.hide_generated and is_gen
                    and not self._has_comments(diff)):
                continue
            for chunk in diff.chunks:
                if chunk.context:
                    if not chunk.first:
                        lines += self.makeLines(diff, chunk.lines[:10], comment_lists)
                        del chunk.lines[:10]
                    button = DiffContextButton(self, diff, chunk)
                    chunk.button = button
                    lines.append(button)
                    if not chunk.last:
                        lines += self.makeLines(diff, chunk.lines[-10:], comment_lists)
                        del chunk.lines[-10:]
                    chunk.calcRange()
                    chunk.button.update()
                    if not chunk.lines:
                        lines.remove(button)
                else:
                    lines += self.makeLines(diff, chunk.lines, comment_lists)
        listwalker = mywid.IndexedListWalker(lines)
        self.listbox = urwid.ListBox(listwalker, wheel='view')
        self.viewport = mywid.ActivityScrollBar(self.listbox, self.app)
        self._w.contents.append((self.viewport, ('weight', 1)))
        self.old_focus = 2
        self.draft_comments = []
        self._w.focus_position = self.old_focus
        self.handleUndisplayedComments(comment_lists)
        self.app.status.update(title=self.title)

    def handleUndisplayedComments(self, comment_lists):
        # Handle comments that landed outside our default diff context
        lastlen = 0
        while comment_lists:
            comment_lists_keys = list(comment_lists.keys())
            if len(comment_lists_keys) == lastlen:
                self.log.error("Unable to display all comments: %s", comment_lists)
                return
            comment_lists_keys = list(comment_lists.keys())
            lastlen = len(comment_lists_keys)
            key = comment_lists_keys[0]
            kind, lineno, path = key.split('-', 2)
            lineno = int(lineno)
            if kind.startswith('old'):
                oldnew = gitrepo.OLD
            else:
                oldnew = gitrepo.NEW
            file_diffs = self.file_diffs[oldnew]
            if path not in file_diffs:
                self.log.error("Unable to display comment: %s", key)
                del comment_lists[key]
                continue
            diff = self.file_diffs[oldnew][path]
            for chunk in diff.chunks:
                if (chunk.range[oldnew][gitrepo.START] <= lineno and
                    chunk.range[oldnew][gitrepo.END]   >= lineno):
                    i = chunk.indexOfLine(oldnew, lineno)
                    if i < (len(chunk.lines) / 2):
                        from_start = True
                    else:
                        from_start = False
                    if chunk.first and from_start:
                        from_start = False
                    if chunk.last and (not from_start):
                        from_start = True
                    if from_start:
                        self.expandChunk(diff, chunk, comment_lists, from_start=i+10)
                    else:
                        self.expandChunk(diff, chunk, comment_lists, from_end=0-(len(chunk.lines)-i)-10)
                    break

    def expandChunk(self, diff, chunk, comment_lists={}, from_start=None, from_end=None,
                    expand_all=None):
        self.log.debug("Expand chunk %s %s %s", chunk, from_start, from_end)
        add_lines = []
        if from_start is not None:
            index = self.listbox.body.index(chunk.button)
            add_lines = chunk.lines[:from_start]
            del chunk.lines[:from_start]
        if from_end is not None:
            index = self.listbox.body.index(chunk.button)+1
            add_lines = chunk.lines[from_end:]
            del chunk.lines[from_end:]
        if expand_all:
            index = self.listbox.body.index(chunk.button)
            add_lines = chunk.lines[:]
            del chunk.lines[:]
        if add_lines:
            lines = self.makeLines(diff, add_lines, comment_lists)
            self.listbox.body[index:index] = lines
        chunk.calcRange()
        if not chunk.lines:
            self.listbox.body.remove(chunk.button)
        else:
            chunk.button.update()
        if self.search_pattern is not None:
            self.refreshSearch()

    def makeContext(self, diff, old_ln, new_ln, header=False):
        old_key = None
        new_key = None
        if not diff.old_empty:
            if diff.oldname in self.old_file_keys:
                old_key = self.old_file_keys[diff.oldname]
            elif diff.newname in self.old_file_keys:
                old_key = self.old_file_keys[diff.newname]
        if not diff.new_empty:
            new_key = self.new_file_keys.get(diff.newname)
        return LineContext(
            old_key, new_key,
            diff.oldname, diff.newname,
            old_ln, new_ln, header)

    def makeLines(self, diff, lines_to_add, comment_lists):
        raise NotImplementedError

    def makeFileHeader(self, diff, comment_lists, generated=False):
        raise NotImplementedError

    def makeFileReminder(self):
        raise NotImplementedError

    def interested(self, event):
        if not ((isinstance(event, sync.PullRequestAddedEvent) and
                 self.pr_key in event.related_pr_keys)
                or
                (isinstance(event, sync.PullRequestUpdatedEvent) and
                 self.pr_key in event.related_pr_keys)):
            #self.log.debug("Ignoring refresh diff due to event %s" % (event,))
            return False
        #self.log.debug("Refreshing diff due to event %s" % (event,))
        return True

    def refresh(self, event=None):
        #TODO
        pass

    def refreshSearch(self, update_status=True):
        super().refreshSearch(update_status)
        self._search_results_dirty = False

    def ensureSearchResults(self):
        if self._search_results_dirty:
            super().ensureSearchResults()

    def getContextAtTop(self, size, focus=True):
        middle, top, _ = self.listbox.calculate_visible(size, focus)
        if top and top[1]:
            _, pos, _ = top[1][-1]
        elif middle:
            pos = middle[2]
        else:
            return None
        while pos >= 0:
            item = self.listbox.body[pos]
            if hasattr(item, 'context'):
                return item.context
            pos -= 1

    def _afterInput(self, list_size, old_focus, *, closing=False, focus=True):
        if isinstance(old_focus, BaseDiffCommentEdit) and (closing or old_focus is not self.listbox.focus):
            self.cleanupEdit(old_focus)
        context = self.getContextAtTop(list_size, focus) if list_size[1] else None
        if context:
            self.file_reminder.set(context.old_fn, context.new_fn)
        else:
            self.file_reminder.set('', '')

    def keypress(self, size, key):
        old_focus = self.listbox.focus
        if self.searchKeypress(size, key):
            if old_focus is not self.listbox.focus:
                self._afterInput(self._w.listbox_size(size, True), old_focus)
            return None

        if key == self.app.suspend_fallback_key:
            # Let an inline editor undo before falling back to terminal suspend.
            old_focus = self.listbox.focus
            if (not self.app.input_buffer and self._w.focus is self.viewport
                    and isinstance(old_focus, BaseDiffCommentEdit)):
                key = super().keypress(size, key)
                if key is None:
                    self._afterInput(self._w.listbox_size(size, True), old_focus)
            return key

        old_focus = self.listbox.focus
        if not self.app.input_buffer:
            key = super().keypress(size, key)
        keys = self.app.input_buffer + [key]
        commands = self.app.config.keymap.getCommands(keys)
        if self.handleSearchCommands(commands, size):
            self.app.clearInputBuffer()
            self._afterInput(self._w.listbox_size(size, True), old_focus)
            return None
        self._afterInput(self._w.listbox_size(size, True), old_focus,
                         closing=keymap.PREV_SCREEN in commands)
        if keymap.NEXT_COMMIT in commands:
            if not self._multi_commit:
                self.moveCommit(1)
            return None
        if keymap.PREV_COMMIT in commands:
            if not self._multi_commit:
                self.moveCommit(-1)
            return None
        if keymap.TOGGLE_DIFF_VIEW in commands:
            self.toggleDiffView()
            return None
        if keymap.TOGGLE_GENERATED_FILES in commands:
            self.app.input_buffer = []
            self.toggleGeneratedFiles()
            return None
        if keymap.INTERDIFF in commands:
            self.app.input_buffer = []
            self.openInterdiffDialog()
            return None
        if keymap.FURTHER_INPUT in commands:
            self.app.input_buffer = keys
            return None
        if key in self.app.config.reviewkeys:
            self.reviewKey(self.app.config.reviewkeys[key])
            return None
        return key

    def mouse_event(self, size, event, button, x, y, focus):
        old_focus = self.listbox.focus
        handled = super().mouse_event(size, event, button, x, y, focus)
        self._afterInput(self._w.listbox_size(size, focus), old_focus, focus=focus)
        return handled

    def makeCommentEdit(self, edit):
        raise NotImplementedError

    def onSelect(self, button):
        pos = self.listbox.focus_position
        e = self.makeCommentEdit(self.listbox.body[pos])
        self.listbox.body.insert(pos+1, e)
        self._search_results_dirty = True
        self.listbox.focus_position = pos+1

    def removeCommentEdit(self, edit):
        self.listbox.body.remove(edit)
        self._search_results_dirty = True

    def cleanupEdit(self, edit):
        raise NotImplementedError

    def deleteComment(self, comment_key):
        with self.app.db.getSession() as session:
            comment = session.getComment(comment_key)
            session.delete(comment)

    def saveComment(self, context, text, new=True):
        if not new:
            parent = True
        else:
            parent = False
        if new:
            line_num = context.new_ln
            file_key = context.new_file_key
        else:
            line_num = context.old_ln
            file_key = context.old_file_key
        if file_key is None:
            raise Exception("Comment is not associated with a file")
        with self.app.db.getSession() as session:
            account = session.getOwnAccount()
            pr = session.getPullRequest(self.pr_key)
            latest_pr_commit = pr.commits[-1]
            commit = session.getCommit(self.new_commit_key)

            message = latest_pr_commit.getDraftMessage()
            if not message:
                message = pr.createMessage(latest_pr_commit.key, None, account,
                                           datetime.datetime.utcnow(),
                                           '', draft=True)
            comment = message.createComment(file_key, None, account, None,
                                            datetime.datetime.utcnow(),
                                            datetime.datetime.utcnow(),
                                            parent, commit.sha, commit.sha,
                                            line_num, line_num, text, draft=True)
            key = comment.key
        return key

    def reviewKey(self, reviewkey):
        pr_view = self.app.getPreviousScreen()
        if pr_view:
            pr_view.reviewKey(reviewkey)
        self.app.backScreen()

    _DIFF_SENTINELS = frozenset({'Empty file', 'Unknown File', '/dev/null'})

    def _is_generated_diff(self, diff):
        """Return True if *diff* corresponds to a generated file."""
        for name in (diff.newname, diff.oldname):
            if name and name not in self._DIFF_SENTINELS:
                if self._generated_filter.is_generated(name):
                    return True
        return False

    def _has_comments(self, diff):
        """Return True if *diff* has inline comments."""
        return (diff.newname in self._files_with_comments
                or diff.oldname in self._files_with_comments)

    def toggleGeneratedFiles(self):
        self.hide_generated = not self.hide_generated
        self._init()

    def toggleDiffView(self):
        config = self.app.config
        if config.diff_view == 'unified':
            config.diff_view = 'side-by-side'
            from hubtty.view.side_diff import SideDiffView
            new_screen = SideDiffView(self.app, self.new_commit_key,
                                      old_commit_key=self.old_commit_key,
                                      base_sha=self._explicit_base_sha)
        else:
            config.diff_view = 'unified'
            from hubtty.view.unified_diff import UnifiedDiffView
            new_screen = UnifiedDiffView(self.app, self.new_commit_key,
                                         old_commit_key=self.old_commit_key,
                                         base_sha=self._explicit_base_sha)
        self.app.changeScreen(new_screen, push=False)

    def openInterdiffDialog(self):
        from hubtty.view.pull_request import InterdiffDialog
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            if not pr.commits:
                self.app.error('No commits synced for this pull request')
                return
            dialog = InterdiffDialog(self.app, pr)
        urwid.connect_signal(dialog, 'cancel',
            lambda button: self.app.backScreen())
        urwid.connect_signal(dialog, 'diff',
            lambda button: self._doInterdiff(dialog))
        self.app.popup(dialog,
                       relative_width=60, relative_height=50,
                       min_width=40, min_height=12)

    def _doInterdiff(self, dialog):
        if not dialog.validate():
            self.app.error('"From" must be before "To"')
            return
        old_commit_key, new_commit_key, base_sha = dialog.getValues()
        self.app.backScreen()
        self.old_commit_key = old_commit_key
        self.new_commit_key = new_commit_key
        self._explicit_base_sha = base_sha
        self._init()

    def moveCommit(self, offset):
        commits = []
        commit_idx = None
        with self.app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            for c in pr.commits:
                commits.append(c.key)

        for i, key in enumerate(commits):
            if key == self.new_commit_key:
                commit_idx = i + offset
                break
        if commit_idx >= len(commits):
            return
        if commit_idx < 0:
            return
        # Leave interdiff mode when navigating commits.
        self.old_commit_key = None
        self._explicit_base_sha = None
        self.new_commit_key = commits[commit_idx]
        self._init()
