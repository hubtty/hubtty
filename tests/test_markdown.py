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

"""Tests for the markdown renderer and related helpers."""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import urwid

from hubtty import markdown
from hubtty.commentlink import CommentLink
from hubtty.markdown import Renderer
from hubtty import mywid
from hubtty.view.diff import DiffCommitEntry, build_comment_widget
from hubtty.view.pull_request import PrDescriptionBox, PullRequestMessageBox


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _mock_app(syntax_highlighting=True):
    app = Mock()
    app.openURL = Mock()
    app.config.syntax_highlighting = syntax_highlighting
    app.config.max_highlight_size = 512 * 1024
    app.config.commentlinks = []
    return app


def _flatten(markup):
    """Recursively flatten urwid markup into a plain string."""
    if isinstance(markup, str):
        return markup
    if isinstance(markup, mywid.Link):
        return markup.text
    if isinstance(markup, tuple):
        return _flatten(markup[1])
    if isinstance(markup, list):
        return ''.join(_flatten(item) for item in markup)
    return ''


def _find_attr(markup, attr):
    """Return all plain-text fragments wrapped with *attr*."""
    results = []
    if isinstance(markup, tuple):
        if markup[0] == attr:
            results.append(_flatten(markup[1]))
        else:
            results.extend(_find_attr(markup[1], attr))
    elif isinstance(markup, list):
        for item in markup:
            results.extend(_find_attr(item, attr))
    return results


def _pr_message(app, body, *, draft=True, comments=()):
    app.time.return_value = datetime(2025, 1, 1)
    app.isOwnAccount.return_value = False
    pr_view = SimpleNamespace(app=app, md=Renderer(app), last_commit_key=1,
                              repository_name='owner/repo')
    message = SimpleNamespace(message=body, author_name='Reviewer',
                              created=app.time.return_value,
                              author=SimpleNamespace(email=None),
                              draft=draft, pending=False, comments=comments)
    return PullRequestMessageBox(pr_view, None, message)


@pytest.fixture(params=['pr_message', 'diff_comment'])
def comment_layout(request):
    return request.param


@pytest.fixture
def comment_indent(comment_layout):
    return 2 if comment_layout == 'diff_comment' else 0


@pytest.fixture
def comment_widget(comment_layout):
    def build(app, body):
        if comment_layout == 'diff_comment':
            return build_comment_widget(app, {'author': 'Reviewer', 'body': body},
                                        repository_name='owner/repo')
        return _pr_message(app, body)
    return build


@pytest.mark.parametrize('language', ['', 'python'])
def test_pr_message_keyboard_skips_code_blocks_and_blank_separator(language):
    app = _mock_app()
    url = 'https://example.invalid'
    body = (f'```{language}\nprint(1)\n```\n\n'
            f'```{language}\nprint(2)\n```\n\n[Prose]({url})')
    widget = _pr_message(app, body, draft=False)
    widget.reply = Mock()
    size = (80,)
    fence = f'```{language}'.encode()
    assert [row.rstrip() for row in widget.render(size).text][1:8] == [
        fence, b'print(1)', b'```', b'', fence, b'print(2)', b'```',
    ]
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


def test_pr_message_keyboard_skips_prose_after_code_block():
    app = _mock_app()
    message = _pr_message(app, '```python\nprint(1)\n```\n\nPlain prose', draft=False)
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


def test_pr_message_keeps_inline_comment_location_with_plain_prose():
    comment = SimpleNamespace(file=SimpleNamespace(path='example.py'),
                              original_commit_id='0123456789', original_line=10,
                              message='Plain prose')
    message = _pr_message(_mock_app(), '', comments=[comment])
    rows = [row.rstrip() for row in message.render((80,)).text]
    assert rows[1:] == [b'example.py', b'', b'  0123456, 10: Plain prose', b'']
    assert not message.pile.contents[-1][0].selectable()


def test_diff_comment_with_only_prose_keeps_single_text_widget():
    widget = build_comment_widget(_mock_app(), {'author': 'Reviewer', 'body': 'prose'})
    assert isinstance(widget.contents[-1][0].base_widget, mywid.HyperText)
    assert widget.render((40,)).text[0].rstrip() == b'  Reviewer: prose'


def test_diff_comment_keeps_blank_line_between_fences():
    body = '```\nfirst\n```\n\n```\nsecond\n```'
    widget = build_comment_widget(_mock_app(), {'author': 'Reviewer', 'body': body})
    canvas = widget.render((40,))
    assert [row.rstrip() for row in canvas.text] == [
        b'  Reviewer:', b'  ```', b'  first', b'  ```', b'', b'  ```', b'  second', b'  ```',
    ]
    rows = list(canvas.content())
    assert rows[4] == [('comment-border', None, b' '), (None, None, b' '),
                       ('comment', None, b' ' * 38)]
    assert rows[3][-1][0] == rows[5][-1][0] == 'md-blockcode'


def test_leading_prose_keeps_header_spacing_before_code(comment_widget, comment_indent):
    def rows(body):
        return [row[comment_indent:].rstrip()
                for row in comment_widget(_mock_app(), body).render((40,)).text]

    prose_rows = rows('prose')
    assert prose_rows[-1] == b''
    assert rows('prose\n\n```\ncode\n```') == [
        *prose_rows, b'```', b'code', b'```',
    ]


def test_code_widget_background_covers_every_content_cell(comment_widget, comment_indent):
    widget = comment_widget(_mock_app(), '```python\nprint(1)\n\n```')
    width = 40
    canvas = widget.render((width,))
    expected = [b'```python', b'print(1)', b'', b'```']
    assert canvas.text[1:] == [(b' ' * comment_indent + row).ljust(width) for row in expected]

    rows = list(canvas.content())[1:]
    if comment_indent:
        assert all(row[:2] == [('comment-border', None, b' '), (None, None, b' ')]
                   for row in rows)
        rows = [row[2:] for row in rows]
    attrs = {attr for row in rows for attr, _, _ in row}
    assert attrs == {'md-blockcode', 'syn-comment-on-md-blockcode',
                     'syn-builtin-on-md-blockcode', 'syn-number-on-md-blockcode'}
    assert rows[2] == [('md-blockcode', None, b' ' * (width - comment_indent))]
    assert all(row[-1][0] == 'md-blockcode' for row in rows)


@pytest.mark.parametrize('enabled', [True, False], ids=['highlighted', 'plain'])
def test_code_renderers_preserve_whitespace(enabled):
    body = '```python\n\n  print(1)  \n\n\n```'
    renderer = Renderer(_mock_app(syntax_highlighting=enabled))
    assert _flatten(renderer.render(body)) == body + '\n'

    [(kind, markup)] = renderer.render_structured(body)
    assert kind == 'code_block'
    assert _flatten(markup) == body


@pytest.mark.parametrize(('language', 'enabled', 'linked'), [
    ('python', True, True),
    ('python', False, False),
    ('unknownlang', True, False),
    ('', True, False),
])
def test_code_widget_commentlinks(comment_widget, comment_indent, language, enabled, linked):
    app = _mock_app(syntax_highlighting=enabled)
    app.config.commentlinks = [CommentLink({
        'match': r'^ticket$|^print\(ticket\)$|^```.*$',
        'replacements': [{'link': {
            'text': 'linked in {repository}',
            'url': 'https://example.invalid/{repository}',
        }}],
    })]
    body = f'```{language}\nticket\nprint(ticket)\nticket\n```'
    widget = comment_widget(app, body)
    canvas = widget.render((40,))
    plain_line = b'linked in owner/repo' if linked else b'ticket'
    expected = [f'```{language}'.encode(), plain_line, b'print(ticket)',
                plain_line, b'```']
    assert canvas.text[1:] == [(b' ' * comment_indent + row).ljust(40) for row in expected]
    rows = list(canvas.content())[1:]
    link_attr = 'link-on-md-blockcode'
    assert sum(attr == link_attr for row in rows
               for attr, _, _ in row) == (2 if linked else 0)
    if linked:
        assert widget.mouse_event((40,), 'mouse press', 1, comment_indent, 2, True)
        focused_rows = list(widget.render((40,), focus=True).content())[1:]
        assert ('focused-link-on-md-blockcode', None, plain_line) in focused_rows[1]
        assert (link_attr, None, plain_line) in focused_rows[3]


def test_code_widget_commentlinks_match_literal_tabs(comment_widget, comment_indent):
    app = _mock_app()
    app.parseInternalURL.return_value = None
    url = 'https://example.invalid/ticket'
    app.config.commentlinks = [CommentLink({
        'match': r'^\tticket$',
        'replacements': [{'link': {'text': 'Ticket\tlink', 'url': url}}],
    })]
    body = '```python\n\tticket\n\tother\nprint(\tx)\n```'
    widget = comment_widget(app, body)
    width = 40
    canvas = widget.render((width,))
    assert [row[comment_indent:].rstrip() for row in canvas.text[1:]] == [
        b'```python', b'Ticket  link', b'    other', b'print(  x)', b'```',
    ]
    rows = list(canvas.content())
    assert ('link-on-md-blockcode', None, b'Ticket  link') in rows[2]
    assert ('syn-builtin-on-md-blockcode', None, b'print') in rows[4]
    assert widget.mouse_event((width,), 'mouse press', 1, comment_indent, 2, True)
    assert widget.mouse_event((width,), 'mouse release', 1, comment_indent, 2, True)
    app.openURL.assert_called_once_with(url)


def test_commit_message_code_widget_background_spacing_and_links():
    app = _mock_app()
    app.parseInternalURL.return_value = None
    app.config.commentlinks = [CommentLink({
        'match': '^ticket$',
        'replacements': [{'link': {
            'text': 'linked in {repository}',
            'url': 'https://example.invalid/{repository}',
        }}],
    })]
    message = 'Subject\n\nBefore\n\n```python\nticket\nprint(1)\n\n```\n\nAfter'
    widget = DiffCommitEntry(app, '0123456', message, repository_name='owner/repo')
    widget.expandContract(None)

    width = 40
    indent = b' ' * 10
    canvas = widget.render((width,))
    expected_body = [b'', b'Before', b'', b'```python', b'linked in owner/repo',
                     b'print(1)', b'', b'```', b'', b'After', b'']
    assert canvas.text == [b'  0123456 Subject'.ljust(width),
                           *((indent + row).ljust(width) for row in expected_body)]

    rows = list(canvas.content())
    code_rows = rows[4:9]
    assert all(row[0] == (None, None, indent) for row in code_rows)
    assert all(row[-1][0] == 'md-blockcode' for row in code_rows)
    assert all(row[-1][0] is None for row in rows[:4] + rows[9:])
    assert ('link-on-md-blockcode', None, b'linked in owner/repo') in rows[5]
    assert widget.mouse_event((width,), 'mouse press', 1, len(indent), 5, True)
    focused_rows = list(widget.render((width,), focus=True).content())
    assert ('focused-link-on-md-blockcode', None, b'linked in owner/repo') in focused_rows[5]
    assert widget.mouse_event((width,), 'mouse release', 1, len(indent), 5, True)
    app.openURL.assert_called_once_with('https://example.invalid/owner/repo')


@pytest.mark.parametrize('description', [False, True], ids=['commit', 'pr-description'])
@pytest.mark.parametrize('body', [
    '> ```\n> nested\n> ```',
    '- Item\n\n  ```\n  nested\n  ```',
    '<details>\n<summary>More</summary>\n\n```\nnested\n```\n\n</details>',
], ids=['blockquote', 'list', 'details'])
def test_nested_code_stays_inline(body, description):
    app = _mock_app()
    if description:
        widget = PrDescriptionBox(app, Renderer(app))
        widget.set_description('Subject', body)
    else:
        widget = DiffCommitEntry(app, '0123456', 'Subject\n\n' + body)
        widget.expandContract(None)
    [code_row] = [row for row in widget.render((40,)).content()
                  if ('md-blockcode', None, b'nested') in row]
    assert code_row[-1][0] is None


@pytest.mark.parametrize('intro', ['', 'Before\n\n'], ids=['fence-first', 'prose-first'])
def test_pr_description_code_background_fills_only_grid_cell(intro):
    app = _mock_app()
    description = PrDescriptionBox(app, Renderer(app))
    description.set_description('Title', intro + '```go\nvalue := 1\n\n```\n\nAfter')
    panel_width, gap, width = 80, 2, 170
    grid = urwid.GridFlow([urwid.Text('Metadata'), description],
                          cell_width=panel_width, h_sep=gap, v_sep=1, align='left')
    canvas = grid.render((width,))
    start = panel_width + gap
    end = start + panel_width
    before = [b'Title', b''] + ([b'Before', b''] if intro else [])
    code = [b'```go', b'value := 1', b'', b'```']
    assert [row[start:end].rstrip() for row in canvas.text] == [
        *before, *code, b'', b'After', b'',
    ]
    assert canvas.text[0].startswith(b'Metadata')

    rows = list(canvas.content())
    fence_rows = rows[len(before):len(before) + len(code)]
    assert ('syn-number-on-md-blockcode', None, b'1') in fence_rows[1]
    for i, row in enumerate(rows):
        attrs = [attr for attr, _, text in row for _ in text]
        if len(before) <= i < len(before) + len(code):
            assert attrs[:start] == [None] * start
            assert attrs[end:] == [None] * (width - end)
            assert attrs[end - 1] == 'md-blockcode'
            assert all(attr and attr.endswith('md-blockcode') for attr in attrs[start:end])
        else:
            assert attrs == [None] * width
    assert ('md-blockcode', None, b' ' * panel_width) in fence_rows[2]


def test_pr_description_unchanged_refresh_keeps_focused_link():
    app = _mock_app()
    widget = PrDescriptionBox(app, Renderer(app))
    url = 'https://example.invalid/second'
    body = f'```\ncode\n```\n\n[First](https://example.invalid/first) [Second]({url})'
    size = (80,)
    widget.set_description('Title', body, 'owner/repo')
    widget.keypress(size, 'down')
    widget.keypress(size, 'down')
    assert any(('focused-link', None, b'Second') in row
               for row in widget.render(size, focus=True).content())

    widget.set_description('Title', body, 'owner/repo')
    widget.render(size, focus=True)
    widget.keypress(size, 'enter')
    app.openURL.assert_called_once_with(url)


@pytest.mark.parametrize(('title', 'body', 'repository', 'expected'), [
    ('New title', 'ticket', 'owner/repo', b'New title'),
    ('Title', 'New body', 'owner/repo', b'New body'),
    ('Title', 'ticket', 'owner/other', b'linked in owner/other'),
])
def test_pr_description_refresh_renders_changed_inputs(title, body, repository, expected):
    app = _mock_app()
    app.config.commentlinks = [CommentLink({
        'match': r'\bticket\b',
        'replacements': [{'link': {
            'text': 'linked in {repository}',
            'url': 'https://example.invalid/{repository}',
        }}],
    })]
    widget = PrDescriptionBox(app, Renderer(app))
    widget.set_description('Title', 'ticket', 'owner/repo')
    widget.set_description(title, body, repository)
    assert expected in [row.rstrip() for row in widget.render((80,)).text]


def test_pr_description_commentlinks_remain_clickable_in_prose_and_code():
    app = _mock_app()
    app.parseInternalURL.return_value = None
    app.config.commentlinks = [CommentLink({
        'match': r'\bticket\b',
        'replacements': [{'link': {
            'text': 'linked in {repository}',
            'url': 'https://example.invalid/{repository}',
        }}],
    })]
    widget = PrDescriptionBox(app, Renderer(app))
    widget.set_description('Title', 'ticket\n\n```python\nticket\n```', 'owner/repo')
    rows = list(widget.render((80,)).content())
    label = b'linked in owner/repo'
    for attr in ('link', 'link-on-md-blockcode'):
        [index] = [i for i, row in enumerate(rows) if (attr, None, label) in row]
        assert widget.mouse_event((80,), 'mouse press', 1, 0, index, True)
        assert widget.mouse_event((80,), 'mouse release', 1, 0, index, True)
    assert app.openURL.call_count == 2
    app.openURL.assert_called_with('https://example.invalid/owner/repo')


def test_code_widget_preserves_explicit_text_color_and_prose_links(comment_widget):
    app = _mock_app()
    app.config.commentlinks = [
        CommentLink({'match': '^color$',
                     'replacements': [{'text': {'text': 'colored', 'color': 'link'}}]}),
        CommentLink({'match': '^ticket$', 'replacements': [{'link': {
            'text': 'prose link', 'url': 'https://example.invalid',
        }}]}),
    ]
    widget = comment_widget(app, '```python\ncolor\n```\n\nticket\n')
    rows = list(widget.render((40,)).content())
    assert ('link', None, b'colored') in rows[2]
    assert any(('link', None, b'prose link') in row for row in rows[4:])


# ---------------------------------------------------------------------------
# _extract_summary
# ---------------------------------------------------------------------------

class TestExtractSummary:
    def test_basic(self):
        html = '<details>\n<summary>Walkthrough</summary>\n'
        assert Renderer._extract_summary(html) == 'Walkthrough'

    def test_with_emoji(self):
        html = '<details>\n<summary>📝 Walkthrough</summary>\n'
        assert Renderer._extract_summary(html) == '📝 Walkthrough'

    def test_strips_inner_html(self):
        html = '<details>\n<summary><b>Bold Title</b></summary>\n'
        assert Renderer._extract_summary(html) == 'Bold Title'

    def test_no_summary_tag(self):
        html = '<details>\n'
        assert Renderer._extract_summary(html) == 'Details'

    def test_empty_summary(self):
        html = '<details>\n<summary></summary>\n'
        assert Renderer._extract_summary(html) == 'Details'

    def test_case_insensitive(self):
        html = '<DETAILS>\n<SUMMARY>Title</SUMMARY>\n'
        assert Renderer._extract_summary(html) == 'Title'

    def test_multiline_summary(self):
        html = '<details>\n<summary>\n  Multiline\n</summary>\n'
        assert Renderer._extract_summary(html) == 'Multiline'


# ---------------------------------------------------------------------------
# _plain_text_len
# ---------------------------------------------------------------------------

class TestPlainTextLen:
    def test_string(self):
        assert Renderer._plain_text_len('hello') == 5

    def test_empty(self):
        assert Renderer._plain_text_len('') == 0

    def test_tuple(self):
        assert Renderer._plain_text_len(('attr', 'hello')) == 5

    def test_list(self):
        assert Renderer._plain_text_len(['ab', 'cd']) == 4

    def test_nested(self):
        markup = ('bold', [('inner', 'abc'), 'de'])
        assert Renderer._plain_text_len(markup) == 5

    def test_link(self):
        link = mywid.Link('click me', 'link', 'focused-link')
        assert Renderer._plain_text_len(link) == 8


# ---------------------------------------------------------------------------
# render — basic markdown
# ---------------------------------------------------------------------------

class TestRenderBasic:
    def setup_method(self):
        self.r = Renderer(_mock_app())

    def test_empty(self):
        assert self.r.render('') == []
        assert self.r.render(None) == []

    def test_plain_text(self):
        result = self.r.render('Hello world')
        flat = _flatten(result)
        assert 'Hello world' in flat

    def test_heading(self):
        result = self.r.render('## Heading')
        attrs = _find_attr(result, 'md-heading')
        assert any('Heading' in a for a in attrs)

    def test_bold(self):
        result = self.r.render('Some **bold** text')
        attrs = _find_attr(result, 'md-strong')
        assert any('bold' in a for a in attrs)

    def test_emphasis(self):
        result = self.r.render('Some *italic* text')
        attrs = _find_attr(result, 'md-emphasis')
        assert any('italic' in a for a in attrs)

    def test_code_block(self):
        result = self.r.render('```\ncode here\n```')
        attrs = _find_attr(result, 'md-blockcode')
        assert any('code here' in a for a in attrs)

    def test_code_block_with_lang(self):
        result = self.r.render('```python\nprint(1)\n```')
        flat = _flatten(result)
        assert 'python' in flat
        assert 'print(1)' in flat
        # Fence lines use the comment style
        fences = _find_attr(result, 'syn-comment-on-md-blockcode')
        assert any('```python' in f for f in fences)
        # Highlighted tokens get combined attrs
        builtins = _find_attr(result, 'syn-builtin-on-md-blockcode')
        assert any('print' in b for b in builtins)

    def test_code_block_with_unknown_lang(self):
        result = self.r.render('```unknownlang\nsome code\n```')
        attrs = _find_attr(result, 'md-blockcode')
        joined = ''.join(attrs)
        assert 'some code' in joined

    def test_code_block_syntax_highlighting_disabled(self):
        app = _mock_app(syntax_highlighting=False)
        r = Renderer(app)
        result = r.render('```python\nprint(1)\n```')
        attrs = _find_attr(result, 'md-blockcode')
        joined = ''.join(attrs)
        assert 'print(1)' in joined
        # No syntax attrs when disabled
        builtins = _find_attr(result, 'syn-builtin-on-md-blockcode')
        assert len(builtins) == 0

    @pytest.mark.parametrize('at_limit', [True, False], ids=['at-limit', 'over-limit'])
    def test_tabbed_code_highlight_size_boundary(self, at_limit):
        source = '\tprint(1)\n\tvariable\n'
        self.r.app.config.max_highlight_size = len(source) if at_limit else len(source) - 1
        transform = Mock(side_effect=lambda line: line)
        markup = self.r.render(f'```python\n{source}```', code_line_transform=transform)
        assert source.expandtabs(4) in _flatten(markup)
        if at_limit:
            assert _find_attr(markup, 'syn-builtin-on-md-blockcode') == ['print']
            transform.assert_called_once_with(['\tvariable'])
        else:
            assert not _find_attr(markup, 'syn-builtin-on-md-blockcode')
            transform.assert_not_called()

    def test_multiline_code_tabs(self):
        source = 'a\n\tx\nab\n\ty\n'
        for language in ('', 'python'):
            result = self.r.render('```' + language + '\n' + source + '```')
            assert source.expandtabs(4) in _flatten(result)
            assert '\t' not in _flatten(result)

    @pytest.mark.parametrize('enabled', [True, False])
    def test_blockquote_fence_prefixes_every_source_line(self, enabled):
        source = '> ```python\n>\n> print(1)\n>\n> ```\n'
        markup = Renderer(_mock_app(enabled)).render(source)
        assert _flatten(markup) == '│ ```python\n│ \n│ print(1)\n│ \n│ ```\n'
        if enabled:
            assert _find_attr(markup, 'syn-builtin-on-md-blockcode') == ['print']

    def test_nested_blockquote_fence_has_both_prefixes(self):
        source = '> > ```python\n> > a\n> > b\n> > ```'
        assert _flatten(self.r.render(source)) == '│ │ ```python\n│ │ a\n│ │ b\n│ │ ```\n'

    def test_nested_blockquote_code_commentlinks_skip_multiline_strings(self):
        commentlink = CommentLink({
            'match': '^ticket$',
            'replacements': [{'link': {
                'text': 'linked', 'url': 'https://example.invalid',
            }}],
        })
        source = '> > ```python\n> > ticket\n> > """start\n> > ticket\n> > end"""\n> > ```'
        markup = self.r.render(source, code_line_transform=lambda line: commentlink.run(
            self.r.app, line))
        assert _flatten(markup) == '│ │ ```python\n│ │ linked\n│ │ """start\n│ │ ticket\n│ │ end"""\n│ │ ```\n'
        assert 'ticket' in _find_attr(markup, 'syn-string-on-md-blockcode')
        assert len(mywid.HyperText(markup).selectable_items) == 1

    def test_inline_code(self):
        result = self.r.render('Use `foo()` here')
        attrs = _find_attr(result, 'md-codespan')
        assert any('foo()' in a for a in attrs)

    def test_unordered_list(self):
        result = self.r.render('- item1\n- item2')
        flat = _flatten(result)
        assert 'item1' in flat
        assert 'item2' in flat
        # Styled bullet character
        bullets = _find_attr(result, 'md-list-bullet')
        assert any('\u2022' in b for b in bullets)

    def test_unordered_list_nested(self):
        result = self.r.render('- outer\n  - inner')
        flat = _flatten(result)
        assert 'outer' in flat
        assert 'inner' in flat
        bullets = _find_attr(result, 'md-list-bullet')
        assert any('\u2022' in b for b in bullets)  # outer
        assert any('\u25e6' in b for b in bullets)  # inner

    def test_ordered_list(self):
        result = self.r.render('1. first\n2. second')
        flat = _flatten(result)
        assert 'first' in flat
        assert 'second' in flat
        nums = _find_attr(result, 'md-list-bullet')
        assert any('1.' in n for n in nums)
        assert any('2.' in n for n in nums)

    def test_task_list_unchecked(self):
        result = self.r.render('- [ ] todo')
        flat = _flatten(result)
        assert 'todo' in flat
        cb = _find_attr(result, 'md-checkbox')
        assert any('\u2610' in c for c in cb)

    def test_task_list_checked(self):
        result = self.r.render('- [x] done')
        flat = _flatten(result)
        assert 'done' in flat
        cb = _find_attr(result, 'md-checkbox')
        assert any('\u2611' in c for c in cb)

    def test_link(self):
        result = self.r.render('[click](https://example.com)')
        links = [item for item in result if isinstance(item, mywid.Link)]
        assert len(links) == 1
        assert links[0].text == 'click'

    def test_blockquote(self):
        result = self.r.render('> quoted text')
        attrs = _find_attr(result, 'md-blockquote')
        assert any('quoted' in a for a in attrs)

    def test_blockquote_multiline_prefix(self):
        """Each line in a multi-paragraph blockquote gets '│ ' prefix."""
        md = '> para one\n>\n> para two\n'
        result = self.r.render(md)
        flat = _flatten(result)
        # Count '│ ' occurrences — at least one per paragraph.
        assert flat.count('│ ') >= 2
        assert 'para one' in flat
        assert 'para two' in flat

    def test_blockquote_heading_then_paragraph(self):
        md = '> ## Title\n>\n> Body text\n'
        result = self.r.render(md)
        flat = _flatten(result)
        assert flat.count('│ ') >= 2
        assert 'Title' in flat
        assert 'Body text' in flat

    def test_blockquote_nested(self):
        """Nested blockquotes get '| | ' on each line."""
        md = '> > inner quote\n'
        result = self.r.render(md)
        flat = _flatten(result)
        assert '│ │ ' in flat
        assert 'inner quote' in flat

    def test_blockquote_with_list(self):
        md = '> - item1\n> - item2\n'
        result = self.r.render(md)
        flat = _flatten(result)
        assert 'item1' in flat
        assert 'item2' in flat
        assert flat.startswith('│ ')

    def test_strikethrough(self):
        result = self.r.render('~~removed~~')
        attrs = _find_attr(result, 'md-strikethrough')
        assert any('removed' in a for a in attrs)

    def test_br_tag(self):
        result = self.r.render('line1<br>line2')
        flat = _flatten(result)
        assert 'line1' in flat
        assert 'line2' in flat
        assert '\n' in flat

    def test_html_comment_dropped(self):
        result = self.r.render('before\n\n<!-- comment -->\n\nafter')
        flat = _flatten(result)
        assert 'before' in flat
        assert 'after' in flat
        assert 'comment' not in flat


# ---------------------------------------------------------------------------
# render — tables
# ---------------------------------------------------------------------------

class TestRenderTable:
    def setup_method(self):
        self.r = Renderer(_mock_app())

    def test_simple_table(self):
        md = '| A | B |\n|---|---|\n| 1 | 2 |'
        result = self.r.render(md)
        flat = _flatten(result)
        assert 'A' in flat
        assert 'B' in flat
        assert '1' in flat
        assert '2' in flat

    def test_table_header_bold(self):
        md = '| Name | Value |\n|------|-------|\n| x | 1 |'
        result = self.r.render(md)
        bold = _find_attr(result, 'md-strong')
        joined = ''.join(bold)
        assert 'Name' in joined
        assert 'Value' in joined

    def test_table_separator_line(self):
        md = '| H |\n|---|\n| d |'
        result = self.r.render(md)
        sep = _find_attr(result, 'md-thematicbreak')
        assert len(sep) > 0
        assert '─' in sep[0]

    def test_table_column_alignment(self):
        md = '| Short | LongerHeader |\n|---|---|\n| x | y |'
        result = self.r.render(md)
        flat = _flatten(result)
        # Headers and data are present
        assert 'Short' in flat
        assert 'LongerHeader' in flat

    def test_table_with_inline_markup(self):
        md = '| Col |\n|---|\n| **bold** |'
        result = self.r.render(md)
        bold = _find_attr(result, 'md-strong')
        assert any('bold' in b for b in bold)


# ---------------------------------------------------------------------------
# render_structured — <details>/<summary>
# ---------------------------------------------------------------------------

class TestRenderStructured:
    def setup_method(self):
        self.r = Renderer(_mock_app())

    def test_no_details(self):
        segments = self.r.render_structured('Hello world')
        assert len(segments) == 1
        assert segments[0][0] == 'text'
        assert 'Hello world' in _flatten(segments[0][1])

    def test_code_block_segment(self):
        md = 'Before\n\n```python\ndef f():\n    pass\n```\n\nAfter\n'
        segments = self.r.render_structured(md)
        types = [s[0] for s in segments]
        assert types == ['text', 'code_block', 'text']

        # Text segments contain surrounding content.
        assert 'Before' in _flatten(segments[0][1])
        assert 'After' in _flatten(segments[2][1])

        # Code block segment contains the code.
        code_flat = _flatten(segments[1][1])
        assert 'def f()' in code_flat

    @pytest.mark.parametrize('max_size', [9, 8], ids=['at-limit', 'over-limit'])
    def test_code_block_preserves_metadata_and_size_limit(self, max_size):
        md = '```python linenums\nprint(1)\n```'
        self.r.app.config.max_highlight_size = max_size
        [(kind, markup)] = self.r.render_structured(md)
        assert kind == 'code_block'
        assert _flatten(markup) == md
        expected = ['print'] if max_size == len('print(1)\n') else []
        assert _find_attr(markup, 'syn-builtin-on-md-blockcode') == expected

    def test_code_block_only(self):
        md = '```yaml\nkey: value\n```\n'
        segments = self.r.render_structured(md)
        assert len(segments) == 1
        assert segments[0][0] == 'code_block'
        assert 'key: value' in _flatten(segments[0][1])

    @pytest.mark.parametrize('closed', [False, True], ids=['unclosed', 'closed'])
    def test_nested_details_without_collapsing_follow_source_order(self, closed):
        md = ('<details>\n\nOuter\n\n<details>\n\nInner\n\n'
              '```\ninside inner\n```')
        expected_lines = ['Outer', 'Inner', '```', 'inside inner', '```']
        if closed:
            md += ('\n\n</details>\n\n```\ninside outer\n```'
                   '\n\n</details>\n\n```\noutside\n```')
            expected_lines.extend(['```', 'inside outer', '```'])

        [(kind, markup), *remaining] = self.r.render_structured(md, collapse_details=False)
        assert kind == 'text'
        assert [line for line in _flatten(markup).splitlines() if line] == expected_lines
        if closed:
            [(kind, markup)] = remaining
            assert kind == 'code_block'
            assert _flatten(markup) == '```\noutside\n```'
        else:
            assert remaining == []

    @pytest.mark.parametrize('collapse', [False, True], ids=['inline', 'collapsed'])
    def test_complete_html_details_does_not_nest_following_fence(self, collapse):
        md = ('<DETAILS open>\n<summary>First</summary>\n'
              '<p>HTML body</p>\n</DETAILS>\n'
              '<details><summary>Second</summary></details>\n\n'
              '```go\nvalue := 1\n```')
        segments = self.r.render_structured(md, collapse_details=collapse)
        assert [segment[0] for segment in segments] == (
            ['details', 'details', 'text', 'code_block'] if collapse
            else ['text', 'code_block']
        )
        if collapse:
            assert [segment[1] for segment in segments[:2]] == ['First', 'Second']
        assert not _flatten(segments[-2][1]).strip()
        assert _flatten(segments[-1][1]) == '```go\nvalue := 1\n```'

    @pytest.mark.parametrize('collapse', [False, True], ids=['inline', 'collapsed'])
    def test_non_details_html_does_not_nest_following_fence(self, collapse):
        md = '<details-extra>\nHTML body\n</details-extra>\n\n```\ncode\n```'
        segments = self.r.render_structured(md, collapse_details=collapse)
        assert [segment[0] for segment in segments] == ['text', 'code_block']

    @pytest.mark.parametrize('collapse', [False, True], ids=['inline', 'collapsed'])
    @pytest.mark.parametrize('method', ['feed', 'close'])
    def test_html_parser_failure_ignores_block(self, collapse, method, monkeypatch):
        parse = getattr(markdown._DetailsTags, method)

        def fail_after_parsing(parser, *args):
            parse(parser, *args)
            assert parser.tags == [('open', (1, 0))]
            raise ValueError('simulated HTML parser failure')

        monkeypatch.setattr(markdown._DetailsTags, method, fail_after_parsing)
        md = ('Before\n\n<details>\n<summary>Ignored</summary>\n\nAfter\n\n'
              '```\ncode\n```')
        segments = self.r.render_structured(md, collapse_details=collapse)

        assert [kind for kind, _ in segments] == ['text', 'code_block']
        assert _flatten(segments[0][1]).split() == ['Before', 'After']
        assert _flatten(segments[1][1]) == '```\ncode\n```'

    def test_empty_text(self):
        segments = self.r.render_structured('')
        assert segments == [('text', [])]

    def test_none_text(self):
        segments = self.r.render_structured(None)
        assert segments == [('text', [])]

    def test_single_details_block(self):
        md = (
            'Intro text.\n\n'
            '<details>\n<summary>Walkthrough</summary>\n\n'
            'Hidden content here.\n\n'
            '</details>\n\n'
            'After text.'
        )
        segments = self.r.render_structured(md)
        types = [s[0] for s in segments]
        assert 'text' in types
        assert 'details' in types

        # Find the details segment.
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        assert details[0][1] == 'Walkthrough'
        assert 'Hidden content' in _flatten(details[0][2])

        # Intro text should be in a text segment.
        texts = [s for s in segments if s[0] == 'text']
        all_text = ''.join(_flatten(s[1]) for s in texts)
        assert 'Intro text' in all_text

    def test_multiple_details_blocks(self):
        md = (
            '<details>\n<summary>First</summary>\n\n'
            'Body 1.\n\n'
            '</details>\n\n'
            '<details>\n<summary>Second</summary>\n\n'
            'Body 2.\n\n'
            '</details>\n'
        )
        segments = self.r.render_structured(md)
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 2
        assert details[0][1] == 'First'
        assert details[1][1] == 'Second'
        assert 'Body 1' in _flatten(details[0][2])
        assert 'Body 2' in _flatten(details[1][2])

    def test_details_without_summary(self):
        md = (
            '<details>\n\n'
            'No summary here.\n\n'
            '</details>\n'
        )
        segments = self.r.render_structured(md)
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        assert details[0][1] == 'Details'  # fallback title

    def test_text_between_details(self):
        md = (
            '<details>\n<summary>A</summary>\n\n'
            'Body A.\n\n'
            '</details>\n\n'
            'Middle text.\n\n'
            '<details>\n<summary>B</summary>\n\n'
            'Body B.\n\n'
            '</details>\n'
        )
        segments = self.r.render_structured(md)
        types = [s[0] for s in segments]
        assert types == ['details', 'text', 'details']

    def test_nested_details_flattened(self):
        md = (
            '<details>\n<summary>Outer</summary>\n\n'
            'Outer body.\n\n'
            '<details>\n<summary>Inner</summary>\n\n'
            'Inner body.\n\n'
            '</details>\n\n'
            '</details>\n'
        )
        segments = self.r.render_structured(md)
        # Nested details are folded into the parent.
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        assert details[0][1] == 'Outer'
        flat = _flatten(details[0][2])
        assert 'Outer body' in flat
        assert 'Inner body' in flat

    def test_unclosed_details(self):
        md = (
            '<details>\n<summary>Oops</summary>\n\n'
            'Never closed.\n'
        )
        segments = self.r.render_structured(md)
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        assert details[0][1] == 'Oops'
        assert 'Never closed' in _flatten(details[0][2])

    def test_html_comments_dropped(self):
        md = (
            'Before.\n\n'
            '<!-- This is a comment -->\n\n'
            'After.\n'
        )
        segments = self.r.render_structured(md)
        all_text = ''.join(_flatten(s[1]) for s in segments
                           if s[0] == 'text')
        assert 'Before' in all_text
        assert 'After' in all_text
        assert 'comment' not in all_text.lower()

    def test_details_with_markdown_body(self):
        md = (
            '<details>\n<summary>Code</summary>\n\n'
            '```python\nprint("hi")\n```\n\n'
            '- list item\n\n'
            '</details>\n'
        )
        segments = self.r.render_structured(md)
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        flat = _flatten(details[0][2])
        assert 'print' in flat
        assert 'list item' in flat

    def test_details_with_table_body(self):
        md = (
            '<details>\n<summary>Changes</summary>\n\n'
            '| File | Status |\n'
            '|------|--------|\n'
            '| a.py | Added  |\n\n'
            '</details>\n'
        )
        segments = self.r.render_structured(md)
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        flat = _flatten(details[0][2])
        assert 'a.py' in flat
        assert 'Added' in flat

    def test_coderabbit_style_comment(self):
        """Simulate a typical CodeRabbit comment structure."""
        md = (
            '## Summary\n\n'
            'Some review summary.\n\n'
            '<details>\n<summary>Walkthrough</summary>\n\n'
            'The changes modify validation logic.\n\n'
            '</details>\n\n'
            '<details>\n<summary>Changes</summary>\n\n'
            '| File | Summary |\n'
            '|------|--------|\n'
            '| foo.go | Modified validation |\n\n'
            '</details>\n\n'
            '<details>\n<summary>Tips</summary>\n\n'
            '### Chat with CodeRabbit\n\n'
            'You can interact with the bot.\n\n'
            '</details>\n'
        )
        segments = self.r.render_structured(md)

        # First segment is text with heading + summary.
        assert segments[0][0] == 'text'
        flat_intro = _flatten(segments[0][1])
        assert 'Summary' in flat_intro
        assert 'review summary' in flat_intro

        # Three collapsible sections.
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 3
        summaries = [d[1] for d in details]
        assert summaries == ['Walkthrough', 'Changes', 'Tips']

    def test_coderabbit_inline_comment(self):
        """Inline comment body with <details> wrapping a suggestion."""
        md = (
            '**`logrus.Fatal` skips the deferred `cleanup()`.**\n\n'
            'Description of the problem.\n\n'
            '<details>\n<summary>Suggested fix</summary>\n\n'
            '```diff\n'
            '-logrus.Fatal(err)\n'
            '+return err\n'
            '```\n\n'
            '> **IMPORTANT**\n'
            '> Review the code before committing.\n\n'
            '```suggestion\n'
            'return err\n'
            '```\n\n'
            '</details>\n\n'
            'Verify each finding.\n'
        )
        segments = self.r.render_structured(md)

        # Text before the details block.
        assert segments[0][0] == 'text'
        intro = _flatten(segments[0][1])
        assert 'logrus.Fatal' in intro
        assert 'Description' in intro

        # The suggestion is wrapped in a collapsible section.
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        assert details[0][1] == 'Suggested fix'
        body = _flatten(details[0][2])
        assert 'return err' in body
        assert 'IMPORTANT' in body

        # Text after the details block.
        texts = [s for s in segments if s[0] == 'text']
        after = _flatten(texts[-1][1])
        assert 'Verify' in after


    def test_block_html_not_dropped(self):
        """Non-<details> block HTML should pass through to toUrwidMarkup,
        not be silently discarded by render_structured()."""
        md = (
            'Before\n\n'
            '<!-- html comment -->\n\n'
            'After\n'
        )
        segments = self.r.render_structured(md)
        # All content lands in text segments (the HTML comment is
        # ignored by toUrwidMarkup, but 'Before' and 'After' must
        # both survive).
        texts = [s for s in segments if s[0] == 'text']
        flat = _flatten([s[1] for s in texts])
        assert 'Before' in flat
        assert 'After' in flat

    def test_details_inside_blockquote_collapsible(self):
        """<details> inside a blockquote should become a proper
        collapsible details segment, not inline text."""
        md = (
            '> Some intro\n'
            '>\n'
            '> <details>\n'
            '> <summary>Run configuration</summary>\n'
            '>\n'
            '> **Profile**: CHILL\n'
            '>\n'
            '> </details>\n'
            '>\n'
            '> After text.\n'
        )
        segments = self.r.render_structured(md)
        types = [s[0] for s in segments]
        assert 'details' in types

        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        assert details[0][1] == 'Run configuration'
        assert 'CHILL' in _flatten(details[0][2])

        # Surrounding text should be in text segments.
        texts = [s for s in segments if s[0] == 'text']
        all_text = ''.join(_flatten(s[1]) for s in texts)
        assert 'Some intro' in all_text
        assert 'After text' in all_text

    def test_details_inside_blockquote_with_emoji(self):
        md = (
            '> <details>\n'
            '> <summary>\u2699\ufe0f Run configuration</summary>\n'
            '>\n'
            '> **Plan**: Enterprise\n'
            '>\n'
            '> </details>\n'
        )
        segments = self.r.render_structured(md)
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        assert 'Run configuration' in details[0][1]
        assert 'Enterprise' in _flatten(details[0][2])

    def test_coderabbit_blockquoted_details(self):
        """Simulate the CodeRabbit comment with blockquoted <details>."""
        md = (
            '> [!IMPORTANT]\n'
            '> ## Review skipped\n'
            '>\n'
            '> Auto reviews are disabled.\n'
            '>\n'
            '> <details>\n'
            '> <summary>\u2699\ufe0f Run configuration</summary>\n'
            '>\n'
            '> **Configuration used**: Repo config\n'
            '>\n'
            '> **Review profile**: CHILL\n'
            '>\n'
            '> </details>\n'
            '>\n'
            '> You can disable this status message.\n'
        )
        segments = self.r.render_structured(md)

        # The details section should be a collapsible segment.
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        assert 'Run configuration' in details[0][1]
        body = _flatten(details[0][2])
        assert 'Configuration used' in body
        assert 'CHILL' in body

        # Text before and after should be in text segments.
        texts = [s for s in segments if s[0] == 'text']
        all_text = ''.join(_flatten(s[1]) for s in texts)
        assert 'Review skipped' in all_text
        assert 'disable this status' in all_text

    def test_blockquote_without_details_unchanged(self):
        """A plain blockquote without <details> renders normally."""
        md = '> Just a quote\n'
        result = self.r.render(md)
        bq = _find_attr(result, 'md-blockquote')
        assert any('Just a quote' in b for b in bq)

    def test_block_html_inside_details_not_dropped(self):
        """Non-<details> block HTML inside a <details> section should
        pass through to toUrwidMarkup for the details body."""
        md = (
            '<details><summary>Info</summary>\n\n'
            'Start\n\n'
            '<div class="note">note</div>\n\n'
            'End\n\n'
            '</details>\n'
        )
        segments = self.r.render_structured(md)
        details = [s for s in segments if s[0] == 'details']
        assert len(details) == 1
        body = _flatten(details[0][2])
        assert 'Start' in body
        assert 'End' in body


# ---------------------------------------------------------------------------
# CollapsibleSection widget
# ---------------------------------------------------------------------------

class TestCollapsibleSection:
    def test_starts_collapsed(self):
        body = urwid.Text('body content')
        cs = mywid.CollapsibleSection('Title', body)
        assert not cs.expanded
        assert len(cs.pile.contents) == 1

    def test_toggle_expands(self):
        body = urwid.Text('body content')
        cs = mywid.CollapsibleSection('Title', body)
        cs.toggle(None)
        assert cs.expanded
        assert len(cs.pile.contents) == 2

    def test_toggle_collapses(self):
        body = urwid.Text('body content')
        cs = mywid.CollapsibleSection('Title', body)
        cs.toggle(None)
        cs.toggle(None)
        assert not cs.expanded
        assert len(cs.pile.contents) == 1

    def test_starts_expanded(self):
        body = urwid.Text('body content')
        cs = mywid.CollapsibleSection('Title', body, expanded=True)
        assert cs.expanded
        assert len(cs.pile.contents) == 2

    def test_title_indicator_collapsed(self):
        body = urwid.Text('body content')
        cs = mywid.CollapsibleSection('MyTitle', body)
        label = cs._title_widget.text.get_text()[0]
        assert '▶' in label
        assert 'MyTitle' in label

    def test_title_indicator_expanded(self):
        body = urwid.Text('body content')
        cs = mywid.CollapsibleSection('MyTitle', body)
        cs.toggle(None)
        label = cs._title_widget.text.get_text()[0]
        assert '▼' in label
        assert 'MyTitle' in label


# ---------------------------------------------------------------------------
# _merge_header_body
# ---------------------------------------------------------------------------

class TestMergeHeaderBody:
    def test_body_starts_with_string(self):
        header = ['Author ', ('bold', 'name')]
        body = ['hello', ' world']
        result = PullRequestMessageBox._merge_header_body(header, body)
        assert result == ['Author ', ('bold', 'name'), '\nhello', ' world']

    def test_body_starts_with_tuple(self):
        header = ['Author']
        body = [('md-strong', 'bold text'), ' rest']
        result = PullRequestMessageBox._merge_header_body(header, body)
        assert result == ['Author', '\n', ('md-strong', 'bold text'), ' rest']

    def test_body_starts_with_link(self):
        header = ['Author']
        link = mywid.Link('click here', 'link-attr', None)
        body = [link, ' some text']
        result = PullRequestMessageBox._merge_header_body(header, body)
        # Must not crash; newline is prepended as a separate element.
        assert result == ['Author', '\n', link, ' some text']

    def test_empty_body(self):
        header = ['Author']
        result = PullRequestMessageBox._merge_header_body(header, [])
        assert result == ['Author']
