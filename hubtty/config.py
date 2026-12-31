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
import os
import re
import site
from shutil import copyfile
import sys
from xdg import BaseDirectory
import yaml

from urwid.str_util import calc_width
import voluptuous as v

import hubtty.auth
import hubtty.commentlink
import hubtty.palette
import hubtty.keymap

CONFIG_PATH = os.path.join(BaseDirectory.save_config_path('hubtty'), 'hubtty.yaml')
SECURE_CONFIG_PATH = os.path.join(BaseDirectory.save_config_path('hubtty'), 'hubtty_auth.yaml')

class ConfigSchema:
    server = {v.Required('name'): str,
              'api-url': str,
              'url': str,
              'dburi': str,
              v.Required('git-root'): str,
              'git-url': str,
              'log-file': str,
              'lock-file': str,
              'additional-repositories': [str],
              'socket': str,
              }

    servers = [server]

    _sort_by = v.Any('number', 'updated', 'last-seen', 'repository')
    sort_by = v.Any(_sort_by, [_sort_by])

    text_replacement = {'text': v.Any(str,
                                      {'color': str,
                                       v.Required('text'): str})}

    link_replacement = {'link': {v.Required('url'): str,
                                 v.Required('text'): str}}

    search_replacement = {'search': {v.Required('query'): str,
                                     v.Required('text'): str}}

    replacement = v.Any(text_replacement, link_replacement, search_replacement)

    palette = {v.Required('name'): str,
               v.Match('(?!name)'): [str]}

    palettes = [palette]

    commentlink = {v.Required('match'): str,
                   v.Required('replacements'): [replacement],
                   'test-result': str}

    commentlinks = [commentlink]

    dashboard = {v.Required('name'): str,
                 v.Required('query'): str,
                 v.Optional('sort-by'): sort_by,
                 v.Optional('reverse'): bool,
                 v.Required('key'): str}

    dashboards = [dashboard]

    reviewkey = {v.Required('approval'): v.Any('REQUEST_CHANGES', 'COMMENT', 'APPROVE'),
                 v.Optional('message'): str,
                 v.Optional('description'): str,
                 v.Optional('draft'): bool,
                 v.Optional('merge'): bool,
                 v.Required('key'): str}

    reviewkeys = [reviewkey]

    custom_command = {v.Required('key'): str,
                      v.Required('command'): str,
                      v.Optional('description'): str,
                      v.Optional('show-output'): bool,
                      v.Optional('timeout'): v.All(int, v.Range(min=1)),
                      v.Optional('context'): [v.Any(
                          'repository-list', 'pull-request-list',
                          'pull-request', 'diff')]}

    custom_commands = [custom_command]

    hide_comment = {v.Required('author'): str}

    hide_comments = [hide_comment]

    pr_list_options = {'sort-by': sort_by,
                       'reverse': bool}

    keymap = {v.Required('name'): str,
              v.Match('(?!name)'): v.Any([[str], str], [str], str)}

    keymaps = [keymap]

    thresholds = [int, int, int, int, int, int, int, int]
    size_column = {v.Required('type'): v.Any('graph', 'split-graph', 'number',
                                             'disabled', None),
                   v.Optional('thresholds'): thresholds}

    @staticmethod
    def _validate_tab_marker(marker):
        if marker and (not marker.isprintable()
                       or calc_width(marker, 0, len(marker)) != 1):
            raise v.Invalid(
                'must be empty or printable and exactly one terminal column wide')
        return marker

    def getSchema(self, data):
        schema = v.Schema({v.Required('servers'): self.servers,
                           'palettes': self.palettes,
                           'palette': str,
                           'keymaps': self.keymaps,
                           'keymap': str,
                           'commentlinks': self.commentlinks,
                           'dashboards': self.dashboards,
                           'reviewkeys': self.reviewkeys,
                           'custom-commands': self.custom_commands,
                           'pr-list-query': str,
                           'search-case': v.Any('sensitive', 'insensitive', 'smartcase'),
                           'diff-default': v.Any('first-commit', 'full'),
                           'diff-view': str,
                           'syntax-highlighting': bool,
                           'max-highlight-size': int,
                           'tab-marker': v.All(str, self._validate_tab_marker),
                           'hide-comments': self.hide_comments,
                           # 'thread-prs': bool,
                           'display-times-in-utc': bool,
                           'handle-mouse': bool,
                           'breadcrumbs': bool,
                           'close-pr-on-review': bool,
                           'pr-list-options': self.pr_list_options,
                           'expire-age': str,
                           'ignore-pending-checks': [str],
                           'size-column': self.size_column,
                           'generated-files': [str],
                           'hide-generated-files': bool,
                           })
        return schema

class Config:
    def __init__(self, server=None, palette='default', keymap='default',
                 path=None):
        self.path = self.verifyConfigFile(path)

        try:
            self.config = yaml.safe_load(open(self.path))
        except yaml.YAMLError as e:
            print("error: failed to parse configuration file %s" % self.path)
            print(e)
            sys.exit(1)
        schema = ConfigSchema().getSchema(self.config)
        try:
            schema(self.config)
        except v.MultipleInvalid as e:
            print("error: configuration file %s is not valid" % self.path)
            print(e)
            sys.exit(1)
        server = self.getServer(server)
        self.server = server
        api_url = server.get('api-url', 'https://api.github.com/')
        if not api_url.endswith('/'):
            api_url += '/'
        self.api_url = api_url
        url = server.get('url', 'https://github.com/')
        if not url.endswith('/'):
            url += '/'
        self.url = url
        self.token = self.getToken(server['name'], url)
        self.git_root = os.path.expanduser(server['git-root'])
        git_url = server.get('git-url', 'https://github.com/')
        if not git_url.endswith('/'):
            git_url += '/'
        self.git_url = git_url
        data_path = BaseDirectory.save_data_path('hubtty')
        runtime_path = BaseDirectory.get_runtime_dir(strict=False)
        self.dburi = server.get('dburi', 'sqlite:///' + os.path.join(data_path,
                                                                     'hubtty.db'))
        socket_path = server.get('socket', os.path.join(runtime_path,
                                                        'hubtty.sock'))
        self.socket_path = os.path.expanduser(socket_path)
        log_file = server.get('log-file', os.path.join(data_path,
                                                       'hubtty.log'))
        self.log_file = os.path.expanduser(log_file)
        lock_file = server.get('lock-file', os.path.join(runtime_path,
                                                         'hubtty.%s.lock'
                                                         % server['name']))
        self.lock_file = os.path.expanduser(lock_file)

        self.additional_repositories = server.get('additional-repositories', [])

        self.palettes = {'default': hubtty.palette.Palette({}),
                         'light': hubtty.palette.Palette(
                             hubtty.palette.LIGHT_PALETTE, light=True),
                         }
        for p in self.config.get('palettes', []):
            if p['name'] not in self.palettes:
                self.palettes[p['name']] = hubtty.palette.Palette(p)
            else:
                self.palettes[p['name']].update(p)
        self.palette = self.palettes[self.config.get('palette', palette)]

        self.keymaps = {'default': hubtty.keymap.KeyMap({}),
                        'vi': hubtty.keymap.KeyMap(hubtty.keymap.VI_KEYMAP)}
        for p in self.config.get('keymaps', []):
            if p['name'] not in self.keymaps:
                self.keymaps[p['name']] = hubtty.keymap.KeyMap(p)
            else:
                self.keymaps[p['name']].update(p)
        self.keymap = self.keymaps[self.config.get('keymap', keymap)]

        self.commentlinks = [hubtty.commentlink.CommentLink(c)
                             for c in self.config.get('commentlinks', [])]
        self.commentlinks.append(
            hubtty.commentlink.CommentLink(dict(
                    match="(?P<url>https?://\\S*)",
                    replacements=[
                        dict(link=dict(
                                text="{url}",
                                url="{url}"))])))
        # Cross-repo issue/PR reference: owner/repo#1234
        self.commentlinks.append(
            hubtty.commentlink.CommentLink(dict(
                    match=r"(?<!\w)(?P<cross_repo>[A-Za-z0-9_][A-Za-z0-9_.-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*)#(?P<number>\d+)",
                    replacements=[
                        dict(link=dict(
                                text="{cross_repo}#{number}",
                                url=self.url + "{cross_repo}/issues/{number}"))])))
        # Same-repo issue/PR reference: #1234 (uses {repository} from context)
        self.commentlinks.append(
            hubtty.commentlink.CommentLink(dict(
                    match=r"(?<![/\w])#(?P<number>\d+)\b",
                    replacements=[
                        dict(link=dict(
                                text="#{number}",
                                url=self.url + "{repository}/issues/{number}"))])))

        self.repository_pr_list_query = self.config.get('pr-list-query', 'state:open')
        self.search_case = self.config.get('search-case', 'sensitive')

        self.diff_view = self.config.get('diff-view', 'side-by-side')
        self.diff_default = self.config.get('diff-default', 'first-commit')

        self.syntax_highlighting = self.config.get('syntax-highlighting', True)
        self.max_highlight_size = self.config.get('max-highlight-size',
                                                   512 * 1024)
        self.tab_marker = self.config.get('tab-marker', '»')

        self.dashboards = collections.OrderedDict()
        for d in self.config.get('dashboards', []):
            self.dashboards[d['key']] = d
            self.dashboards[d['key']]

        self.reviewkeys = collections.OrderedDict()
        for k in self.config.get('reviewkeys', []):
            self.reviewkeys[k['key']] = k

        self.custom_commands = collections.OrderedDict()
        for c in self.config.get('custom-commands', []):
            self.custom_commands[c['key']] = c

        self.hide_comments = []
        for h in self.config.get('hide-comments', []):
            self.hide_comments.append(re.compile(h['author']))

        # self.thread_prs = self.config.get('thread-prs', True)
        self.utc = self.config.get('display-times-in-utc', False)
        self.breadcrumbs = self.config.get('breadcrumbs', True)
        self.close_pr_on_review = self.config.get('close-pr-on-review', False)
        self.handle_mouse = self.config.get('handle-mouse', True)

        pr_list_options = self.config.get('pr-list-options', {})
        self.pr_list_options = {
            'sort-by': pr_list_options.get('sort-by', 'number'),
            'reverse': pr_list_options.get('reverse', False)}

        self.expire_age = self.config.get('expire-age', '2 months')

        self.ignore_pending_checks = self.config.get('ignore-pending-checks', [])

        self.generated_files = self.config.get('generated-files', [])
        self.hide_generated_files = self.config.get('hide-generated-files', True)

        self.size_column = self.config.get('size-column', {})
        self.size_column['type'] = self.size_column.get('type', 'graph')
        if self.size_column['type'] == 'graph':
            self.size_column['thresholds'] = self.size_column.get('thresholds',
                [1, 10, 100, 1000])
        else:
            self.size_column['thresholds'] = self.size_column.get('thresholds',
                [1, 10, 100, 200, 400, 600, 800, 1000])

    def verifyConfigFile(self, path):
        for checkpath in [ path, CONFIG_PATH ]:
            if checkpath is not None:
                expandedpath = os.path.expanduser(checkpath)
                if os.path.exists(expandedpath):
                    return expandedpath
        self.copyDefault()
        return CONFIG_PATH

    def getServer(self, name=None):
        for server in self.config['servers']:
            if name is None or name == server['name']:
                return server
        return None

    def getToken(self, name, url):
        path = SECURE_CONFIG_PATH
        # Ensure the file exists
        open(path, 'a+').close()
        with open(path) as f:
            auth = yaml.safe_load(f) or {}
        conf = auth.get(name, {})
        token = conf.get('token')
        if not token:
            token = hubtty.auth.getToken(url)
            conf['token'] = token
            auth[name] = conf
            with open(path, 'w') as f:
                yaml.dump(auth, f)
        os.chmod(path, 0o600)

        return token


    def copyDefault(self):
        relative_ref_config_path = os.path.join('share', 'hubtty', 'examples', 'reference-hubtty.yaml')

        # Try user installation path first
        ref_config_path = os.path.join(site.USER_BASE, relative_ref_config_path)
        if not os.path.exists(ref_config_path):
            # Fallback to system installation path
            ref_config_path = os.path.join(sys.prefix, relative_ref_config_path)

        if not os.path.exists(ref_config_path):
            sys.exit("Could not find the %s configuration file, check your hubtty installation" % relative_ref_config_path)

        copyfile(ref_config_path, CONFIG_PATH)
        print("Copied a default configuration file to %s" % CONFIG_PATH)
