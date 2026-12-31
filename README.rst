Hubtty
======

Hubtty is a terminal client for reviewing GitHub pull requests. Subscribe to
multiple repositories and work through their pull requests from one place.
Hubtty caches pull requests and Git data locally so you can read diffs and
write reviews offline. It sends queued reviews to GitHub when you're back
online.

Hubtty is a fork of `Gertty <https://opendev.org/ttygroup/gertty>`_, a terminal
client for Gerrit code review. Thanks to the Gertty contributors whose work
made Hubtty possible.

Quickstart
----------

1. Install
~~~~~~~~~~

Hubtty requires Python 3.11 or later and Git. Install it from PyPI with
`uv <https://github.com/astral-sh/uv>`_:

.. code-block:: sh

   uv tool install hubtty

2. Configure and sign in
~~~~~~~~~~~~~~~~~~~~~~~~

Create ``~/.config/hubtty/hubtty.yaml`` (or
``$XDG_CONFIG_HOME/hubtty/hubtty.yaml`` if ``XDG_CONFIG_HOME`` is set) with:

.. code-block:: yaml

   servers:
     - name: github.com
       git-root: ~/hubtty/

``git-root`` is where Hubtty finds or clones local Git repositories. You can
use a dedicated directory as shown above or point it at your existing clones.

Run ``hubtty``. If no token is configured, Hubtty prints a one-time code and a
verification URL. Open the URL in your browser, enter the code, and authorize
Hubtty. Hubtty saves the token for future runs. See the
`authentication guide <https://hubtty.readthedocs.io/en/latest/authentication.html>`_
for personal access tokens and organization restrictions on OAuth apps.

3. Review a pull request
~~~~~~~~~~~~~~~~~~~~~~~~

With the default keymap:

1. Press ``L`` to show all repositories. Highlight one and press ``s`` to
   subscribe and start syncing its pull requests. Press ``L`` again to return
   to the subscribed view. The **Sync** indicator shows pending tasks.
2. After the pull requests sync, press ``Enter`` on the repository and then on
   a pull request to open it.
3. Press ``d`` to inspect the first commit's diff, or ``D`` to choose a commit
   range. Press ``Esc`` to return to the pull request.
4. Press ``r`` to open the review form. Choose **Comment**, **Approve**, or
   **Request Changes**, add a message, and select **Save** when you're ready
   to submit. **Save** queues the review for upload to GitHub, even if you're
   offline.

If the subscribed view is empty after syncing, press lowercase ``l`` to show
subscribed repositories even if they have no unreviewed pull requests. If a
repository is missing from the all-repositories view, add its ``OWNER/REPO``
name under ``additional-repositories`` in the server entry, then restart
Hubtty. Press ``F1`` for help on the current screen.

Other installation options
--------------------------

Install with pip in an activated virtual environment:

.. code-block:: sh

   python -m pip install hubtty

Or run Hubtty from a Git checkout:

.. code-block:: sh

   git clone https://github.com/hubtty/hubtty.git
   cd hubtty
   uv sync
   uv run hubtty

To install from a checkout into an activated virtual environment instead,
run ``python -m pip install .`` from the checkout directory.

Documentation and support
-------------------------

* `Configuration guide <https://hubtty.readthedocs.io/en/latest/configuration.html>`_
  and `example configurations <https://github.com/hubtty/hubtty/tree/main/examples>`_
* `Usage guide <https://hubtty.readthedocs.io/en/latest/usage.html>`_ for sync
  status, held reviews, and diff navigation. Run ``hubtty --help`` for command
  line options.
* `Contributing guide <https://github.com/hubtty/hubtty/blob/main/CONTRIBUTING.rst>`_
* `Report a bug <https://github.com/hubtty/hubtty/issues>`_
