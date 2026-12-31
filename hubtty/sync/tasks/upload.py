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

"""Tasks for uploading local changes to GitHub."""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from ..task import Task
from ..exceptions import GraphQLError, OfflineError

if TYPE_CHECKING:
    from ..sync import Sync


@dataclass
class UploadReviewsTask(Task):
    """Check for pending local changes and submit upload tasks."""

    def run(self, sync: 'Sync') -> None:
        """Find and submit tasks for all pending uploads.

        Args:
            sync: The Sync instance to use for API calls.
        """
        app = sync.app
        with app.db.getSession() as session:
            for c in session.getPendingLabels():
                sync.submitTask(SetLabelsTask(c.key, priority=self.priority))
            for c in session.getPendingRebases():
                sync.submitTask(RebasePullRequestTask(c.key, priority=self.priority))
            for c in session.getPendingPullRequestEdits():
                sync.submitTask(EditPullRequestTask(c.key, priority=self.priority))
            for c in session.getPendingMerges():
                sync.submitTask(SendMergeTask(c.key, priority=self.priority))
            for m in session.getPendingMessages():
                sync.submitTask(UploadReviewTask(m.key, priority=self.priority))


@dataclass
class SetLabelsTask(Task):
    """Set labels on a pull request."""

    pr_key: int

    def run(self, sync: 'Sync') -> None:
        """Upload local labels to GitHub.

        Args:
            sync: The Sync instance to use for API calls.
        """
        # Import here to avoid circular imports
        from .pull_request import SyncPullRequestTask

        app = sync.app

        # Set labels using local ones as source of truth
        with app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            local_labels = [label.name for label in pr.labels]

            data = dict(labels=local_labels)
            pr.pending_labels = False
            # Inside db session for rollback
            sync.put(
                f'repos/{pr.pr_id}/labels'.replace('/pulls/', '/issues/'),
                data
            )
            sync.submitTask(SyncPullRequestTask(pr.pr_id, priority=self.priority))


@dataclass
class RebasePullRequestTask(Task):
    """Rebase a pull request."""

    pr_key: int

    def run(self, sync: 'Sync') -> None:
        """Request GitHub to rebase the PR branch.

        Args:
            sync: The Sync instance to use for API calls.
        """
        # Import here to avoid circular imports
        from .pull_request import SyncPullRequestTask

        app = sync.app

        def checkResponse(response):
            self.log.debug('HTTP status code: %d', response.status_code)
            if response.status_code == 503:
                raise OfflineError("Received 503 status code")
            elif response.status_code == 422:
                error_msg = (
                    f'Failed to rebase pull request {pr.pr_id}: '
                    f'{response.json()["message"]}'
                )
                app.error(error_msg)
                self.log.error(error_msg)
            elif response.status_code >= 400:
                raise Exception(
                    f"Received {response.status_code} status code: {response.text}"
                )

        with app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            pr.pending_rebase = False
            latest_commit = pr.commits[-1]
            if latest_commit:
                headers = {'Accept': 'application/vnd.github.lydian-preview+json'}
                # Inside db session for rollback
                sync.put(
                    f'repos/{pr.pr_id}/update-branch',
                    {'expected_head_sha': latest_commit.sha},
                    headers=headers,
                    response_callback=checkResponse
                )
                sync.submitTask(SyncPullRequestTask(pr.pr_id, priority=self.priority))


@dataclass
class EditPullRequestTask(Task):
    """Edit a pull request's title, body, or state."""

    pr_key: int

    def run(self, sync: 'Sync') -> None:
        """Upload PR edits to GitHub.

        Args:
            sync: The Sync instance to use for API calls.
        """
        # Import here to avoid circular imports
        from .pull_request import SyncPullRequestTask

        app = sync.app
        with app.db.getSession() as session:
            pr = session.getPullRequest(self.pr_key)
            if pr.pending_edit_message:
                sync.post(
                    f'repos/{pr.pr_id}/comments'.replace('/pulls/', '/issues/'),
                    {'body': pr.pending_edit_message}
                )

            pr.pending_edit = False
            pr.pending_edit_message = None
            edit_params = {
                'title': pr.title,
                'body': pr.body
            }
            if pr.state == 'closed':
                edit_params['state'] = 'close'
            elif pr.state == 'open':
                edit_params['state'] = 'open'
            # Inside db session for rollback
            sync.patch(f'repos/{pr.pr_id}', edit_params)
            sync.submitTask(SyncPullRequestTask(pr.pr_id, priority=self.priority))


@dataclass
class UploadReviewTask(Task):
    """Upload a review with comments and approval status."""

    message_key: int

    def run(self, sync: 'Sync') -> None:
        """Upload a review to GitHub.

        Args:
            sync: The Sync instance to use for API calls.
        """
        # Import here to avoid circular imports
        from .pull_request import SyncPullRequestTask

        app = sync.app

        with app.db.getSession() as session:
            message = session.getMessage(self.message_key)
            if message is None:
                self.log.debug(
                    "Message %s has already been uploaded",
                    self.message_key
                )
                return
            pr = message.commit.pull_request

        if not pr.held:
            self.log.debug("Syncing %s to find out if it should be held", pr.pr_id)
            t = SyncPullRequestTask(pr.pr_id)
            t.run(sync)
            self.results += t.results

        pr_id = None
        with app.db.getSession() as session:
            message = session.getMessage(self.message_key)
            pr = message.commit.pull_request
            if pr.held:
                self.log.debug(
                    "Not uploading review to %s because it is held",
                    pr.pr_id
                )
                return
            pr_id = pr.pr_id
            own_account = session.getOwnAccount()
            own_login = (
                own_account.username
                if own_account is not None
                else None
            )
            author_login = pr.author.username if pr.author else None
            is_own_pr = (
                (pr.author is not None and own_account is not None
                 and pr.author.key == own_account.key)
                or (author_login and own_login
                    and author_login.lower() == own_login.lower())
            )

            # Create one review per commit that has comments. Not ideal but
            # better than nothing. I wished it was possible to post only one
            # review.
            # However, github UI allows to post comments to different commits
            # in the same review so it might be possible somehow.
            last_commit = message.commit
            event = "COMMENT"
            for approval in pr.draft_approvals:
                event = approval.state
                session.delete(approval)

            # GitHub rejects APPROVE and REQUEST_CHANGES reviews on one's
            # own pull request with 422. Post the review body and inline
            # comments as a plain COMMENT instead so they aren't lost.
            self_review_downgraded = False
            if (is_own_pr and event in ('APPROVE', 'APPROVED',
                                        'REQUEST_CHANGES', 'CHANGES_REQUESTED')):
                event = 'COMMENT'
                self_review_downgraded = True

            for commit in pr.commits:
                data = dict(commit_id=commit.sha, body='', event=event)
                if commit == last_commit:
                    data['body'] = message.message
                comments = []
                for file in commit.files:
                    if file.draft_comments:
                        for comment in file.draft_comments:
                            # TODO(mandre) add ability to reply to a comment
                            d = dict(
                                path=file.path,
                                line=comment.line,
                                body=comment.message
                            )
                            if comment.parent:
                                d['side'] = 'LEFT'
                            comments.append(d)
                            session.delete(comment)
                if comments:
                    data['comments'] = comments
                if comments or commit == last_commit:
                    # GitHub requires a non-empty body for COMMENT and
                    # REQUEST_CHANGES events.  Skip posting when the
                    # review carries no body text and no inline
                    # comments -- it would be a no-op that the API
                    # rejects with 422.
                    if (not (data.get('body') or '').strip()
                            and not comments
                            and event in ('COMMENT', 'REQUEST_CHANGES')):
                        self.log.debug(
                            "Skipping empty %s review for %s",
                            event, pr_id)
                        if commit == last_commit:
                            break
                        continue
                    # Inside db session for rollback
                    sync.post(f'repos/{pr_id}/reviews', data)
                if commit == last_commit:
                    break

            session.delete(message)
        if self_review_downgraded:
            self.log.warning(
                'Downgraded self-review on %s to a comment: '
                'GitHub does not allow approving or requesting changes '
                'on your own pull request',
                pr_id,
            )
            app.queueError(
                f'GitHub does not allow approving or requesting changes '
                f'on your own pull request ({pr_id}). Your review body '
                f'and comments were submitted as a comment instead.',
                title='Self-review not allowed',
            )
        sync.submitTask(SyncPullRequestTask(pr_id, priority=self.priority))


ENQUEUE_PULL_REQUEST_MUTATION = """
mutation($id: ID!) {
  enqueuePullRequest(input: {pullRequestId: $id}) {
    mergeQueueEntry { id }
  }
}
"""


def _enqueue_pull_request(sync: 'Sync', pr_id: str, node_id: str) -> str | None:
    """Return the rejection reason or None for a confirmed enqueue."""
    try:
        data = sync.graphql(ENQUEUE_PULL_REQUEST_MUTATION, {'id': node_id})
    except GraphQLError as e:
        # A rejection with a non-null payload does not establish what happened.
        if e.data is not None and e.data.get('enqueuePullRequest') is not None:
            raise
        if not (isinstance(e.errors, list) and e.errors and all(
                isinstance(error, dict)
                and error.get('type') == 'UNPROCESSABLE'
                and error.get('path') == ['enqueuePullRequest']
                and isinstance(error.get('message'), str)
                and error['message'].strip()
                for error in e.errors)):
            raise
        return '; '.join(error['message'] for error in e.errors)

    payload = data.get('enqueuePullRequest') if isinstance(data, dict) else None
    entry = payload.get('mergeQueueEntry') if isinstance(payload, dict) else None
    entry_id = entry.get('id') if isinstance(entry, dict) else None
    if not isinstance(entry_id, str) or not entry_id.strip():
        raise GraphQLError(f'GitHub did not confirm enqueueing pull request {pr_id}')
    return None


@dataclass
class SendMergeTask(Task):
    """Merge a pull request, either directly or via the merge queue."""

    pending_merge_key: int

    def run(self, sync: 'Sync') -> None:
        """Request GitHub to merge (or enqueue) the PR.

        A *merge_method* of ``'queue'`` means the PR's base branch
        requires a merge queue; GitHub only exposes adding a PR to the
        queue via GraphQL (``enqueuePullRequest``), there is no REST
        equivalent. Any other *merge_method* (``merge``/``squash``/
        ``rebase``) uses the normal REST merge endpoint.

        Args:
            sync: The Sync instance to use for API calls.
        """
        # Import here to avoid circular imports
        from .pull_request import SyncPullRequestTask

        app = sync.app

        with app.db.getSession() as session:
            pm = session.getPendingMerge(self.pending_merge_key)
            if pm is None:
                return
            pr = pm.pull_request
            pr_id = pr.pr_id
            merge_method = pm.merge_method
            node_id = sha = commit_title = commit_message = None
            if merge_method == 'queue':
                node_id = pr.node_id
            else:
                sha = pm.sha
                commit_title = pm.commit_title
                commit_message = pm.commit_message

        # Sync node_id if needed (outside the session to avoid
        # deadlocking on the non-reentrant db lock).
        if merge_method == 'queue' and not node_id:
            self.log.warning(
                "Pull request %s has no node_id yet, syncing "
                "before enqueueing", pr_id
            )
            t = SyncPullRequestTask(pr_id)
            t.run(sync)
            self.results += t.results
            with app.db.getSession() as session:
                pr = session.getPullRequestByPullRequestID(pr_id)
                node_id = pr.node_id if pr else None

        if merge_method == 'queue' and not node_id:
            raise Exception(
                f"Unable to determine GraphQL node id for {pr_id}, "
                "cannot add it to the merge queue"
            )

        if merge_method == 'queue':
            # Do not hold the database lock while waiting for quota.
            sync.wait_for_graphql_quota()

        # Delete pending merge and call API (inside session for
        # rollback on transient or unrecognized failures).
        rejection = None
        with app.db.getSession() as session:
            pm = session.getPendingMerge(self.pending_merge_key)
            if pm is None:
                return
            session.delete(pm)
            if merge_method == 'queue':
                rejection = _enqueue_pull_request(sync, pr_id, node_id)
            else:
                data = dict(sha=sha, merge_method=merge_method)
                if commit_title:
                    data['commit_title'] = commit_title
                if commit_message:
                    data['commit_message'] = commit_message
                # Inside db session for rollback
                sync.put(f'repos/{pr_id}/merge', data)

        self.followup = SyncPullRequestTask(pr_id, priority=self.priority)
        if rejection:
            error_msg = (
                f'Unable to add pull request {pr_id} to the merge queue: '
                f'{rejection} The pending merge request was cleared. '
                'Submit a new merge request after resolving the issue.'
            )
            self.log.warning(error_msg)
            app.queueError(error_msg)
