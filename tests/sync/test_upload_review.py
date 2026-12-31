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

"""Tests for UploadReviewTask and SendMergeTask."""

import datetime
import json
from unittest.mock import Mock, MagicMock, patch

import pytest
import requests

from hubtty.app import StatusHeader
from hubtty.db import Database
from hubtty.sync.constants import HIGH_PRIORITY
from hubtty.sync.exceptions import GraphQLError
from hubtty.sync.sync import Sync
from hubtty.sync.tasks.pull_request import SyncPullRequestTask
from hubtty.sync.tasks.upload import (
    ENQUEUE_PULL_REQUEST_MUTATION,
    SendMergeTask,
    UploadReviewTask,
    UploadReviewsTask,
    _enqueue_pull_request,
)


PR_ID = 'owner/repo/pulls/1'
SHA = 'a' * 40
ENQUEUE_SUCCESS = {'enqueuePullRequest': {'mergeQueueEntry': {'id': 'ENTRY123'}}}


def _make_env(event, body, draft_comments=None):
    """Build mock app, sync, and DB objects for UploadReviewTask.

    Args:
        event: The approval event string (e.g. 'COMMENT', 'APPROVE').
        body: The review message body text.
        draft_comments: Optional list of (path, line, message, parent) tuples
            representing inline draft comments on the last commit's files.

    Returns:
        (mock_sync, mock_session) tuple.
    """
    # -- Approval --
    approval = Mock()
    approval.state = event

    # -- File(s) with optional draft comments --
    files = []
    if draft_comments:
        for path, line, msg, parent in draft_comments:
            comment = Mock()
            comment.line = line
            comment.message = msg
            comment.parent = parent
            f = Mock()
            f.path = path
            f.draft_comments = [comment]
            files.append(f)
    else:
        f = Mock()
        f.path = 'file.py'
        f.draft_comments = []
        files.append(f)

    # -- Commit (the only / last commit) --
    commit = Mock()
    commit.sha = SHA
    commit.files = files

    # -- Message --
    message = Mock()
    message.message = body
    message.commit = commit

    # -- Pull request --
    pr = Mock()
    pr.pr_id = PR_ID
    pr.held = False
    pr.draft_approvals = [approval]
    pr.commits = [commit]
    pr.author = None

    # Wire commit → PR
    commit.pull_request = pr

    # -- Session --
    session = MagicMock()
    session.getMessage = Mock(return_value=message)
    session.getOwnAccount = Mock(return_value=None)

    # -- App / DB --
    app = Mock()
    app.db.getSession.return_value.__enter__ = Mock(return_value=session)
    app.db.getSession.return_value.__exit__ = Mock(return_value=False)

    # -- Sync --
    sync = Mock()
    sync.app = app
    sync.post = Mock(return_value={})
    sync.submitTask = Mock()

    return sync, session


def _run(sync):
    """Run UploadReviewTask with SyncPullRequestTask patched out."""
    task = UploadReviewTask(message_key=1)
    # Patch SyncPullRequestTask so the held-check sync is a no-op
    with patch('hubtty.sync.tasks.pull_request.SyncPullRequestTask') as mock_cls:
        mock_cls.return_value.run = Mock()
        mock_cls.return_value.results = []
        task.run(sync)
    return task


class TestUploadReviewTaskEmptyBody:
    """Empty COMMENT / REQUEST_CHANGES reviews must not be POSTed."""

    def test_empty_comment_review_is_skipped(self):
        """COMMENT event + empty body + no inline comments → no POST."""
        sync, session = _make_env('COMMENT', '')
        _run(sync)

        sync.post.assert_not_called()
        # Approval and message should still be cleaned up locally
        deleted = [c.args[0] for c in session.delete.call_args_list]
        assert any(getattr(d, 'state', None) == 'COMMENT' for d in deleted)
        assert any(getattr(d, 'message', None) == '' for d in deleted)

    def test_empty_request_changes_review_is_skipped(self):
        """REQUEST_CHANGES event + empty body + no comments → no POST."""
        sync, _ = _make_env('REQUEST_CHANGES', '')
        _run(sync)

        sync.post.assert_not_called()

    def test_whitespace_only_comment_review_is_skipped(self):
        """COMMENT event + whitespace-only body + no comments → no POST."""
        sync, _ = _make_env('COMMENT', '   ')
        _run(sync)

        sync.post.assert_not_called()

    def test_nonempty_comment_review_is_posted(self):
        """COMMENT event + non-empty body → POST happens."""
        sync, _ = _make_env('COMMENT', 'Looks good')
        _run(sync)

        sync.post.assert_called_once()
        data = sync.post.call_args[0][1]
        assert data['body'] == 'Looks good'
        assert data['event'] == 'COMMENT'

    def test_empty_approve_review_is_posted(self):
        """APPROVE event + empty body → POST happens (body not required)."""
        sync, _ = _make_env('APPROVE', '')
        _run(sync)

        sync.post.assert_called_once()
        data = sync.post.call_args[0][1]
        assert data['event'] == 'APPROVE'

    def test_comment_with_inline_comments_is_posted(self):
        """COMMENT event + empty body + inline comments → POST happens."""
        sync, _ = _make_env(
            'COMMENT', '',
            draft_comments=[('file.py', 10, 'nit', False)],
        )
        _run(sync)

        sync.post.assert_called_once()
        data = sync.post.call_args[0][1]
        assert data['event'] == 'COMMENT'
        assert len(data['comments']) == 1
        assert data['comments'][0]['body'] == 'nit'

    def test_comment_with_parent_side_comment(self):
        """Inline comment with parent=True sends side=LEFT."""
        sync, _ = _make_env(
            'APPROVE', 'ok',
            draft_comments=[('old.py', 5, 'fix', True)],
        )
        _run(sync)

        sync.post.assert_called_once()
        data = sync.post.call_args[0][1]
        assert data['comments'][0]['side'] == 'LEFT'


class TestUploadReviewTaskSelfReview:
    """GitHub rejects APPROVE / REQUEST_CHANGES on one's own pull request."""

    def _set_own_author(self, session, body_owner='me'):
        own = Mock()
        own.key = 10
        own.username = 'me'
        author = Mock()
        author.key = 10 if body_owner == 'me' else 99
        author.username = body_owner
        session.getOwnAccount.return_value = own
        return own, author

    @pytest.mark.parametrize('event', ['APPROVE', 'REQUEST_CHANGES'])
    def test_self_approval_with_message_posted_as_comment(self, event):
        sync, session = _make_env(event, 'LGTM anyway')
        _, author = self._set_own_author(session)
        session.getMessage.return_value.commit.pull_request.author = author

        _run(sync)

        sync.post.assert_called_once()
        data = sync.post.call_args[0][1]
        assert data['event'] == 'COMMENT'
        assert data['body'] == 'LGTM anyway'
        sync.app.queueError.assert_called_once()

    def test_self_approval_empty_body_does_not_post_or_fail(self):
        sync, session = _make_env('APPROVE', '')
        _, author = self._set_own_author(session)
        session.getMessage.return_value.commit.pull_request.author = author

        _run(sync)

        # Without a body or inline comments, an empty COMMENT review is a
        # no-op on GitHub and must be skipped rather than triggering a 422.
        sync.post.assert_not_called()
        sync.submitTask.assert_called_once()
        sync.app.queueError.assert_called_once()

    def test_self_review_by_username_case_insensitive(self):
        sync, session = _make_env('APPROVE', 'note')
        _, author = self._set_own_author(session, body_owner='Me')
        author.key = 999
        session.getMessage.return_value.commit.pull_request.author = author

        _run(sync)

        assert sync.post.call_args[0][1]['event'] == 'COMMENT'

    def test_other_authors_approval_untouched(self):
        sync, session = _make_env('APPROVE', 'LGTM')
        _, author = self._set_own_author(session, body_owner='someone-else')
        session.getMessage.return_value.commit.pull_request.author = author

        _run(sync)

        assert sync.post.call_args[0][1]['event'] == 'APPROVE'
        sync.app.queueError.assert_not_called()

    def test_self_comment_not_flagged_as_downgrade(self):
        sync, session = _make_env('COMMENT', 'just a note')
        _, author = self._set_own_author(session)
        session.getMessage.return_value.commit.pull_request.author = author

        _run(sync)

        assert sync.post.call_args[0][1]['event'] == 'COMMENT'
        sync.app.queueError.assert_not_called()


@pytest.fixture
def self_review_database(mock_app, tmp_path):
    database = Database(mock_app, f'sqlite:///{tmp_path / "self-review.db"}', None)
    try:
        with database.getSession() as session:
            own = session.createAccount(1, username='me')
            session.setOwnAccount(own)
            other = session.createAccount(2, username='other')
            repo = session.createRepository('owner/repo')
            now = datetime.datetime.now(datetime.timezone.utc)
            keys = {}
            for name, author in (('own', own), ('other', other)):
                pr = repo.createPullRequest(
                    id=100 if name == 'own' else 200, author=author,
                    number=1 if name == 'own' else 2, branch='main',
                    pr_id=f'owner/repo/pulls/{1 if name == "own" else 2}',
                    title='Test PR', body='', created=now, updated=now,
                    state='open', additions=0, deletions=0,
                    html_url='https://github.com/owner/repo/pull/1',
                    merged=False, mergeable=True)
                commit = pr.createCommit('subject', 'b' * 40 if name == 'own' else SHA, 'a' * 40)
                pr.createApproval(own, 'APPROVE', commit.sha, draft=True)
                msg = pr.createMessage(commit.key, None, own, now, 'Looks good to me', draft=True, pending=True)
                keys[name] = (pr.pr_id, msg.key)
        yield database, keys
    finally:
        database.session.remove()
        database.engine.dispose()


def test_self_review_integration_end_to_end(mock_app, self_review_database, monkeypatch):
    """Self-approve must clear local pending state instead of 422-ing forever."""
    database, keys = self_review_database
    mock_app.db = database

    # SyncPullRequestTask.run so no network calls happen during held check.
    monkeypatch.setattr(SyncPullRequestTask, 'run', lambda self, sync: None)
    monkeypatch.setattr(SyncPullRequestTask, 'results', [], raising=False)

    posts = []

    def fake_post(path, data):
        posts.append((path, data))
        if data.get('event') in ('APPROVE', 'REQUEST_CHANGES') and \
                'owner/repo/pulls/1' in path:
            raise Exception('Received 422 status code: Can not approve your own pull request')
        return {}

    sync = Mock()
    sync.app = mock_app
    sync.post = Mock(side_effect=fake_post)
    sync.submitTask = Mock()

    own_pr_id, own_msg_key = keys['own']
    UploadReviewTask(own_msg_key).run(sync)

    # Posted as COMMENT with the message body preserved
    assert len(posts) == 1
    assert posts[0][1]['event'] == 'COMMENT'
    assert posts[0][1]['body'] == 'Looks good to me'

    # Local draft approvals and pending messages must be gone
    with database.getSession() as session:
        pr = session.getPullRequestByPullRequestID(own_pr_id)
        assert list(pr.draft_approvals) == []
        assert session.getMessage(own_msg_key) is None
        # The other author's PR still has its pending message queued.
        assert len(list(session.getPendingMessages())) == 1


def _make_merge_env(merge_method, commit_title=None, commit_message=None,
                     node_id='NODE123'):
    """Build mock app, sync, session, and PendingMerge for SendMergeTask.

    Returns (mock_sync, mock_session, pending_merge, pull_request).
    """
    pr = Mock()
    pr.pr_id = PR_ID
    pr.node_id = node_id

    pending_merge = Mock()
    pending_merge.merge_method = merge_method
    pending_merge.sha = SHA
    pending_merge.commit_title = commit_title
    pending_merge.commit_message = commit_message
    pending_merge.pull_request = pr

    session = MagicMock()
    session.getPendingMerge = Mock(return_value=pending_merge)
    session.getPullRequestByPullRequestID = Mock(return_value=None)

    app = Mock()
    app.db.getSession.return_value.__enter__ = Mock(return_value=session)
    app.db.getSession.return_value.__exit__ = Mock(return_value=False)

    sync = Mock()
    sync.app = app
    sync.put = Mock()
    sync.graphql = Mock(return_value=ENQUEUE_SUCCESS)
    sync.submitTask = Mock()

    return sync, session, pending_merge, pr


def _run_merge(sync, pending_merge_key=1):
    task = SendMergeTask(pending_merge_key=pending_merge_key)
    task.run(sync)
    return task


class TestSendMergeTaskDirectMerge(object):
    """merge_method of 'merge'/'squash'/'rebase' uses the REST merge endpoint."""

    def test_puts_to_merge_endpoint(self):
        sync, session, pm, pr = _make_merge_env('squash')
        _run_merge(sync)

        sync.put.assert_called_once_with(
            f'repos/{PR_ID}/merge',
            {'sha': SHA, 'merge_method': 'squash'})
        sync.graphql.assert_not_called()
        session.delete.assert_called_once_with(pm)

    def test_includes_optional_commit_title_and_message(self):
        sync, session, pm, pr = _make_merge_env(
            'merge', commit_title='Title', commit_message='Message')
        _run_merge(sync)

        sync.put.assert_called_once_with(
            f'repos/{PR_ID}/merge',
            {'sha': SHA, 'merge_method': 'merge',
             'commit_title': 'Title', 'commit_message': 'Message'})

    def test_omits_blank_commit_title_and_message(self):
        sync, session, pm, pr = _make_merge_env('rebase')
        _run_merge(sync)

        sent_data = sync.put.call_args[0][1]
        assert 'commit_title' not in sent_data
        assert 'commit_message' not in sent_data

    def test_sets_followup_sync_pull_request_task(self):
        sync, session, pm, pr = _make_merge_env('merge')
        task = _run_merge(sync)
        assert task.followup == SyncPullRequestTask(PR_ID, priority=task.priority)
        sync.submitTask.assert_not_called()


class TestSendMergeTaskQueueMerge(object):
    """merge_method 'queue' uses the GraphQL enqueuePullRequest mutation."""

    def test_calls_graphql_enqueue_with_node_id(self):
        sync, session, pm, pr = _make_merge_env('queue', node_id='NODE123')
        _run_merge(sync)

        sync.graphql.assert_called_once_with(
            ENQUEUE_PULL_REQUEST_MUTATION, {'id': 'NODE123'})
        sync.put.assert_not_called()
        session.delete.assert_called_once_with(pm)
        sync.app.queueError.assert_not_called()

    def test_missing_node_id_syncs_then_enqueues(self):
        sync, session, pm, pr = _make_merge_env('queue', node_id=None)
        refreshed_pr = Mock()
        refreshed_pr.node_id = 'REFRESHED'
        session.getPullRequestByPullRequestID = Mock(return_value=refreshed_pr)

        with patch.object(SyncPullRequestTask, 'run', autospec=True) as refresh:
            _run_merge(sync)
        assert refresh.call_args.args[0].pr_id == PR_ID
        sync.graphql.assert_called_once_with(
            ENQUEUE_PULL_REQUEST_MUTATION, {'id': 'REFRESHED'})

    def test_still_missing_node_id_after_sync_raises(self):
        sync, session, pm, pr = _make_merge_env('queue', node_id=None)
        session.getPullRequestByPullRequestID = Mock(return_value=None)

        task = SendMergeTask(pending_merge_key=1)
        with patch('hubtty.sync.tasks.pull_request.SyncPullRequestTask') as mock_cls:
            mock_cls.return_value.run = Mock()
            mock_cls.return_value.results = []
            with pytest.raises(Exception, match='node id'):
                task.run(sync)
        sync.graphql.assert_not_called()


CLOSED_PR_REJECTION = (
    'Pull request is closed and Pull request 21 of 66 required status checks '
    'are expected.'
)
CHECKS_REJECTION = 'Pull request 21 of 66 required status checks are expected.'


def _enqueue_error(message=CLOSED_PR_REJECTION):
    return {'type': 'UNPROCESSABLE', 'path': ['enqueuePullRequest'],
            'locations': [{'line': 3, 'column': 3}], 'message': message}


class TestEnqueuePullRequest:
    def test_returns_none_for_confirmed_enqueue(self, mock_sync):
        mock_sync.graphql.return_value = ENQUEUE_SUCCESS
        assert _enqueue_pull_request(mock_sync, PR_ID, 'NODE123') is None

    @pytest.mark.parametrize('data', [None, {}, {'enqueuePullRequest': None}])
    def test_returns_combined_rejection(self, mock_sync, data):
        mock_sync.graphql.side_effect = GraphQLError(
            'GraphQL error', errors=[_enqueue_error('Pull request is closed'),
                                    _enqueue_error(CHECKS_REJECTION)], data=data)
        assert _enqueue_pull_request(mock_sync, PR_ID, 'NODE123') == (
            f'Pull request is closed; {CHECKS_REJECTION}')

    @pytest.mark.parametrize('errors, data', [
        ([], None),
        ([{'message': 'unknown failure'}], None),
        ([_enqueue_error(), dict(_enqueue_error(), type='INTERNAL')], None),
        ([_enqueue_error(), dict(_enqueue_error(), path=['otherMutation'])], None),
        ([_enqueue_error(), None], None),
        ([dict(_enqueue_error(), path=['enqueuePullRequest', 'mergeQueueEntry'])], None),
        ([dict(_enqueue_error(), path=['enqueuePullRequest', None])], None),
        ([dict(_enqueue_error(), path='enqueuePullRequest')], None),
        ([dict(_enqueue_error(), message=None)], None),
        ([dict(_enqueue_error(), message='   ')], None),
        ([_enqueue_error()], ENQUEUE_SUCCESS),
        ([_enqueue_error()], {'enqueuePullRequest': []}),
    ])
    def test_unrecognized_or_ambiguous_error_propagates(self, mock_sync, errors, data):
        error = GraphQLError('GraphQL error', errors=errors, data=data)
        mock_sync.graphql.side_effect = error

        with pytest.raises(GraphQLError) as exc:
            _enqueue_pull_request(mock_sync, PR_ID, 'NODE123')

        assert exc.value is error

    @pytest.mark.parametrize('data', [{}, {'enqueuePullRequest': None},
                                      {'enqueuePullRequest': {}}])
    def test_missing_queue_entry_raises(self, mock_sync, data):
        mock_sync.graphql.return_value = data
        with pytest.raises(GraphQLError, match='did not confirm'):
            _enqueue_pull_request(mock_sync, PR_ID, 'NODE123')

    @pytest.mark.parametrize('entry', [None, 'ENTRY', {}, {'id': 1}, {'id': '  '}])
    def test_invalid_queue_entry_raises(self, mock_sync, entry):
        mock_sync.graphql.return_value = {'enqueuePullRequest': {'mergeQueueEntry': entry}}
        with pytest.raises(GraphQLError, match='did not confirm'):
            _enqueue_pull_request(mock_sync, PR_ID, 'NODE123')


@pytest.mark.parametrize('lookup', ['initial', 'before-api'])
@pytest.mark.parametrize('method', ['queue', 'squash'])
def test_missing_pending_action_is_noop(lookup, method):
    sync, session, pm, pr = _make_merge_env(method)
    session.getPendingMerge.side_effect = (
        [None] if lookup == 'initial' else [pm, None])
    task = _run_merge(sync)
    session.delete.assert_not_called()
    sync.graphql.assert_not_called()
    sync.put.assert_not_called()
    sync.app.queueError.assert_not_called()
    assert task.followup is None
    sync.submitTask.assert_not_called()


@pytest.fixture
def merge_database(mock_app, tmp_path):
    database = Database(mock_app, f'sqlite:///{tmp_path / "hubtty.db"}', None)
    try:
        with database.getSession() as session:
            repo = session.createRepository('owner/repo')
            author = session.createAccount(1, username='author')
            now = datetime.datetime.now(datetime.timezone.utc)
            pr = repo.createPullRequest(
                id=1, author=author, number=1, branch='main', pr_id=PR_ID,
                title='Test PR', body='', created=now, updated=now,
                state='open', additions=0, deletions=0,
                html_url='https://github.com/owner/repo/pull/1',
                merged=False, mergeable=True, node_id='NODE123')
            pm = pr.createPendingMerge(SHA, 'queue')
            key = pm.key
        yield database, key
    finally:
        database.session.remove()
        database.engine.dispose()


@pytest.fixture
def enqueue_sync(mock_app, merge_database):
    mock_app.db, key = merge_database
    sync = Sync(mock_app, disable_background_sync=True)
    # Remove the startup account task so the runner picks up the merge.
    sync.queue.complete(sync.queue.get())
    mock_app.sync = sync
    mock_app.status = StatusHeader(mock_app)
    mock_app.status.update(title='Test PR')
    return sync, key


def _graphql_response(body):
    return Mock(status_code=200, headers={'X-RateLimit-Remaining': '100'},
                text=json.dumps(body))


class TestSendMergeTaskTransactions:
    def test_ambiguous_response_rolls_back_deletion(self, enqueue_sync):
        sync, key = enqueue_sync
        response = _graphql_response({'data': ENQUEUE_SUCCESS, 'errors': [_enqueue_error()]})
        task = SendMergeTask(key)
        with patch.object(sync.session, 'post', return_value=response):
            with pytest.raises(GraphQLError):
                task.run(sync)

        with sync.app.db.getSession() as session:
            assert session.getPendingMerge(key) is not None
        sync.app.queueError.assert_not_called()
        assert task.followup is None

    def test_deferred_quota_wait_leaves_database_available(self, enqueue_sync):
        sync, key = enqueue_sync
        database = sync.app.db
        lookup = _graphql_response({'data': {'viewer': {'login': 'test'}}})
        lookup.headers.update({'X-RateLimit-Remaining': '0', 'X-RateLimit-Reset': '110'})
        enqueue = _graphql_response({'data': ENQUEUE_SUCCESS})

        def check_database_available(delay):
            assert delay == 6
            post.assert_called_once()
            # Fail without hanging if SendMergeTask already holds the lock.
            assert database.lock.acquire(blocking=False)
            database.lock.release()
            with database.getSession() as session:
                assert session.getPendingMerge(key) is not None

        with patch.object(sync.session, 'post', side_effect=[lookup, enqueue]) as post, \
                patch('hubtty.sync.http.time.sleep', side_effect=check_database_available) as sleep, \
                patch('hubtty.sync.http.time.time', return_value=100), \
                patch('hubtty.sync.http.time.monotonic', return_value=10) as clock:
            sync.graphql('query { viewer { login } }')
            sleep.assert_not_called()
            clock.return_value += 4
            SendMergeTask(key).run(sync)

        sleep.assert_called_once_with(6)
        assert post.call_count == 2
        with database.getSession() as session:
            assert session.getPendingMerge(key) is None

    def test_last_quota_success_commits_without_replay_and_counts_refresh(self, enqueue_sync):
        sync, key = enqueue_sync
        task = SendMergeTask(key, priority=HIGH_PRIORITY)
        sync.submitTask(task)
        response = _graphql_response({'data': ENQUEUE_SUCCESS})
        response.headers['X-RateLimit-Remaining'] = '0'
        with patch.object(sync.session, 'post', return_value=response) as post, \
                patch('hubtty.sync.http.time.sleep') as sleep, \
                patch('hubtty.sync.sync.os.write'):
            assert sync._run(pipe=1) is None

        post.assert_called_once()
        sleep.assert_not_called()
        assert task.succeeded is True
        with sync.app.db.getSession() as session:
            assert session.getPendingMerge(key) is None
        sync.app.queueError.assert_not_called()
        assert sync.queue.find(SyncPullRequestTask, HIGH_PRIORITY) == [
            SyncPullRequestTask(PR_ID, priority=HIGH_PRIORITY)]
        sync.app.status.refresh()
        assert sync.app.status.sync_text.get_text()[0].strip() == 'Sync: 1'

    @pytest.mark.parametrize('retry_cause, delay', [('throttle', 5), ('timeout', 30)])
    def test_rejection_after_retry_commits_before_reporting_and_queues_refresh(
            self, enqueue_sync, retry_cause, delay, caplog):
        sync, key = enqueue_sync
        first = (Mock(status_code=429, headers={'Retry-After': '5'}, url=sync.graphql_url())
                 if retry_cause == 'throttle' else requests.exceptions.ReadTimeout())
        rejection = _graphql_response({'errors': [_enqueue_error()]})
        task = SendMergeTask(key, priority=HIGH_PRIORITY)
        sync.submitTask(task)

        def check_backoff(seconds):
            assert seconds == delay
            post.assert_called_once()
            assert sync.app.db.lock.acquire(blocking=False)
            sync.app.db.lock.release()
            with sync.app.db.getSession() as session:
                assert session.getPendingMerge(key) is not None

        def check_notification(message):
            assert sync.app.db.lock.acquire(blocking=False)
            sync.app.db.lock.release()
            with sync.app.db.getSession() as session:
                assert session.getPendingMerge(key) is None
            assert PR_ID in message
            assert CLOSED_PR_REJECTION in message
            assert 'pending merge request was cleared' in message
            assert 'Submit a new merge request' in message

        sync.app.queueError.side_effect = check_notification
        with patch('hubtty.sync.sync.os.write'), \
                patch('hubtty.sync.sync.time.sleep', side_effect=check_backoff) as sleep, \
                patch.object(sync.session, 'post', side_effect=[first, rejection]) as post:
            retry = sync._run(pipe=1)
            assert retry is task
            assert sync.offline == (retry_cause == 'timeout')
            sleep.assert_called_once_with(delay)
            sync.app.queueError.assert_not_called()
            assert not sync.queue.find(SyncPullRequestTask, HIGH_PRIORITY)

            assert sync._run(pipe=1, task=retry) is None

        assert post.call_count == 2
        assert not sync.offline
        assert task.succeeded is True
        sync.app.queueError.assert_called_once()
        message = sync.app.queueError.call_args.args[0]
        assert any(r.message == message and r.exc_info is None for r in caplog.records)
        UploadReviewsTask(priority=HIGH_PRIORITY).run(sync)
        assert not sync.queue.find(SendMergeTask, HIGH_PRIORITY)
        refreshes = sync.queue.find(SyncPullRequestTask, HIGH_PRIORITY)
        assert refreshes == [SyncPullRequestTask(PR_ID, priority=HIGH_PRIORITY)]
        assert refreshes[0].succeeded is None
        sync.app.status.refresh()
        # Only the connection failure also schedules an UploadReviewsTask.
        expected_tasks = 2 if retry_cause == 'timeout' else 1
        assert sync.app.status.sync_text.get_text()[0].strip() == f'Sync: {expected_tasks}'
