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

"""Rendering tests for inline comment headers and borders."""

import datetime
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest
import urwid
from urwid.testing import render_runs, resolve_attr, resolve_runs

from hubtty import config, gitrepo, markdown, mywid, palette
from hubtty.view.diff import LineContext, _comment_header, build_comment_widget
from hubtty.view.side_diff import SideDiffComment, SideDiffCommentEdit, SideDiffView
from hubtty.view.unified_diff import UnifiedDiffComment, UnifiedDiffCommentEdit, UnifiedDiffView


@pytest.fixture
def app():
    app = Mock()
    app.config.commentlinks = []
    app.config.syntax_highlighting = True
    app.config.max_highlight_size = 512 * 1024
    app.time.side_effect = lambda dt: dt + datetime.timedelta(hours=2)
    return app


@pytest.mark.parametrize('is_own, prefix', [
    (False, 'pr-message'), (True, 'pr-message-own'),
])
def test_header_styles_and_local_time(app, is_own, prefix):
    created = datetime.datetime(2026, 7, 7, 12, 13)
    header = _comment_header(app, {
        'author': 'Alice', 'created': created, 'is_own': is_own,
    })
    assert header == [
        (prefix + '-name', 'Alice'),
        (prefix + '-header', ' (2026-07-07 14:13)'),
        ('comment', ': '),
    ]
    app.time.assert_called_once_with(created)


def test_header_without_timestamp(app):
    assert _comment_header(app, {'author': 'Alice'}) == [
        ('pr-message-name', 'Alice'), ('comment', ': '),
    ]
    app.time.assert_not_called()


@pytest.mark.parametrize('is_reply', [False, True])
@pytest.mark.parametrize('body', [
    'A long comment that wraps across several lines. ' * 4,
    'Introduction\n\n<details>\n<summary>Details</summary>\n\n'
    'A hidden explanation.\n\n</details>\n\nConclusion.',
])
def test_border_spans_every_rendered_row(app, is_reply, body):
    widget = build_comment_widget(app, {
        'author': 'Alice', 'body': body, 'indent_reply': is_reply,
    })
    canvas = widget.render((30,))
    assert canvas.rows() > 1
    for row in canvas.content():
        offset = 0
        borders = []
        for attr, _, text in row:
            if attr == 'comment-border':
                borders.append((offset, text))
            offset += len(text)
        assert borders == [(2 if is_reply else 0, b' ')]
    assert 'Alice:' in canvas.decoded_text[0]


@pytest.mark.parametrize('view', ['side', 'unified'])
def test_comment_renders_in_both_diff_layouts(app, view):
    comment = {'author': 'Alice', 'body': 'A wrapped comment. ' * 8}
    if view == 'side':
        widget = SideDiffComment(app, None, comment, comment)
    else:
        widget = UnifiedDiffComment(app, None, gitrepo.NEW, comment)
    canvas = widget.render((80,))
    assert canvas.cols() == 80
    assert canvas.rows() > 1
    assert 'Alice:' in canvas.decoded_text[0]


@pytest.mark.parametrize('view_class, comment_class', [
    (SideDiffView, SideDiffComment), (UnifiedDiffView, UnifiedDiffComment),
])
@pytest.mark.parametrize('old_side', [False, True], ids=['new', 'old'])
def test_interleaved_replies_render_under_visible_parent(
        app, monkeypatch, tmp_path, view_class, comment_class, old_side):
    app.config.git_root = str(tmp_path)
    app.config.hide_generated_files = False
    app.config.generated_files = []
    app.header = urwid.Text('')
    app.isOwnAccount.return_value = False

    chunk = gitrepo.DiffChangedChunk()
    chunk.lines = [((1, '-', 'old'), (1, '+', 'new')),
                   ((2, '-', 'old'), (2, '+', 'new'))]
    diff = gitrepo.DiffFile()
    diff.oldname = diff.newname = 'example.py'
    diff.chunks.append(chunk)
    repo = Mock()
    repo.diff.return_value = [diff]
    monkeypatch.setattr(gitrepo, 'get_repo', lambda *_: repo)

    file = SimpleNamespace(key=1, path=diff.newname, old_path=None,
                           draft_comments=[])
    file.current_comments = [
        SimpleNamespace(key=id_, id=id_, file=file, parent=old_side, line=line,
                        author=SimpleNamespace(name=author), created=None,
                        draft=False, message=body, in_reply_to=parent_id)
        for id_, author, body, parent_id, line in [
            (1, 'Alice', 'First thread', None, 1),
            (2, 'Bob', 'Second thread', None, 1),
            (3, 'Carol', 'First reply to Alice', 1, 1),
            (4, 'Dan', 'Reply with missing parent', 99, 1),
            (5, 'Eve', 'Second reply to Alice', 1, 1),
            (6, 'Frank', 'Reply to a different line', 7, 1),
            (7, 'Grace', 'Thread on line two', None, 2),
        ]
    ]
    pr = SimpleNamespace(key=1, repository=SimpleNamespace(name='owner/repo'))
    commit = SimpleNamespace(key=1, sha='abcdef1', parent='abcdef0',
                             message='Change', pull_request=pr, files=[file])
    pr.commits = [commit]
    session = MagicMock()
    app.db.getSession.return_value = session
    session.__enter__.return_value.getCommit.return_value = commit

    view = view_class(app, commit.key)
    rows = [widget.render((100,)).decoded_text[0].rstrip()
            for widget in view.listbox.body if isinstance(widget, comment_class)]
    assert [row.lstrip() for row in rows] == [
        'Alice: First thread',
        'Carol: First reply to Alice',
        'Eve: Second reply to Alice',
        'Bob: Second thread',
        'Dan: Reply with missing parent',
        'Frank: Reply to a different line',
        'Grace: Thread on line two',
    ]
    start = len(rows[0]) - len(rows[0].lstrip())
    assert [len(row) - len(row.lstrip()) - start for row in rows] == [0, 2, 2, 0, 0, 0, 0]


@pytest.mark.parametrize('view_class, comment_class', [
    (SideDiffView, SideDiffComment), (UnifiedDiffView, UnifiedDiffComment),
])
@pytest.mark.parametrize('marker', [None, '>', ''],
                         ids=['default', 'custom', 'empty'])
def test_diff_forwards_yaml_tab_marker(app, monkeypatch, tmp_path,
                                      view_class, comment_class, marker):
    config_path = tmp_path / 'hubtty.yaml'
    yaml_text = f"servers:\n  - name: test\n    git-root: '{tmp_path}'\n"
    if marker is not None:
        yaml_text += f"tab-marker: '{marker}'\n"
    config_path.write_text(yaml_text, encoding='utf-8')
    monkeypatch.setattr(config.Config, 'getToken', lambda *_: 'test-token')
    monkeypatch.setattr(config.BaseDirectory, 'save_data_path',
                        lambda *_: str(tmp_path))
    monkeypatch.setattr(config.BaseDirectory, 'get_runtime_dir',
                        lambda **_: str(tmp_path))
    app.config = config.Config(path=str(config_path))
    app.header = urwid.Text('')
    app.isOwnAccount.return_value = False

    changed = gitrepo.DiffFile()
    changed.oldname = changed.newname = 'changed.py'
    commented = gitrepo.DiffFile()
    commented.oldname = commented.newname = 'unchanged.py'
    commented.old_lineno = commented.new_lineno = 1
    commented.addContextLine('unchanged')
    commented.finalize()
    repo = Mock(spec=gitrepo.Repo)
    repo.diff.return_value = [changed]
    repo.getFile.return_value = commented
    monkeypatch.setattr(gitrepo, 'get_repo', lambda *_: repo)

    file = SimpleNamespace(key=1, path=commented.newname, old_path=None,
                           draft_comments=[])
    file.current_comments = [SimpleNamespace(
        key=1, id=1, file=file, parent=False, line=1,
        author=SimpleNamespace(name='Alice'), created=None,
        draft=False, message='Comment outside the patch', in_reply_to=None,
    )]
    pr = SimpleNamespace(key=1, repository=SimpleNamespace(name='owner/repo'))
    commit = SimpleNamespace(key=1, sha='abcdef1', parent='abcdef0',
                             message='Change', pull_request=pr, files=[file])
    pr.commits = [commit]
    session = MagicMock()
    app.db.getSession.return_value = session
    session.__enter__.return_value.getCommit.return_value = commit

    view = view_class(app, commit.key)

    expected = '»' if marker is None else marker
    repo.diff.assert_called_once_with(
        commit.parent, commit.sha, show_old_commit=False,
        syntax_highlighting=True, max_highlight_size=512 * 1024,
        tab_marker=expected,
    )
    repo.getFile.assert_called_once_with(
        commit.parent, commit.sha, file.path,
        syntax_highlighting=True, max_highlight_size=512 * 1024,
        tab_marker=expected,
    )
    assert any(isinstance(widget, comment_class) for widget in view.listbox.body)


def test_reply_starting_with_fenced_code_keeps_header_and_border(app):
    widget = build_comment_widget(app, {
        'author': 'Alice', 'created': datetime.datetime(2026, 7, 7, 12, 13),
        'is_own': True, 'indent_reply': True, 'body': '```python\nprint(1)\n```',
    })
    canvas = widget.render((40,))
    assert [row.rstrip() for row in canvas.text] == [
        b'    Alice (2026-07-07 14:13):', b'    ```python', b'    print(1)', b'    ```',
    ]
    rows = list(canvas.content())
    assert (urwid.LayeredAttr('pr-message-own-name', 'comment'), None, b'Alice') in rows[0]
    assert (urwid.LayeredAttr('pr-message-own-header', 'comment'), None, b' (2026-07-07 14:13)') in rows[0]
    assert all(row[1] == ('comment-border', None, b' ') for row in rows)
    builtin = urwid.LayeredAttr('syn-builtin-on-md-blockcode', 'md-blockcode', 'comment')
    assert (builtin, None, b'print') in rows[2]
    assert all(row[-1][0] == urwid.LayeredAttr('md-blockcode', 'comment') for row in rows[1:])


def test_draft_remains_unbordered(app):
    canvas = build_comment_widget(app, 'Draft comment').render((30,))
    assert canvas.decoded_text[0].strip() == 'Draft comment'
    assert all(attr != 'comment-border'
               for row in canvas.content() for attr, _, _ in row)


@pytest.mark.parametrize('mode', ['side', 'unified'])
@pytest.mark.parametrize('light', [False, True], ids=['dark', 'light'])
def test_draft_markdown_inherits_the_editor_background(app, mode, light):
    app.loop.screen.get_cols_rows.return_value = (100, 35)
    app.ring = mywid.KillRing()
    context = LineContext(1, 1, 'file.md', 'file.md', 1, 1)
    source = ('~~Struck~~ *Italic* **Bold** [Link](https://example.com) `span`\n\n'
              '- Bulleted\n\n1. Numbered\n\n```python\nprint(1)\n```')
    md = markdown.Renderer(app)
    if mode == 'side':
        editor = SideDiffCommentEdit(app, context, new=source, md=md)
    else:
        editor = UnifiedDiffCommentEdit(app, context, gitrepo.NEW, comment=source, md=md)

    # A configured draft color must fill the text as well as the surrounding cells.
    theme = palette.Palette(palette.LIGHT_PALETTE if light else {}, light=light)
    theme.update({'draft-comment': ['default', 'dark magenta']})
    entries = theme.getPalette()
    runs = resolve_runs(render_runs(editor, (100,)), entries)
    specs = {text.strip(): attr for row in runs for attr, text in row if text.strip()}
    for text in ('Struck', 'Italic', 'Bold', 'Link', '•', '1.', 'Bulleted', 'Numbered'):
        assert specs[text].background == 'dark magenta', text
    assert specs['Struck'].strikethrough
    assert specs['Italic'].italics
    assert specs['Bold'].bold
    assert specs['Link'].foreground == 'dark blue'
    # Code uses explicit backgrounds rather than inheriting the draft color.
    assert specs['span'].background == ('light gray' if light else 'dark gray')
    assert specs['print'].background == resolve_attr('md-blockcode', entries).background
