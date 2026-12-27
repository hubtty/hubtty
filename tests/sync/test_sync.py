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

"""Tests for Sync class."""

import json
import pytest
import time
from unittest.mock import Mock, call, patch

from hubtty.sync.exceptions import RateLimitError
from hubtty.sync.sync import Sync
from hubtty.sync.task import Task


@pytest.fixture
def mock_app():
    """Create a mock App instance."""
    app = Mock()
    app.config.api_url = "https://api.github.com/"
    app.config.token = "test-token"
    app.config.expire_age = "2 months"
    app.error = Mock()
    app.db.getSession = Mock()
    app.status.update = Mock()
    return app


@pytest.fixture
def sync_instance(mock_app):
    """Create a Sync instance for testing."""
    with patch("hubtty.sync.sync.threading"):
        sync = Sync(mock_app, disable_background_sync=True)
    return sync


class TestRateLimitBackoff:
    """Tests for rate limit backoff calculation."""

    def test_primary_rate_limit_uses_retry_after(self, sync_instance):
        """Primary rate limit uses retry-after from headers."""
        error = RateLimitError("Rate limited", retry_after=45, is_secondary=False)

        backoff = sync_instance._calculate_rate_limit_backoff(error)

        assert backoff == 45
        assert sync_instance.consecutive_rate_limit_errors == 0

    @pytest.mark.parametrize('is_graphql', [False, True])
    def test_primary_rate_limit_uses_reset_time(self, sync_instance, is_graphql):
        """Primary rate limit uses reset time when retry-after absent."""
        reset_time = int(time.time()) + 30
        error = RateLimitError(
            "Rate limited", reset_time=reset_time, remaining=0, is_graphql=is_graphql
        )

        backoff = sync_instance._calculate_rate_limit_backoff(error)

        # Should be at least 1 second (due to max(1, ...))
        assert backoff >= 1
        assert backoff <= 31  # Allow for slight time passage
        assert sync_instance.consecutive_rate_limit_errors == 0

    def test_primary_rate_limit_fallback_60s(self, sync_instance):
        """Primary rate limit falls back to 60s when no headers."""
        error = RateLimitError("Rate limited", is_secondary=False)

        backoff = sync_instance._calculate_rate_limit_backoff(error)

        assert backoff == 60
        assert sync_instance.consecutive_rate_limit_errors == 0

    def test_secondary_rate_limit_first_attempt_with_retry_after(self, sync_instance):
        """Secondary rate limit first attempt uses retry-after."""
        error = RateLimitError("Rate limited", retry_after=45, is_secondary=True)

        backoff = sync_instance._calculate_rate_limit_backoff(error)

        assert backoff == 45
        assert sync_instance.consecutive_rate_limit_errors == 1

    def test_secondary_rate_limit_first_attempt_without_headers(self, sync_instance):
        """Secondary rate limit first attempt waits 60s without headers."""
        error = RateLimitError("Rate limited", is_secondary=True)

        backoff = sync_instance._calculate_rate_limit_backoff(error)

        assert backoff == 60
        assert sync_instance.consecutive_rate_limit_errors == 1

    def test_secondary_rate_limit_exponential_backoff_progression(self, sync_instance):
        """Secondary rate limit uses exponential backoff on repeated failures."""
        error = RateLimitError("Rate limited", is_secondary=True)

        # Attempt 1: 60s
        backoff1 = sync_instance._calculate_rate_limit_backoff(error)
        assert backoff1 == 60
        assert sync_instance.consecutive_rate_limit_errors == 1

        # Attempt 2: 120s (60 * 2^1)
        backoff2 = sync_instance._calculate_rate_limit_backoff(error)
        assert backoff2 == 120
        assert sync_instance.consecutive_rate_limit_errors == 2

        # Attempt 3: 240s (60 * 2^2)
        backoff3 = sync_instance._calculate_rate_limit_backoff(error)
        assert backoff3 == 240
        assert sync_instance.consecutive_rate_limit_errors == 3

        # Attempt 4: 480s (60 * 2^3)
        backoff4 = sync_instance._calculate_rate_limit_backoff(error)
        assert backoff4 == 480
        assert sync_instance.consecutive_rate_limit_errors == 4

    @pytest.mark.parametrize('retry_after, delay', [(None, 600), (900, 900)])
    def test_final_secondary_cooldown(self, sync_instance, retry_after, delay):
        error = RateLimitError('Rate limited', retry_after=retry_after, is_secondary=True)
        sync_instance.consecutive_rate_limit_errors = 4
        assert sync_instance._calculate_rate_limit_backoff(error) == delay
        assert sync_instance.consecutive_rate_limit_errors == 5

    def test_consecutive_errors_reset_on_success(self, sync_instance):
        """Consecutive error counter resets after successful request."""
        error = RateLimitError("Rate limited", is_secondary=True)

        # Simulate some failures
        sync_instance._calculate_rate_limit_backoff(error)
        sync_instance._calculate_rate_limit_backoff(error)
        assert sync_instance.consecutive_rate_limit_errors == 2

        # Simulate a successful task completion (this happens in run() method)
        # The counter gets reset in the success path of run()
        sync_instance.consecutive_rate_limit_errors = 0

        # Next failure should start fresh at attempt 1
        backoff = sync_instance._calculate_rate_limit_backoff(error)
        assert backoff == 60  # Back to first attempt
        assert sync_instance.consecutive_rate_limit_errors == 1


@pytest.mark.parametrize('retry_afters, expected_delays', [
    pytest.param((5, 300, 7, 5, 900), (5, 300, 240, 480, 900), id='retry-after'),
    pytest.param(None, (60, 60, 60, 60, 60), id='headerless'),
])
def test_worker_recovers_after_exhausting_graphql_retries(sync_instance, retry_afters,
                                                         expected_delays):
    sync = sync_instance
    next_task = sync.queue.get()  # Submit the startup account task again during backoff.
    sync.queue.complete(next_task)
    limited_task = Task()
    limited_query = 'query { viewer { login } }'
    next_query = 'query { viewer { id } }'
    limited_task.run = Mock(side_effect=lambda sync: sync.graphql(limited_query))
    next_task.run = Mock(side_effect=lambda sync: sync.graphql(next_query))
    sync.submitTask(limited_task)

    success = Mock(status_code=200, headers={}, text='{"data": {"viewer": {"id": "1"}}}')
    headerless = Mock(status_code=200, headers={}, url=sync.graphql_url(),
                      text='{"errors": [{"type": "RATE_LIMITED"}]}')
    delays = iter(retry_afters or ())
    get = sync.queue.get

    def respond(url, *, data, **kwargs):
        query = json.loads(data)['query']
        if query == next_query:
            return success
        assert query == limited_query
        if retry_afters is None:
            return headerless
        return Mock(status_code=429, headers={'Retry-After': str(next(delays))}, url=url)

    def get_or_stop():
        if not sync.queue.qsize():
            raise StopIteration
        return get()

    def check_backoff(seconds):
        assert not sync.offline
        assert pipe_write.call_count == post.call_count
        if post.call_count == 1:
            sync.submitTask(next_task)
            assert next_task.succeeded is None
            assert sync.queue.qsize() == 2
        elif post.call_count == 5:
            assert limited_task.wait(timeout=0) is False
            assert sync.queue.qsize() == 1
            sync.app.status.update.assert_any_call(error=True, refresh=False)
            next_task.run.assert_not_called()

    with patch.object(sync.session, 'post', side_effect=respond) as post, \
            patch.object(sync.queue, 'get', side_effect=get_or_stop), \
            patch('hubtty.sync.sync.os.write') as pipe_write, \
            patch('hubtty.sync.sync.time.sleep', side_effect=check_backoff) as sleep:
        with pytest.raises(StopIteration):
            sync.run(pipe=1)

    assert sleep.call_args_list == [call(delay) for delay in expected_delays]
    assert limited_task.run.call_count == 5
    next_task.run.assert_called_once_with(sync)
    assert next_task.succeeded is True
    assert post.call_count == 6
    assert sync.queue.qsize() == 0
    assert sync.consecutive_rate_limit_errors == 0

