# Copyright The Hubtty Authors.

from types import SimpleNamespace

import pytest
from urwid.str_util import calc_width
from urwid.testing import render_runs

from hubtty.view.pull_request import _build_approval_grid
from tests.pr_widgets import mock_app


def approval(account_id, name, state, *, sha='current'):
    return SimpleNamespace(reviewer=SimpleNamespace(id=account_id), reviewer_name=name,
                           state=state, sha=sha)


@pytest.mark.parametrize('pending_message, approval_mark, comment_mark, request_mark', [
    pytest.param(False, '(✓)', '(•)', '(✗)', id='draft'),
    pytest.param(True, '✓', '•', '✗', id='pending'),
])
def test_approval_grid_keeps_review_states_and_marks_at_narrow_widths(
        pending_message, approval_mark, comment_mark, request_mark):
    app = mock_app()
    app.isOwnAccount.side_effect = lambda reviewer: reviewer.id == 1
    long_name = '長いレビュアーの名前' * 4
    pr = SimpleNamespace(
        commits=[SimpleNamespace(sha='current')],
        hasPendingMessage=lambda: pending_message,
        approvals=[
            approval(1, 'Own', 'APPROVE'),
            approval(2, long_name, 'CHANGES_REQUESTED'),
            approval(1, 'Own', 'COMMENT'),
            approval(2, long_name, 'APPROVED', sha='older'),
            approval(3, 'Bob', 'REQUEST_CHANGES'),
            approval(4, 'Cal', 'APPROVED'),
            approval(5, 'Dee', 'COMMENTED', sha='older'),
        ],
    )
    grid = _build_approval_grid(app, pr)
    assert not grid.selectable()
    for width in (80, 26, 80):
        header, own, requested, draft_request, approved, stale = grid.render((width,)).decoded_text
        for line in (header, own, requested, draft_request, approved, stale):
            assert calc_width(line, 0, len(line)) == width
        assert header.startswith('Name')
        assert ('Changes Requested' if width == 80 else '…') in header
        assert approval_mark in own.split()
        assert comment_mark in own.split()
        assert '✗' in requested and '✓' not in requested
        assert request_mark in draft_request.split()
        assert '✓' in approved and '(' not in approved
        assert stale.strip() == 'Dee'
        assert calc_width(own, 0, own.index('✓')) == calc_width(approved, 0, approved.index('✓'))
        assert calc_width(requested, 0, requested.index('✗')) == calc_width(draft_request, 0, draft_request.index('✗'))
        runs = [span for row in render_runs(grid, (width,)) for span in row]
        assert ('reviewer-own-name', 'Own') in runs
        assert any(attr == 'positive-label' and '✓' in text for attr, text in runs)
        assert any(attr == 'negative-label' and '✗' in text for attr, text in runs)


def test_approval_grid_has_headers_without_reviews():
    pr = SimpleNamespace(approvals=[], hasPendingMessage=lambda: False)
    lines = _build_approval_grid(mock_app(), pr).render((80,)).decoded_text
    assert len(lines) == 1
    assert lines[0].split() == ['Name', 'Changes', 'Requested', 'Comment', 'Approved']
