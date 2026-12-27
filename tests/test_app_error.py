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

import os
import queue
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock, patch

import pytest
import urwid

from hubtty.app import App


@pytest.fixture
def error_app():
    app = App.__new__(App)
    app.log = Mock()
    app.status = Mock()
    app.sync = Mock(result_queue=queue.Queue())
    app.loop = Mock()
    app.loop.screen.get_cols_rows.return_value = (80, 24)
    app.input_buffer = []
    app.screens = []
    app.error_queue = queue.Queue()
    app._queued_error_overlay = None
    app.custom_cmd_queue = queue.Queue()
    app._fg_cmd = None
    screen = urwid.SolidFill()
    screen.refresh = Mock()
    app.frame = urwid.Frame(screen)
    read_fd, app.error_pipe = os.pipe()
    os.set_blocking(read_fd, False)
    try:
        yield app, read_fd, screen
    finally:
        os.close(read_fd)
        os.close(app.error_pipe)


def test_error_pipe_shows_worker_notifications_in_order(error_app):
    app, read_fd, screen = error_app

    def notify():
        app.queueError('Merge rejected')
        app.queueError('Sync warning', title='Warning')

    with ThreadPoolExecutor(max_workers=1) as worker:
        worker.submit(notify).result()
        assert app.frame.body is screen

        # A single main-loop callback receives both writes.
        data = os.read(read_fd, 4096)
        assert data == b'error\nerror\n'
        app._errorPipeInput(data)
        first = app.frame.body
        assert isinstance(first, urwid.Overlay)
        assert first.title == 'Error'
        assert any(b'Merge rejected' in row for row in first.render((80, 24)).text)
        assert app.screens == [screen]

        worker.submit(app.queueError, 'Later warning', title='Later').result()
        app._errorPipeInput(os.read(read_fd, 4096))
        assert app.frame.body is first
        assert app.screens == [screen]

    first.keypress((80, 24), 'enter')
    assert app.frame.body.title == 'Warning'
    assert app.screens == [screen]

    app.backScreen()
    assert app.frame.body.title == 'Later'
    assert app.screens == [screen]

    app.backScreen()
    assert app.frame.body is screen
    assert app.screens == []


def test_queued_error_waits_while_direct_error_is_on_top(error_app):
    app, read_fd, screen = error_app
    app.queueError('First rejection', title='First')
    app.queueError('Second rejection', title='Second')
    app._errorPipeInput(os.read(read_fd, 4096))
    first = app.frame.body

    app.error('Immediate error', title='Immediate')
    assert app.frame.body.title == 'Immediate'
    app.backScreen()
    assert app.frame.body is first

    app.clearHistory()
    assert app.frame.body.title == 'Second'
    assert app.screens == [screen]


@pytest.mark.parametrize('extra_popup', [False, True])
def test_command_completion_removes_running_popup_under_rejection(error_app, extra_popup):
    app, read_fd, screen = error_app
    with patch('hubtty.app.threading.Thread'):
        app._runCustomCommandForeground('true', 'Custom command')
    running = app.frame.body
    assert running.title == 'Running'

    app.queueError('Merge rejected', title='Rejection')
    app.queueError('Sync warning', title='Warning')
    app._errorPipeInput(os.read(read_fd, 4096))
    rejection = app.frame.body
    assert rejection.bottom_w is running
    if extra_popup:
        app.error('Another dialog', title='Immediate')

    app.custom_cmd_queue.put(('Custom command', 'Done'))
    app._customCmdPipeInput()
    assert app.frame.body.title == 'Custom command'
    assert running not in app.screens
    assert rejection.bottom_w is screen

    app.backScreen()
    if extra_popup:
        assert app.frame.body.title == 'Immediate'
        app.backScreen()
    assert app.frame.body is rejection
    app.backScreen()
    assert app.frame.body.title == 'Warning'
    app.backScreen()
    assert app.frame.body is screen
    assert not app.screens
