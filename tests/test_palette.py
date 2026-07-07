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

import pytest
import urwid

from hubtty import palette, syntax


@pytest.mark.parametrize('light', [False, True], ids=['dark', 'light'])
def test_markdown_variants_share_code_background(light):
    theme = palette.Palette(palette.LIGHT_PALETTE if light else {}, light=light)
    code_style = theme.getPaletteItem('md-blockcode')
    for attr in (*syntax.SYNTAX_PALETTE, 'link', 'focused-link'):
        style = theme.getPaletteItem(f'{attr}-on-md-blockcode')
        assert (style[1], style[4]) == (code_style[1], code_style[4]), attr


@pytest.mark.parametrize(('code_style', 'high_background'), [
    (['white', 'dark blue'], 'dark blue'),
    (['white', 'dark blue', '', '#fff', '#026'], '#026'),
], ids=['basic', 'high-color'])
def test_markdown_variant_uses_custom_background_and_foreground(code_style, high_background):
    theme = palette.Palette({'md-blockcode': code_style})
    theme.update({'syn-builtin': ['yellow,bold', '', 'bold', '#fd0,bold', '']})
    assert theme.getPaletteItem('syn-builtin-on-md-blockcode') == [
        'yellow,bold', 'dark blue', 'bold', '#fd0,bold', high_background,
    ]


@pytest.mark.parametrize('code_alias', ['header', 'error'])
def test_markdown_palette_derives_styles_from_urwid_aliases(code_alias):
    theme = palette.Palette({
        'header': ['white,bold', 'dark blue', 'bold', '#fff,bold', '#026'],
        'error': ['header'],
        'table-header': ['yellow,underline', 'dark gray', 'underline', '#fd0,underline', '#444'],
        'md-blockcode': [code_alias],
        'link': ['table-header'],
        'focused-link': ['link'],
        'syn-builtin': ['focused-link'],
        'syn-comment-on-md-blockcode': ['header'],
    })
    entries = theme.getPalette()
    screen = urwid.display.raw.Screen()
    screen.register_palette(entries)

    for attr in ('link', 'focused-link', 'syn-builtin'):
        assert theme.getPaletteItem(f'{attr}-on-md-blockcode') == [
            'yellow,underline', 'dark blue', 'underline', '#fd0,underline', '#026',
        ]
    assert ('md-blockcode', code_alias) in entries
    assert ('focused-link', 'link') in entries
    assert ('syn-comment-on-md-blockcode', 'header') in entries


@pytest.mark.parametrize('update', [False, True], ids=['new', 'update'])
def test_markdown_palette_registers_targets_before_aliases(update):
    config = {
        'filename': ['link-on-md-blockcode'],
        'ticket-color': ['link-on-md-blockcode'],
        'syn-number-on-md-blockcode': ['custom-color'],
        'custom-color': ['yellow', 'dark blue'],
        'md-blockcode': ['white', 'dark blue'],
    }
    if update:
        theme = palette.Palette({})
        theme.update(config)
    else:
        theme = palette.Palette(config)

    entries = theme.getPalette()
    urwid.display.raw.Screen().register_palette(entries)
    styles = {name: style for name, *style in entries}
    assert styles['filename'] == styles['ticket-color'] == ['link-on-md-blockcode']
    assert styles['link-on-md-blockcode'][1] == 'dark blue'
    assert styles['syn-number-on-md-blockcode'] == ['custom-color']


@pytest.mark.parametrize('update', [False, True], ids=['new', 'update'])
def test_markdown_palette_generates_styles_from_aliases_to_generated_styles(update):
    config = {
        'syn-string': ['syn-comment-on-md-blockcode'],
        'syn-comment': ['syn-keyword-on-md-blockcode'],
        'syn-keyword': ['yellow,bold', '', 'bold', '#fd0,bold', ''],
        'md-blockcode': ['white', 'dark blue', '', '#fff', '#026'],
    }
    if update:
        theme = palette.Palette({})
        theme.update(config)
    else:
        theme = palette.Palette(config)

    def assert_styles(bg, bg_hi):
        entries = theme.getPalette()
        urwid.display.raw.Screen().register_palette(entries)
        assert ('syn-comment', 'syn-keyword-on-md-blockcode') in entries
        for attr in ('syn-keyword', 'syn-comment', 'syn-string'):
            assert theme.getPaletteItem(f'{attr}-on-md-blockcode') == [
                'yellow,bold', bg, 'bold', '#fd0,bold', bg_hi,
            ]

    assert_styles('dark blue', '#026')
    theme.update({'md-blockcode': ['white', 'dark magenta']})
    assert_styles('dark magenta', 'dark magenta')


def test_markdown_palette_preserves_explicit_variants_on_update():
    explicit = ['black', 'light gray']
    theme = palette.Palette({'syn-comment-on-md-blockcode': explicit})
    diff_entry = theme.getPaletteItem('syn-builtin-on-added-line')
    theme.update({
        'md-blockcode': ['white', 'dark blue'],
        'syn-builtin': ['yellow', ''],
        'link': ['brown,underline', '', 'underline', '#fa0,underline', ''],
        'focused-link': ['white,bold', ''],
    })
    assert theme.getPaletteItem('syn-comment-on-md-blockcode') == explicit
    assert 'focused-syn-comment-on-md-blockcode' not in theme.palette
    assert theme.getPaletteItem('syn-builtin-on-added-line') == diff_entry
    assert theme.getPaletteItem('link-on-md-blockcode') == [
        'brown,underline', 'dark blue', 'underline', '#fa0,underline', 'dark blue']
    assert theme.getPaletteItem('focused-link-on-md-blockcode') == [
        'white,bold', 'dark blue', '', 'white,bold', 'dark blue']
