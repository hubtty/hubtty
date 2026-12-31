Usage
=====

The shortcuts below use the default keymap. Press ``F1`` for help on the
current screen, or ``Esc`` to go back. See :doc:`installation` if you haven't
set up Hubtty yet.

Subscribe to repositories
-------------------------

1. Press ``L`` on the repository list to show all discovered repositories.
2. Highlight a repository and press ``s`` to subscribe. Hubtty queues a sync
   for its pull requests. Press ``L`` again to return to the subscribed view.
3. When the pull requests are available, press ``Enter`` on the repository,
   then ``Enter`` on a pull request to open it.

The subscribed view initially shows only repositories with unreviewed pull
requests. Press lowercase ``l`` to include subscriptions with nothing new.
If the repository doesn't appear in the all-repositories view after the
initial sync, add its ``OWNER/REPO`` name under ``additional-repositories``
in your :ref:`server-settings` and restart Hubtty.

Review changes
--------------

* Press ``d`` from the pull request to open the first commit's diff, or ``D``
  to choose a commit range. See :ref:`diff-settings` to change the default
  for ``d``.
* To add an inline comment, focus a diff line and press ``Enter``. Inline
  comments are saved as local drafts until you submit a review.
* Return to the pull request and press ``r``. Choose **Comment**, **Approve**,
  or **Request Changes**, add a message, and select **Save** to queue the
  review and its inline comments for upload. **Save and Merge**, when
  available, also starts the merge workflow. Use **Save** to review without
  merging.

Find pull requests
------------------

Press ``Ctrl+O`` to search the local pull request cache. For example, use
``author:self state:open`` for your open pull requests or
``is:open is:reviewer`` for open pull requests you've already reviewed. Use :ref:`dashboards` to bind queries you run often to a key.

Search within a screen
----------------------

Press ``Ctrl+S`` (``/`` in the vi keymap) to highlight text in the repository
list, pull request list, pull request details, or either diff view. Type a
substring and press ``Enter`` to keep the search. Press ``Esc`` to clear the
search and its highlights without leaving the screen. Search is case-sensitive
by default; use :ref:`search-case` to change it.

Press ``F3`` (``n`` in the vi keymap) for the next match or ``Shift+F3`` (``N``
in the vi keymap) for the previous match. The header shows the match count as
you type and your position after each jump. Lists and diffs count matching
rows, even if a row contains the term more than once. Pull request details
count individual occurrences; hidden comments and collapsed sections aren't
searched until you reveal them. The first jump starts from the current view
rather than the beginning or end of the screen. Jumps wrap in both directions,
and the current match is highlighted separately from the other matches.

In pull request details, ``n`` and ``p`` still go to the next and previous pull
request in the default keymap. In the vi keymap, use ``]p`` and ``[p`` instead.
In-screen search does not change the pull request query from ``Ctrl+O``.

Track sync and work offline
---------------------------

The **Sync** counter reports outstanding tasks, and the status bar shows
**Offline** when Hubtty loses its connection. You can browse cached pull
requests and diffs, write comments, and queue reviews while offline. Hubtty
processes pending changes when it can connect again.

Press ``Ctrl+T`` or click **Sync** to inspect the running task and the queues
by priority. If the status bar shows an error, check
``$XDG_DATA_HOME/hubtty/hubtty.log`` (normally
``~/.local/share/hubtty/hubtty.log``). The log is overwritten when Hubtty
starts, so inspect or copy it before restarting.

Held reviews
~~~~~~~~~~~~

Hubtty can hold a pending review if another reviewer requests changes on the
same commit before your review is uploaded. Press ``F12`` to list held pull
requests. After inspecting the new feedback, press ``!`` in the pull request
view to release the hold and let Hubtty upload the pending review. The same
key can hold a pull request manually.

Read diffs
----------

Press ``F2`` in a diff to switch between side-by-side and unified layouts
(``t`` then ``d`` in the vi keymap). Set ``diff-view`` in :ref:`diff-settings`
to choose the layout used when a diff first opens.

Commit ranges
~~~~~~~~~~~~~

Press ``D`` from a pull request or an open diff to choose starting (**From**)
and ending (**To**) commits, then select **Diff**. Select **Base** as the
starting point to diff from the pull request base to the chosen commit.

You can also click the **Commit (1/N)** label in the diff to open the range
dialog. Click an individual commit entry, or focus it and press ``Enter``, to
expand its message. Single-commit diffs show the commit message by default.

Generated files
~~~~~~~~~~~~~~~

Hubtty collapses generated diffs by default and marks the filenames with
``[generated]``. The pull request view groups these files in a summary row.
Press ``G`` in a diff (``t`` then ``g`` in the vi keymap) to show or hide the
collapsed content. See :ref:`diff-settings` for how generated files are
identified and how to change the default.

Editing and selecting text
--------------------------

Hold ``Shift`` while dragging to select text for copying with the terminal.
Dragging without ``Shift`` in a text field selects text inside the editor.
Use ``Ctrl+Z`` to undo and ``Ctrl+R`` to redo in a focused editor. Outside a
text field, ``Ctrl+R`` refreshes on screens that support it.
