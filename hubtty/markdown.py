# Copyright 2022 Martin André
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

from html.parser import HTMLParser
import logging
import re

import mistune
import urwid
from urwid.str_util import calc_width

from hubtty import mywid
from hubtty.syntax import highlight_code


def build_segment_widgets(segments, transform, *, prefix=''):
    """Build segment widgets, keeping a leading prefix with prose if possible."""
    widgets = []
    if prefix and (not segments or segments[0][0] != 'text'):
        widgets.append(mywid.SearchableText(prefix))
        prefix = ''
    widgets.extend(_build_segment_widget(segment, transform, prefix if i == 0 else '')
                   for i, segment in enumerate(segments))
    return widgets


def _text_widget(markup, *, link_attr_map=None):
    if any(isinstance(item, mywid.Link) for _, item in Renderer._markup_spans(markup)):
        return mywid.HyperText(markup, link_attr_map=link_attr_map)
    return mywid.SearchableText(markup)


def _build_segment_widget(segment, transform, prefix):
    """Build a widget from a structured segment and a commentlink transform."""
    match segment:
        case ('text', markup):
            markup = transform(markup)
            return _text_widget([prefix, markup] if prefix else markup)
        case ('code_block', markup):
            # The renderer has already applied commentlinks to eligible lines.
            text = _text_widget(markup, link_attr_map={
                'link': 'link-on-md-blockcode',
                'focused-link': 'focused-link-on-md-blockcode',
            })
            return urwid.AttrMap(text, 'md-blockcode')
        case ('details', summary, markup):
            body = _text_widget(transform(markup))
            return mywid.CollapsibleSection(summary, urwid.Padding(body, left=2))
        case _:
            raise ValueError(f'Unknown Markdown segment: {segment[0]}')


class _DetailsTags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        if tag == 'details':
            self.tags.append(('open', self.getpos()))

    def handle_endtag(self, tag):
        if tag == 'details':
            self.tags.append(('close', self.getpos()))


def _details_tags(raw):
    """Return details tags and their source positions in document order."""
    if not raw:
        return []
    parser = _DetailsTags()
    try:
        parser.feed(raw)
        parser.close()
    except ValueError:
        # Ignore the entire HTML block, including any partial tag matches.
        return []
    return parser.tags


class Renderer:
    def __init__(self, app):
        self.log = logging.getLogger('hubtty.markdown')
        self.app = app
        self._parser = mistune.create_markdown(
            renderer='ast',
            plugins=['strikethrough', 'table', 'task_lists'])

    @staticmethod
    def _extract_summary(raw_html):
        """Extract <summary> text from a <details> opening block_html."""
        match = re.search(r'<summary[^>]*>(.*?)</summary>',
                          raw_html, re.DOTALL | re.IGNORECASE)
        if match:
            # Strip any remaining HTML tags from the summary text.
            summary = re.sub(r'<[^>]+>', '', match.group(1)).strip()
            return summary or 'Details'
        return 'Details'

    @staticmethod
    def _plain_text_len(markup):
        """Calculate the display width of urwid text markup.

        Uses terminal-aware column widths so that CJK characters and
        emoji (which occupy two cells) are measured correctly.
        """
        if isinstance(markup, str):
            return calc_width(markup, 0, len(markup))
        if isinstance(markup, list):
            return sum(Renderer._plain_text_len(item) for item in markup)
        if isinstance(markup, tuple):
            return Renderer._plain_text_len(markup[1])
        if isinstance(markup, mywid.Link):
            return calc_width(markup.text, 0, len(markup.text))
        return 0

    def _render_table(self, element):
        """Render a markdown table element as formatted urwid text markup."""
        header_cells = []
        body_rows = []

        for child in element.get('children', []):
            if child['type'] == 'table_head':
                header_cells = [
                    self.toUrwidMarkup(cell.get('children', []))
                    for cell in child.get('children', [])
                ]
            elif child['type'] == 'table_body':
                for row in child.get('children', []):
                    body_rows.append([
                        self.toUrwidMarkup(cell.get('children', []))
                        for cell in row.get('children', [])
                    ])

        all_rows = ([header_cells] if header_cells else []) + body_rows
        if not all_rows or not all_rows[0]:
            return []

        num_cols = max(len(row) for row in all_rows)
        col_widths = [0] * num_cols
        for row in all_rows:
            for i, cell in enumerate(row):
                w = self._plain_text_len(cell)
                if w > col_widths[i]:
                    col_widths[i] = w

        text = []
        for row_idx, row in enumerate(all_rows):
            for i in range(num_cols):
                cell = row[i] if i < len(row) else ''
                width = self._plain_text_len(cell)
                padding = ' ' * max(0, col_widths[i] - width)
                if header_cells and row_idx == 0:
                    # Include padding inside the styled tuple so the
                    # full column width renders with the header style.
                    if isinstance(cell, list):
                        text.append(('md-strong', cell + [padding]))
                    else:
                        text.append(('md-strong', cell + padding))
                else:
                    if isinstance(cell, list):
                        text.extend(cell)
                    else:
                        text.append(cell)
                    text.append(padding)
                if i < num_cols - 1:
                    text.append('  ')
            text.append('\n')
            if header_cells and row_idx == 0:
                sep = '  '.join('\u2500' * w for w in col_widths)
                text.append(('md-thematicbreak', sep))
                text.append('\n')

        return text

    @staticmethod
    def _markup_spans(item, attr=None):
        """Flatten nested markup without losing attributes or link objects."""
        if isinstance(item, tuple):
            yield from Renderer._markup_spans(item[1], item[0])
        elif isinstance(item, list):
            for child in item:
                yield from Renderer._markup_spans(child, attr)
        else:
            yield attr, item

    @staticmethod
    def _span_lines(spans):
        """Yield line spans and a separate newline span, if present."""
        line = []
        for attr, item in spans:
            if isinstance(item, str):
                for i, part in enumerate(item.split('\n')):
                    if i:
                        yield line, (attr, '\n')
                        line = []
                    if part:
                        line.append((attr, part))
            else:
                line.append((attr, item))
        if line:
            yield line, None

    def _insert_line_prefix(self, markup, prefix):
        """Prefix each source line, including lines inside styled markup."""
        result = []
        for line, newline in self._span_lines(self._markup_spans(markup)):
            result.append(prefix)
            result.extend(item if attr is None else (attr, item)
                          for attr, item in line)
            if newline is not None:
                attr, item = newline
                result.append(item if attr is None else newline)
        return result

    def _group_details(self, nodes):
        """Group AST *nodes* by extracting ``<details>`` blocks.

        Returns a list of segment tuples whose payloads are raw AST
        node lists (not yet rendered to urwid markup):

        * ``('text', node_list)`` — regular AST nodes
        * ``('details', summary_str, node_list)`` — ``<details>``
          section
        """
        segments = []
        current_nodes = []
        details_stack = []  # list of (summary, node_list)

        for node in nodes:
            raw = node.get('raw', '') if node['type'] == 'block_html' else ''
            tags = _details_tags(raw)
            if not tags:
                (details_stack[-1][1] if details_stack else current_nodes).append(node)
                continue

            # Limit summary extraction to the HTML before the next details tag.
            line_starts = [0, *(match.end() for match in re.finditer('\n', raw))]
            offsets = [line_starts[line - 1] + col for _, (line, col) in tags]
            offsets.append(len(raw))
            for i, (tag, _) in enumerate(tags):
                if tag == 'open':
                    if current_nodes:
                        segments.append(('text', current_nodes))
                        current_nodes = []
                    summary = self._extract_summary(raw[offsets[i]:offsets[i + 1]])
                    details_stack.append((summary, []))
                elif details_stack:
                    summary, detail_nodes = details_stack.pop()
                    if details_stack:
                        # Fold nested details into the parent as plain content.
                        details_stack[-1][1].extend(detail_nodes)
                    else:
                        segments.append(('details', summary, detail_nodes))

        # Handle any unclosed <details> blocks.
        while details_stack:
            summary, detail_nodes = details_stack.pop()
            segments.append(('details', summary, detail_nodes))

        if current_nodes:
            segments.append(('text', current_nodes))

        return segments

    def toUrwidMarkup(self, ast, code_line_transform=None):
        def render_nodes(nodes):
            return self.toUrwidMarkup(nodes, code_line_transform)

        text = []
        for element in ast:
            match element['type']:
                case 'text':
                    text.append(element.get('raw', ''))
                case 'strong':
                    text.append(('md-strong', render_nodes(element['children'])))
                case 'emphasis':
                    text.append(('md-emphasis', render_nodes(element['children'])))
                case 'strikethrough':
                    text.append(('md-strikethrough', render_nodes(element['children'])))
                case 'heading':
                    level = element.get('attrs', {}).get('level', 1)
                    text.append(('md-heading', ["#" * level, " ", render_nodes(element['children']), "\n"]))
                case 'paragraph':
                    # Add newline before paragraphs if needed
                    if self.needsNewLine(text):
                        text.append("\n")
                    text.extend(render_nodes(element['children']))
                    text.append("\n")
                case 'newline' | 'blank_line' | 'softbreak' | 'linebreak':
                    text.append("\n")
                case 'thematic_break':
                    text.append(('md-thematicbreak', "\n———————————————\n\n"))
                case 'block_quote':
                    inner = render_nodes(element['children'])
                    prefixed = self._insert_line_prefix(
                        inner, '│ ')
                    text.append(('md-blockquote', prefixed))
                case 'block_code':
                    text.extend(self._render_code_block_markup(element, code_line_transform))
                case 'table':
                    if self.needsNewLine(text):
                        text.append("\n")
                    text.extend(self._render_table(element))
                case 'table_head' | 'table_body' | 'table_row' | 'table_cell':
                    # Handled by _render_table; fallback if reached directly.
                    if 'children' in element:
                        text.extend(render_nodes(element['children']))
                case 'inline_html':
                    raw = element.get('raw', '')
                    if raw.lower().startswith(('<br', '<br/')):
                        text.append("\n")
                    # else: silently drop other inline HTML
                case 'image' | 'block_html' | 'blank_line':
                    # image, HTML comments, and blank lines - do nothing
                    pass
                case 'codespan':
                    text.append(('md-codespan', element.get('raw', '')))
                case 'list':
                    attrs = element.get('attrs', {})
                    ordered = attrs.get('ordered', False)
                    depth = attrs.get('depth', 0)
                    if ordered:
                        idx = 1
                        for li in element['children']:
                            indent = "  " * depth
                            text.append(('md-list-bullet',
                                         indent + "%s. " % idx))
                            text.extend(render_nodes([li]))
                            idx += 1
                    else:
                        bullet = '\u25e6 ' if depth else '\u2022 '
                        for li in element['children']:
                            indent = "  " * depth
                            text.append(('md-list-bullet',
                                         indent + bullet))
                            text.extend(render_nodes([li]))
                case 'task_list_item':
                    checked = element.get('attrs', {}).get(
                        'checked', False)
                    marker = '\u2611 ' if checked else '\u2610 '
                    text.append(('md-checkbox', marker))
                    text.extend(render_nodes(element['children']))
                case 'list_item':
                    text.extend(render_nodes(element['children']))
                case 'block_text':
                    text.extend(render_nodes(element['children']))
                    text.append("\n")
                case 'link':
                    url = element.get('attrs', {}).get('url', '')
                    link_text = ""
                    for child in element['children']:
                        if child.get('raw'):
                            link_text += child['raw']
                        elif child.get('alt'):
                            link_text += child['alt']
                    link = mywid.Link(link_text, 'link', 'focused-link')
                    urwid.connect_signal(link, 'selected',
                        lambda link:self.app.openURL(url))
                    text.append(link)
                case _:
                    self.log.warning("unknown element type: %s", element['type'])
                    if 'children' in element:
                        text.extend(render_nodes(element['children']))
        return text

    def needsNewLine(self, text):
        if len(text) == 0 or text == ["\n"]:
            return False

        last_element = text[-1]
        second_to_last_element = ""
        if len(text) > 1:
            second_to_last_element = text[-2]

        while not isinstance(last_element, str):
            while isinstance(last_element, list):
                if len(last_element) > 1:
                    second_to_last_element = last_element[-2]
                if len(last_element) > 0:
                    last_element = last_element[-1]
                else:
                    # Should not get empty list
                    return False
            while isinstance(last_element, tuple):
                last_element = last_element[-1]
            # Just to make sure we don't enter an infinite loop
            if not (isinstance(last_element, list) or isinstance(last_element, str)):
                return False

        if last_element.endswith("\n\n"):
            return False

        if last_element == "\n":
            # Need to look in second to last element
            while not isinstance(second_to_last_element, str):
                while isinstance(second_to_last_element, list):
                    if len(second_to_last_element) > 0:
                        second_to_last_element = second_to_last_element[-1]
                    else:
                        # Should not get empty list
                        return False
                while isinstance(second_to_last_element, tuple):
                    second_to_last_element = second_to_last_element[-1]
                # Just to make sure we don't enter an infinite loop
                if not (isinstance(second_to_last_element, list) or isinstance(second_to_last_element, str)):
                    return False

            if second_to_last_element.endswith("\n"):
                return False

        return True
        

    def render(self, text, *, code_line_transform=None):
        """Render flat urwid markup, with the same code hook as render_structured."""
        if not text:
            return []
        ast = self._parser(text)
        return self.toUrwidMarkup(ast, code_line_transform)

    def _expand_blockquote_details(self, ast):
        """Lift ``<details>`` blocks out of block-quotes.

        When a ``block_quote`` node's children contain ``<details>``
        sections, the quote is split so that each details section
        becomes a top-level segment (processable by
        ``_group_details`` / ``render_structured``) while the
        surrounding text stays in separate ``block_quote`` nodes.
        """
        result = []
        for node in ast:
            if node['type'] != 'block_quote':
                result.append(node)
                continue

            sub = self._group_details(node['children'])
            if not any(s[0] == 'details' for s in sub):
                result.append(node)
                continue

            # Split the blockquote.
            for seg in sub:
                if seg[0] == 'text':
                    if seg[1]:
                        result.append({
                            'type': 'block_quote',
                            'children': seg[1],
                        })
                else:
                    _, summary, detail_nodes = seg
                    result.append({
                        'type': 'block_html',
                        'raw': '<details><summary>%s</summary>'
                               % summary,
                    })
                    result.extend(detail_nodes)
                    result.append({
                        'type': 'block_html',
                        'raw': '</details>',
                    })

        return result

    def _render_code_spans(self, spans, transform):
        """Apply commentlinks to unstyled lines before adding code styles."""
        def styled(span):
            attr, text = span
            return (f'{attr}-on-md-blockcode', text) if attr else text

        if transform is None:
            yield from map(styled, spans)
            return

        for line, newline in self._span_lines(spans):
            if line and all(attr is None for attr, _ in line):
                plain = ''.join(text for _, text in line)
                for item in transform([plain]):
                    # Uncolored replacements inherit the code background.
                    yield item[1] if isinstance(item, tuple) and item[0] is None else item
            else:
                yield from map(styled, line)
            if newline is not None:
                yield styled(newline)

    def _expand_code_tabs(self, chunks, tab_size):
        """Expand display tabs without resetting tab stops at markup boundaries."""
        column = 0
        for chunk in chunks:
            for attr, item in self._markup_spans(chunk):
                is_link = isinstance(item, mywid.Link)
                text = item.text if is_link else item
                if '\t' in text:
                    prefix = ' ' * (column % tab_size)
                    text = (prefix + text).expandtabs(tab_size)[len(prefix):]
                    if is_link:
                        display_link = mywid.Link(text, item.getAttr(False), item.getAttr(True))
                        urwid.connect_signal(display_link, 'selected',
                                             lambda _, source=item: source.select())
                        item = display_link
                    else:
                        item = text
                line_break = max(text.rfind('\n'), text.rfind('\r'))
                if line_break == -1:
                    column += len(text)
                else:
                    column = len(text) - line_break - 1
                yield item if attr is None else (attr, item)

    def _render_code_block_markup(self, node, code_line_transform, *, standalone=False):
        """Render a fence, optionally transforming unstyled highlighted lines."""
        info = node.get('attrs', {}).get('info', '') or ''
        raw_code = node.get('raw', '')
        tab_size = 4
        info_parts = info.split(maxsplit=1)
        language = info_parts[0] if info_parts else ''
        spans = []
        if language and self.app.config.syntax_highlighting:
            spans = highlight_code(
                language, raw_code,
                max_file_size=self.app.config.max_highlight_size)
        if spans:
            body = self._expand_code_tabs(
                self._render_code_spans(spans, code_line_transform), tab_size)
        else:
            body = [raw_code.expandtabs(tab_size)]
        fence_attr = 'syn-comment-on-md-blockcode'
        # A standalone widget needs no newline after its last row.
        closing = '```' if standalone else '```\n'
        return [('md-blockcode', [(fence_attr, f'```{info}\n'), *body,
                                  (fence_attr, closing)])]

    @staticmethod
    def _trim_segment_newline(markup):
        """Remove the newline supplied by the next widget boundary."""
        if isinstance(markup, str):
            return markup.removesuffix('\n')
        if isinstance(markup, tuple):
            return (markup[0], Renderer._trim_segment_newline(markup[1]))
        if isinstance(markup, list) and markup:
            return [*markup[:-1], Renderer._trim_segment_newline(markup[-1])]
        return markup

    def _render_node_segments(self, nodes, code_line_transform, *, track_details=False):
        """Yield text runs and standalone code blocks in source order."""
        current = []
        details_depth = 0
        for node in nodes:
            if track_details and node['type'] == 'block_html':
                for tag, _ in _details_tags(node.get('raw', '')):
                    if tag == 'open':
                        details_depth += 1
                    elif details_depth:
                        details_depth -= 1

            if details_depth or node['type'] != 'block_code':
                current.append(node)
                continue

            markup = self.toUrwidMarkup(current, code_line_transform)
            if markup:
                yield ('text', self._trim_segment_newline(markup))
            current = []
            yield ('code_block', self._render_code_block_markup(
                node, code_line_transform, standalone=True))

        markup = self.toUrwidMarkup(current, code_line_transform)
        if markup:
            yield ('text', markup)

    def render_structured(self, text, *, code_line_transform=None,
                          collapse_details=True):
        """Render markdown into structured segments.

        If provided, *code_line_transform* takes and returns a markup list
        for each unstyled body line in a highlighted code block. The list
        initially contains the line text without its newline and with tabs
        intact. Tabs are expanded for display after the transform.
        With *collapse_details* disabled, details bodies are included in
        the surrounding text, with their code blocks kept inline.

        Returns a list of segment tuples:

        * ``('text', urwid_markup_list)`` — plain content
        * ``('code_block', urwid_markup_list)`` — fenced code
          block (use ``build_segment_widgets`` for a full-width background)
        * ``('details', summary_str, urwid_markup_list)`` —
          collapsible ``<details>`` section
        """
        if not text:
            return [('text', [])]

        ast = self._parser(text)
        if not collapse_details:
            segments = list(self._render_node_segments(
                ast, code_line_transform, track_details=True))
            return segments or [('text', [])]

        segments = []
        for seg in self._group_details(self._expand_blockquote_details(ast)):
            if seg[0] == 'text':
                segments.extend(self._render_node_segments(seg[1], code_line_transform))
            else:
                _, summary, nodes = seg
                markup = self.toUrwidMarkup(nodes, code_line_transform)
                segments.append(('details', summary, markup))
        return segments or [('text', [])]
