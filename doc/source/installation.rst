Installation
============

Hubtty requires Python 3.11 or later and Git.

Install from PyPI
-----------------

Install Hubtty as an isolated command with `uv <https://docs.astral.sh/uv/>`_:

.. code-block:: sh

   uv tool install hubtty

If you prefer pip, run the following in an activated virtual environment:

.. code-block:: sh

   python -m pip install hubtty

Configure and launch
--------------------

Create ``~/.config/hubtty/hubtty.yaml`` (or
``$XDG_CONFIG_HOME/hubtty/hubtty.yaml`` if ``XDG_CONFIG_HOME`` is set):

.. code-block:: yaml

   servers:
     - name: github.com
       git-root: ~/hubtty/

``git-root`` is the directory where Hubtty looks for or clones repositories.
Hubtty uses paths such as ``~/hubtty/OWNER/REPO`` for this example.

Run ``hubtty``. If no token is configured, follow the device-code prompt in
your terminal. See :doc:`authentication` for details and :doc:`usage` for
how to subscribe to a repository and submit a review. Run ``hubtty --help``
for command-line options.

Run from a Git checkout
-----------------------

.. code-block:: sh

   git clone https://github.com/hubtty/hubtty.git
   cd hubtty
   uv sync
   uv run hubtty

To install the checkout with pip instead, run ``python -m pip install .``
from the checkout in an activated virtual environment.
