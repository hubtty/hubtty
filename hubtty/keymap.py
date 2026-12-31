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

import re

import urwid

# urwid command map:
REDRAW_SCREEN = urwid.REDRAW_SCREEN
CURSOR_UP = urwid.CURSOR_UP
CURSOR_DOWN = urwid.CURSOR_DOWN
CURSOR_LEFT = urwid.CURSOR_LEFT
CURSOR_RIGHT = urwid.CURSOR_RIGHT
CURSOR_PAGE_UP = urwid.CURSOR_PAGE_UP
CURSOR_PAGE_DOWN = urwid.CURSOR_PAGE_DOWN
CURSOR_MAX_LEFT = urwid.CURSOR_MAX_LEFT
CURSOR_MAX_RIGHT = urwid.CURSOR_MAX_RIGHT
ACTIVATE = urwid.ACTIVATE
# Global hubtty commands:
KILL = 'kill'
YANK = 'yank'
YANK_POP = 'yank pop'
UNDO = 'undo'
REDO = 'redo'
WORD_LEFT = 'cursor word left'
WORD_RIGHT = 'cursor word right'
DELETE_SPACE_WORD_LEFT = 'delete space word left'
PREV_SCREEN = 'previous screen'
TOP_SCREEN = 'top screen'
HELP = 'help'
QUIT = 'quit'
PR_SEARCH = 'pull request search'
REFINE_PR_SEARCH = 'refine pull request search'
LIST_HELD = 'list held pull requests'
SYNC_TASKS = 'sync tasks'
INTERACTIVE_SEARCH = 'interactive search'
NEXT_SEARCH_RESULT = 'next search result'
PREV_SEARCH_RESULT = 'previous search result'
# Pull requests screen:
TOGGLE_REVIEWED = 'toggle reviewed'
TOGGLE_HIDDEN = 'toggle hidden'
TOGGLE_STARRED = 'toggle starred'
TOGGLE_HELD = 'toggle held'
TOGGLE_MARK = 'toggle process mark'
REVIEW = 'review'
DIFF = 'diff'
INTERDIFF = 'interdiff'
SEARCH_RESULTS = 'search results'
NEXT_PR = 'next pull request'
PREV_PR = 'previous pull request'
TOGGLE_HIDDEN_COMMENTS = 'toggle hidden comments'
CLOSE_PR = 'close pull request'
REOPEN_PR = 'reopen pull request'
REBASE_PR = 'rebase pull request'
REFRESH = 'refresh'
EDIT_LABELS = 'edit labels'
EDIT_PULL_REQUEST = 'edit pull request'
MERGE_PR = 'merge pull request'
APPROVE_WORKFLOW_RUNS = 'approve workflow runs'
SORT_BY_NUMBER = 'sort by number'
SORT_BY_UPDATED = 'sort by updated'
SORT_BY_LAST_SEEN = 'sort by last seen'
SORT_BY_REVERSE = 'reverse the sort'
# Repository list screen:
TOGGLE_LIST_REVIEWED = 'toggle list reviewed'
TOGGLE_LIST_SUBSCRIBED = 'toggle list subscribed'
TOGGLE_SUBSCRIBED = 'toggle subscribed'
NEW_REPOSITORY_TOPIC = 'new repository topic'
DELETE_REPOSITORY_TOPIC = 'delete repository topic'
MOVE_REPOSITORY_TOPIC = 'move to repository topic'
COPY_REPOSITORY_TOPIC = 'copy to repository topic'
REMOVE_REPOSITORY_TOPIC = 'remove from repository topic'
RENAME_REPOSITORY_TOPIC = 'rename repository topic'
# Diff screens:
# SELECT_PATCHSETS = 'select patchsets'
NEXT_SELECTABLE = 'next selectable'
PREV_SELECTABLE = 'prev selectable'
NEXT_COMMIT = 'next commit'
PREV_COMMIT = 'prev commit'
TOGGLE_DIFF_VIEW = 'toggle diff view'
TOGGLE_GENERATED_FILES = 'toggle generated files'
# Special:
FURTHER_INPUT = 'further input'

DEFAULT_KEYMAP = {
    REDRAW_SCREEN: 'ctrl l',
    CURSOR_UP: 'up',
    CURSOR_DOWN: 'down',
    CURSOR_LEFT: 'left',
    CURSOR_RIGHT: 'right',
    CURSOR_PAGE_UP: ['page up', 'meta v'],
    CURSOR_PAGE_DOWN: ['page down', 'ctrl v'],
    CURSOR_MAX_LEFT: ['home', 'ctrl a'],
    CURSOR_MAX_RIGHT: ['end', 'ctrl e'],
    ACTIVATE: 'enter',
    KILL: 'ctrl k',
    YANK: 'ctrl y',
    YANK_POP: 'meta y',
    UNDO: 'ctrl z',
    REDO: 'ctrl r',
    WORD_LEFT: 'meta b',
    WORD_RIGHT: 'meta f',
    DELETE_SPACE_WORD_LEFT: 'ctrl w',

    PREV_SCREEN: 'esc',
    TOP_SCREEN: 'meta home',
    HELP: ['f1', '?'],
    QUIT: ['ctrl q'],
    PR_SEARCH: 'ctrl o',
    REFINE_PR_SEARCH: 'meta o',
    LIST_HELD: 'f12',
    SYNC_TASKS: 'ctrl t',
    INTERACTIVE_SEARCH: 'ctrl s',
    NEXT_SEARCH_RESULT: 'f3',
    PREV_SEARCH_RESULT: 'shift f3',

    TOGGLE_REVIEWED: 'v',
    TOGGLE_HIDDEN: 'k',
    TOGGLE_STARRED: '*',
    TOGGLE_HELD: '!',
    TOGGLE_MARK: '%',
    REVIEW: 'r',
    DIFF: 'd',
    INTERDIFF: 'D',
    SEARCH_RESULTS: 'u',
    NEXT_PR: 'n',
    PREV_PR: 'p',
    TOGGLE_HIDDEN_COMMENTS: 't',
    CLOSE_PR: 'meta c',
    REOPEN_PR: 'ctrl e',
    REBASE_PR: 'ctrl b',
    REFRESH: 'ctrl r',
    EDIT_LABELS: 'meta l',
    EDIT_PULL_REQUEST: 'ctrl d',
    MERGE_PR: 'meta m',
    APPROVE_WORKFLOW_RUNS: 'meta a',
    SORT_BY_NUMBER: [['S', 'n']],
    SORT_BY_UPDATED: [['S', 'u']],
    SORT_BY_LAST_SEEN: [['S', 's']],
    SORT_BY_REVERSE: [['S', 'r']],

    TOGGLE_LIST_REVIEWED: 'l',
    TOGGLE_LIST_SUBSCRIBED: 'L',
    TOGGLE_SUBSCRIBED: 's',
    NEW_REPOSITORY_TOPIC: [['T', 'n']],
    DELETE_REPOSITORY_TOPIC: [['T', 'delete']],
    MOVE_REPOSITORY_TOPIC: [['T', 'm']],
    COPY_REPOSITORY_TOPIC: [['T', 'c']],
    REMOVE_REPOSITORY_TOPIC: [['T', 'D']],
    RENAME_REPOSITORY_TOPIC: [['T', 'r']],

    # SELECT_PATCHSETS: 'p',
    NEXT_SELECTABLE: 'tab',
    PREV_SELECTABLE: 'shift tab',
    NEXT_COMMIT: '>',
    PREV_COMMIT: '<',
    TOGGLE_DIFF_VIEW: 'f2',
    TOGGLE_GENERATED_FILES: 'G',
}

# Hi vi users!  Add more things here!  This overrides the default
# keymap, so anything not defined here will just use what's defined
# above.
VI_KEYMAP = {
    QUIT: [[':', 'q'], 'ctrl q'],
    CURSOR_LEFT: ['h', 'left'],
    CURSOR_DOWN: ['j', 'down'],
    CURSOR_UP: ['k', 'up'],
    CURSOR_RIGHT: ['l', 'right'],
    CURSOR_PAGE_UP: ['ctrl u', 'page up'],
    # 'ctrl d' mapping conflicts with EDIT_PULL_REQUEST
    CURSOR_PAGE_DOWN: ['ctrl d', 'page down'],
    # The `gg` repetition doesn't seem to work, we bind `g` instead
    CURSOR_MAX_LEFT: ['g', '^', 'home', 'ctrl a'],
    CURSOR_MAX_RIGHT: ['G', '$', 'end'],
    INTERACTIVE_SEARCH: '/',
    NEXT_SEARCH_RESULT: 'n',
    PREV_SEARCH_RESULT: 'N',
    NEXT_PR: [[']', 'p']],
    PREV_PR: [['[', 'p']],
    TOGGLE_REVIEWED: [['t', 'r']],
    TOGGLE_HIDDEN: [['t', 'h']],
    TOGGLE_LIST_REVIEWED: [['t', 'R']],
    TOGGLE_LIST_SUBSCRIBED: 'L',
    TOGGLE_DIFF_VIEW: [['t', 'd']],
    TOGGLE_GENERATED_FILES: [['t', 'g']],

    EDIT_PULL_REQUEST: 'ctrl e',
    INTERDIFF: 'D',
}

URWID_COMMANDS = frozenset((
    urwid.REDRAW_SCREEN,
    urwid.CURSOR_UP,
    urwid.CURSOR_DOWN,
    urwid.CURSOR_LEFT,
    urwid.CURSOR_RIGHT,
    urwid.CURSOR_PAGE_UP,
    urwid.CURSOR_PAGE_DOWN,
    urwid.CURSOR_MAX_LEFT,
    urwid.CURSOR_MAX_RIGHT,
    urwid.ACTIVATE,
    KILL,
    YANK,
    YANK_POP,
    UNDO,
    REDO,
    WORD_LEFT,
    WORD_RIGHT,
    DELETE_SPACE_WORD_LEFT,
))

FORMAT_SUBS = (
    (re.compile('ctrl '), 'CTRL-'),
    (re.compile('meta '), 'META-'),
    (re.compile(r'f(\d+)'), 'F\\1'),
    (re.compile(r'([a-z][a-z]+)'), lambda x: x.group(1).upper()),
    )

def formatKey(key):
    if type(key) == type([]):
        return  ''.join([formatKey(k) for k in key])
    for subre, repl in FORMAT_SUBS:
        key = subre.sub(repl, key)
    return key

class Key:
    def __init__(self, key):
        self.key = key
        self.keys = {}
        self.commands = []

    def addKey(self, key):
        if key not in self.keys:
            self.keys[key] = Key(key)
        return self.keys[key]

    def __repr__(self):
        return f'{self.__class__.__name__} {self.key} {self.keys.keys()}'

class KeyMap:
    def __init__(self, config):
        # key -> [commands]
        self.keytree = Key(None)
        self.commandmap = {}
        self.multikeys = ''
        self.update(DEFAULT_KEYMAP)
        self.update(config)

    def update(self, config):
        # command -> [keys]
        for command, keys in config.items():
            if command == 'name':
                continue
            command = command.replace('-', ' ')
            if type(keys) != type([]):
                keys = [keys]
            self.commandmap[command] = keys
        self.keytree = Key(None)
        for command, keys in self.commandmap.items():
            for key in keys:
                if isinstance(key, list):
                    # This is a command series
                    tree = self.keytree
                    for i, innerkey in enumerate(key):
                        tree = tree.addKey(innerkey)
                        if i+1 == len(key):
                            tree.commands.append(command)
                else:
                    tree = self.keytree.addKey(key)
                    tree.commands.append(command)

    def getCommands(self, keys):
        if not keys:
            return []
        tree = self.keytree
        for key in keys:
            tree = tree.keys.get(key)
            if not tree:
                return []
        ret = tree.commands[:]
        if tree.keys:
            ret.append(FURTHER_INPUT)
        return ret

    def getFurtherCommands(self, keys):
        if not keys:
            return []
        tree = self.keytree
        for key in keys:
            tree = tree.keys.get(key)
            if not tree:
                return []
        return self._getFurtherCommands('', tree)

    def _getFurtherCommands(self, keys, tree):
        if keys:
            ret = [(formatKey(keys), tree.commands[:])]
        else:
            ret = []
        for subtree in tree.keys.values():
            ret.extend(self._getFurtherCommands(keys + subtree.key, subtree))
        return ret

    def getKeys(self, command):
        return self.commandmap.get(command, [])

    def updateCommandMap(self):
        "Update the urwid command map with this keymap"
        for key in self.keytree.keys.values():
            for command in key.commands:
                if command in URWID_COMMANDS:
                    urwid.command_map[key.key]=command

    def formatKeys(self, command):
        keys = self.getKeys(command)
        keys = [formatKey(k) for k in keys]
        return ' or '.join(keys)
