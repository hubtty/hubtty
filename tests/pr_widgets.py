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

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock

from hubtty.markdown import Renderer
from hubtty.view.pull_request import PullRequestMessageBox


def mock_app(syntax_highlighting=True):
    app = Mock()
    app.config.search_case = 'sensitive'
    app.config.syntax_highlighting = syntax_highlighting
    app.config.max_highlight_size = 512 * 1024
    app.config.commentlinks = []
    return app


def pr_message(app, body, *, draft=True, comments=()):
    app.time.return_value = datetime(2025, 1, 1)
    app.isOwnAccount.return_value = False
    pr_view = SimpleNamespace(app=app, md=Renderer(app), last_commit_key=1,
                              repository_name='owner/repo')
    message = SimpleNamespace(message=body, author_name='Reviewer',
                              created=app.time.return_value,
                              author=SimpleNamespace(email=None),
                              draft=draft, pending=False, comments=comments)
    return PullRequestMessageBox(pr_view, None, message)
