Contributing
============

See the `contribution guide`_ for Hubtty's design principles. To report a bug
or request a feature, use the `GitHub issue tracker`_.

Run checks locally
------------------

From a Hubtty checkout, install the development dependencies and run the
same lint and test commands as CI:

.. code-block:: sh

   uv sync --dev
   uv run flake8
   uv run pytest

Build the documentation with Sphinx:

.. code-block:: sh

   uv run --with sphinx sphinx-build -W -b html doc/source doc/build/html

Open ``doc/build/html/index.html`` to preview the site.

.. _contribution guide: https://github.com/hubtty/hubtty/blob/main/CONTRIBUTING.rst
.. _GitHub issue tracker: https://github.com/hubtty/hubtty/issues
