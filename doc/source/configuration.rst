Configuration
-------------

Hubtty reads ``~/.config/hubtty/hubtty.yaml`` by default, or
``$XDG_CONFIG_HOME/hubtty/hubtty.yaml`` if ``XDG_CONFIG_HOME`` is set.
Use ``hubtty -c PATH`` to try another file before the default location.
Tokens are configured separately; see :doc:`authentication`.

The `example configurations
<https://github.com/hubtty/hubtty/tree/main/examples>`_ are also installed
under ``share/hubtty/examples`` in the installation prefix:

* ``minimal-hubtty.yaml`` contains only the required settings.
* ``reference-hubtty.yaml`` illustrates options and includes sample
  dashboards and commentlinks. Hubtty copies this file to the default
  configuration location if it can't find a config file.
* ``openshift-hubtty.yaml`` is an example for OpenShift reviews.

Configuration Reference
~~~~~~~~~~~~~~~~~~~~~~~

.. _server-settings:

Servers
+++++++

Hubtty uses the first ``servers`` entry by default. To select a different
entry, run ``hubtty NAME``, where ``NAME`` is the entry's ``name``.

**servers**
  A list of server definitions.  The format of each entry is described
  below.

  **name (required)**
    A name that describes the server, to reference on the command
    line.

  **url**
    The web URL used for links and OAuth sign-in. Defaults to
    ``https://github.com/``.

  **api-url**
    The base URL for GitHub API requests. Defaults to
    ``https://api.github.com/`` independently of ``url``. For example, a
    GitHub Enterprise Server REST endpoint uses
    ``https://github.example.com/api/v3/``. Hubtty sends the server's API
    token to this endpoint, so use a trusted HTTPS URL.

  **git-url**
    The base URL for cloning and fetching repositories. It defaults to
    ``https://github.com/`` independently of ``url``. Use
    ``ssh://git@github.com`` to fetch over SSH if your GitHub SSH credentials
    are configured. Git credentials are separate from Hubtty's API token.

  **git-root (required)**
    The directory where Hubtty looks for or clones repositories at
    ``<git-root>/<OWNER>/<REPO>``. You can use existing clones at those paths.
    Hubtty fetches into local ``pull/N/head`` refs and may detach ``HEAD``
    if the checked-out branch conflicts with a fetch. Use a dedicated
    directory to keep review refs separate from your development clones.

  **dburi**
    The database URL. By default, Hubtty uses a SQLite database at
    ``$XDG_DATA_HOME/hubtty/hubtty.db`` (usually
    ``~/.local/share/hubtty/hubtty.db``). Give each additional server a
    separate database URL, such as ``sqlite:////home/user/work.db``.

  **log-file**
    By default Hubtty logs errors to a file and truncates that file
    each time it starts (so that it does not grow without bound).  If
    you would like to log to a different location, you may specify it
    with this option. Defaults to ``$XDG_DATA_HOME/hubtty/hubtty.log``.

  **socket**
    The Unix domain socket for remote commands. Defaults to
    ``$XDG_RUNTIME_DIR/hubtty.sock`` when that environment variable is set.
    Set distinct socket paths if you run multiple server entries at once.

  **lock-file**
    Hubtty uses a lock file per server to prevent multiple processes
    from running at the same time. The default is
    ``$XDG_RUNTIME_DIR/hubtty.servername.lock``.

  **additional-repositories**
    A list of ``OWNER/REPO`` names to discover in addition to those returned
    by GitHub's authenticated repository listing. This does not grant access
    to a private repository or subscribe you to a repository automatically.

Example:

.. code-block:: yaml

   servers:
     - name: github.com
       git-root: ~/hubtty/
       additional-repositories:
         - hubtty/hubtty

Palettes
++++++++

Hubtty comes with two palettes defined internally.  The default
palette is suitable for use on a terminal with a dark background.  The
`light` palette is for a terminal with a white or light background.
You may customize the colors in either of those palettes, or define
your own palette.

If any color is not defined in a palette, the value from the default
palette is used.  The values are a list of at least two elements
describing the colors to be used for the foreground and background.
Additional elements may specify (in order) the color to use for
monochrome terminals, the foreground, and background colors to use in
high-color terminals.

For a reference of possible color names, see the `Urwid Manual
<https://urwid.org/manual/displayattributes.html#foreground-and-background-settings>`_.

To list the default palette entries, including generated styles, run
``hubtty --print-palette``.

**palettes**
  A list of named palettes. This example changes colors in the built-in
  ``default`` and ``light`` palettes and defines a custom palette.

.. code-block:: yaml

   palettes:
     - name: default
       added-line: ['dark green', '']
       added-word: ['light green', '']
     - name: light
       filename: ['dark cyan', '']
     - name: custom
       filename: ['light yellow', '']

Syntax highlighting in diff views uses additional palette entries for
language tokens.  The defaults are tuned for dark backgrounds.  Override
them the same way as any other palette entry.  On changed lines
(added/removed), syntax colours are combined with the diff background
automatically; the combined attrs follow the naming pattern
``syn-*-on-{added,removed}-line`` (e.g. ``syn-keyword-on-added-line``).
These can also be overridden.

Markdown code blocks combine syntax foregrounds with the ``md-blockcode``
background. Full-width blocks do the same for commentlinks. Customize
``syn-*-on-md-blockcode``, ``link-on-md-blockcode``, or
``focused-link-on-md-blockcode`` to override the derived styles.

The syntax highlighting palette entries are: ``syn-keyword``,
``syn-string``, ``syn-comment``, ``syn-name-function``, ``syn-type``,
``syn-number``, ``syn-builtin``, and ``syn-decorator``.  See
``reference-hubtty.yaml`` for the default color values.

Use ``-p PALETTE`` when no ``palette`` is set in the configuration file.
A configured ``palette`` takes precedence over the command-line option.

**palette**
  This option specifies the default palette.

Keymaps
+++++++

Keymaps work the same way as palettes.  Two keymaps are defined
internally, the `default` keymap and the `vi` keymap.  Individual keys
may be overridden and custom keymaps defined and selected in the
config file or the command line.

**keymaps**
  A list of named keymaps that map commands to one or more keys. If you
  omit a command, Hubtty uses the built-in default binding.

Run ``hubtty --print-keymap`` for a list of commands that can be bound.

The ``interactive-search``, ``next-search-result``, and
``previous-search-result`` commands search within views.
``pull-request-search`` opens the separate pull request query dialog.

For example, if your terminal intercepts ``Ctrl+O``, move pull request search
and interactive search to different keys:

.. code-block:: yaml

   keymaps:
     - name: terminal
       pull-request-search: 'ctrl s'
       interactive-search: 'ctrl i'
   keymap: terminal

For a sequence of keystrokes, put the sequence inside a list of bindings:

.. code-block:: yaml

   keymaps:
     - name: vi
       quit: [[':', 'q']]

Use ``-k KEYMAP`` when no ``keymap`` is set in the configuration file.
A configured ``keymap`` takes precedence over the command-line option.

**keymap**
  Set the default keymap.

.. _search-case:

In-screen search
++++++++++++++++

**search-case**
  Controls case matching in in-screen search, independently of the keymap.
  Use ``sensitive`` (the default) to match case exactly, ``insensitive`` to
  ignore case, or ``smartcase`` to match case exactly only when the query
  contains an uppercase letter. For example, with ``smartcase``, ``readme``
  matches ``README`` but ``Readme`` does not. This setting does not affect
  pull request queries (``Ctrl+O``).

Commentlinks
++++++++++++

Commentlinks are regular expressions that are applied to commit and
review messages.  They can be replaced with internal or external
links, or have colors applied.
Replacements are applied in order. In a syntax-highlighted Markdown code
block, commentlinks can match a line only if it has no syntax-colored
text. Fence delimiters and blocks that are not highlighted are not
processed for commentlinks.

**commentlinks**
  This is a list of commentlink patterns.  Each commentlink pattern is
  a dictionary with the following values:

  **match**
    A regular expression to match against the text of commit or review
    messages.

  **replacements**
    A list of replacement actions to apply to any matches found.
    Several replacement actions are supported, and each accepts
    certain options.  These options may include strings extracted from
    the regular expression match in named groups by enclosing the
    group name in '{}' braces.

  **test-result**
    An optional format string used as a job name. Matches in messages on the
    latest commit can contribute their replacements to the pull request's
    results panel.

  The following replacement actions are supported:

    **text**
      Plain text whose color may be specified.

      **text**
        The replacement text.

      **color**
        The color in which to display the text.  This references a
        palette entry.

    **link**
      A hyperlink with the indicated text that when activated will
      open the user's browser with the supplied URL

      **text**
        The replacement text.

      **url**
        The link target. Named groups and available context values can be
        inserted with ``{braces}``.

    **search**
      A hyperlink that will perform a Hubtty search when activated.

      **text**
        The replacement text.

      **query**
        The search query to use.

This example matches GitHub usernames and replaces them with a link
to an internal Hubtty search for pull requests authored by that user.

.. code-block:: yaml

   commentlinks:
     - match: "(?P<mention_str>[^\\w]@(?P<username>[\\w-]+))"
       replacements:
         - search:
             text: "{mention_str}"
             query: "author:{username}"

Built-in Issue References
+++++++++++++++++++++++++

Hubtty automatically links GitHub issue and pull request references in
comments and descriptions.  Two patterns are recognized:

**#N**
  Links to issue or pull request N in the current repository.  For
  example, ``#1234`` in a comment on ``myorg/myrepo`` will link to
  ``https://github.com/myorg/myrepo/issues/1234``.

**owner/repo#N**
  Links to issue or pull request N in the specified repository.  For
  example, ``otherorg/otherrepo#42`` will link to
  ``https://github.com/otherorg/otherrepo/issues/42``.

GitHub automatically redirects ``/issues/N`` to ``/pull/N`` when the
reference is a pull request, so these links work for both issues and
pull requests.

These built-in commentlinks are applied after any user-defined
commentlinks.

Pull Request List Options
+++++++++++++++++++++++++

**pr-list-query**
  This is the query used for the list of pull requests when a repository is
  selected. The default is ``state:open``.

**pr-list-options**
  This section defines default sorting options for the pull request list.

  **sort-by**
    Sort by ``number`` (the default), ``updated``, ``last-seen``, or
    ``repository``. Use a list such as ``[repository, number]`` to sort by
    more than one field.

  **reverse**
    Set to ``true`` for descending order. The default is ``false``
    (ascending order).

Example:

.. code-block:: yaml

   pr-list-options:
     sort-by: 'number'
     reverse: false

Pull Request View Options
+++++++++++++++++++++++++

**hide-comments**
  This is a list of descriptors which cause matching comments to be
  hidden by default.  Press the `t` key to toggle the display of
  matching comments.

The only supported criterion is `author`.

  **author**
    A regular expression matched from the start of the comment author's
    GitHub username.

For example, to hide comments from a CI system:

.. code-block:: yaml

   hide-comments:
     - author: "^(.*CI|Jenkins)$"

**close-pr-on-review**
  Set to ``true`` to close the pull request view after saving a review.
  The default is ``false``.

.. _diff-settings:

Diff Options
++++++++++++

**diff-default**
  Controls which diff opens when you press ``d`` in the pull request view.
  ``first-commit`` (the default) opens the first commit's diff. ``full``
  opens a combined diff of all commits in the pull request. A commit's own
  **Diff** button still opens that commit's diff.

**diff-view**
  Specifies the default diff layout: ``unified`` or ``side-by-side``
  (the default).

**syntax-highlighting**
  Syntax highlighting is enabled by default in diff views and in Markdown
  code fences that name a supported language. Set this to ``false`` to
  disable it.

  Top-level code blocks in pull request descriptions fill the width of
  the description panel. In pull request messages, commit messages, and
  non-draft inline diff comments, they fill the width of the message body.
  Code blocks in details sections, lists, and blockquotes use inline
  backgrounds instead.

**max-highlight-size**
  Maximum file size (in bytes) for syntax highlighting.  Files larger
  than this threshold are shown without highlighting.  The default is
  ``524288`` (512 KiB). For Markdown code blocks, the limit is applied to
  the character count of the code body before tabs are expanded.

**tab-marker**
  Marks the first column of each expanded tab in both diff layouts. The
  remaining columns are filled with spaces. A nonempty marker must be
  printable and occupy exactly one terminal column. The default is
  ``tab-marker: '»'``. Set ``tab-marker: ''`` to expand tabs to spaces only.

**hide-generated-files**
  A boolean (default ``true``) controlling whether diff content for
  generated files is collapsed in the diff view.  When enabled,
  generated files still appear with their filename and a
  ``[generated]`` marker, but the diff chunks are hidden.  In the pull
  request view, generated files are grouped into a single summary row.
  Press ``G`` (or ``t g`` in vi mode) in the diff view to toggle
  expansion of generated file diffs.

  Generated files are detected from three sources:

  - ``.gitattributes`` entries with ``linguist-generated`` (as used by
    GitHub).  A ``linguist-generated=false`` entry takes highest
    precedence and can un-mark a file.
  - Built-in heuristic patterns for commonly generated files (lock
    files, protobuf output, minified assets, etc.), derived from
    `GitHub Linguist
    <https://github.com/github-linguist/linguist/blob/main/lib/linguist/generated.rb>`_.
  - User-supplied patterns via the ``generated-files`` option below.

**generated-files**
  A list of glob patterns identifying additional generated files
  beyond the built-in heuristics and ``.gitattributes`` markers.
  Patterns without a ``/`` are matched against the basename;
  patterns with a ``/`` are matched against the full path (``*``
  matches within a path component, ``**`` matches across components).

.. code-block:: yaml

   generated-files:
     - "*.snap"
     - "generated/**"

.. _dashboards:

Dashboards
++++++++++

Dashboards bind Hubtty search queries to keys and appear in global help.
Choose keys that don't conflict with commands on the screens where you want
to open the dashboard.

**dashboards**
  A list of dashboards, the format of which is described below.

  **name**
    The name of the dashboard.  This will be displayed in the status
    bar at the top of the screen.

  **query**
    The search query to perform to gather pull requests to be listed in the
    dashboard.

  **key**
    The key to which the dashboard should be bound.

  **sort-by**, **reverse**
    Optional sort settings for this dashboard. They accept the same values
    as ``pr-list-options`` and override those defaults when specified.

Example:

.. code-block:: yaml

   dashboards:
     - name: "My pull requests"
       query: "author:self state:open"
       key: "f6"

Reviewkeys
++++++++++

Reviewkeys save a review without opening the review form. They use any
pending inline comments and the configured message (an empty message if
omitted). Reviewkeys appear in help on the pull request and diff screens.

**reviewkeys**
  A list of reviewkey definitions, the format of which is described
  below.

  **key**
    The key to which this review action should be bound.

  **approval**
    The status for the approval. Must be one of REQUEST_CHANGES, COMMENT, or
    APPROVE.

  **message**
    Optional, it can be used to include a message during the review.

  **description**
    Optional, changes the description for the reviewkey in the help message.

  **draft**
    Optional, keep the review as a draft and don't submit it right away.

  **merge**
    Optional, also request a merge or merge queue entry where available.
    Do not combine this with ``draft: true``: the merge request is separate
    from whether the review is queued for upload.


The following example includes a reviewkey that leaves a "/retest" message on
a review, one that approves the PR, and another one that creates a draft message
requesting for changes.

.. code-block:: yaml

    reviewkeys:
      - key: 'meta 0'
        approval: 'COMMENT'
        message: "/retest"
      - key: 'meta 1'
        approval: 'APPROVE'
        message: ":shipit:"
        description: 'Approve pull request'
      - key: 'meta 2'
        approval: 'APPROVE'
        message: ":shipit:"
        merge: true
        description: 'Approve pull request and merge'
      - key: 'meta 3'
        approval: 'REQUEST_CHANGES'
        message: "Please add unit tests"
        description: 'Request unit tests'
        draft: True

Custom Commands
+++++++++++++++

Custom commands allow binding keys to run shell commands with context
variable interpolation from the current screen.  They appear in the
help text for the screen(s) where they are available.

**custom-commands**
  A list of custom command definitions.  The format of each entry is
  described below.

  **key (required)**
    The key to which this command should be bound.

  **command (required)**
    The shell command to execute.  Context variables enclosed in
    ``{braces}`` are interpolated from the current screen (see the
    table below).  Variable values are automatically shell-quoted for
    safety.

  **description**
    A short description shown in the help text.

  **context**
    A list of screen names where this command is available.  If
    omitted, the command is available on all screens (but
    interpolation will fail if a referenced variable is not available
    on the current screen).  The supported screen names are:

    * ``repository-list``
    * ``pull-request-list``
    * ``pull-request``
    * ``diff``

  **show-output**
    If ``true``, Hubtty shows a running dialog and displays combined stdout
    and stderr when the command finishes. The command runs in a worker thread.
    By default (``false``), the command runs in the background and its output
    is discarded. Neither mode accepts interactive input.

  **timeout**
    Timeout in seconds for commands with ``show-output: true``. The default
    is ``30``. Background commands do not use this timeout.

The available context variables per screen are:

==================== =========================================================
Screen               Variables
==================== =========================================================
repository-list      ``{repository}``, ``{repo_path}``
pull-request-list    ``{repository}``, ``{repo_path}``, ``{number}``,
                     ``{branch}``, ``{author}``, ``{sha}``
pull-request         ``{repository}``, ``{repo_path}``, ``{number}``,
                     ``{branch}``, ``{author}``, ``{sha}``, ``{title}``,
                     ``{url}``
diff                 ``{repository}``, ``{repo_path}``, ``{sha}``
==================== =========================================================

``{repo_path}`` is constructed as ``<git-root>/<repository>`` (the
local clone path, not the GitHub URL).

Commands run in the directory from which Hubtty was launched. Use
``cd {repo_path} &&`` or ``git -C {repo_path}`` to operate inside a
repository checkout. Leave placeholders unquoted in the shell template;
Hubtty quotes each substituted value.

.. warning::

   Context variables (``{number}``, ``{branch}``, ``{title}``,
   ``{author}``, etc.) are populated from pull request data.  A PR
   author is an untrusted party -- they control values such as the
   branch name, title, and commit contents.  Although variable values
   are shell-quoted to prevent direct shell injection, any command
   that checks out, builds, or otherwise executes code from a PR is
   running attacker-controlled content.  Treat the PR context as
   untrusted input.

Example:

.. code-block:: yaml

   custom-commands:
     - key: 'meta 1'
       command: 'xdg-open https://github.com/{repository}/pull/{number}'
       description: 'Open PR in browser'
       context:
         - pull-request
         - pull-request-list
     - key: 'meta 2'
       command: 'gh pr checkout {number} --repo {repository}'
       description: 'Checkout PR with gh CLI'
       show-output: true
       timeout: 60
       context:
         - pull-request

General Options
+++++++++++++++

**breadcrumbs**
  Hubtty displays a footer at the bottom of the screen by default
  which contains navigation information in the form of "breadcrumbs"
  -- short descriptions of previous screens, with the right-most entry
  indicating the screen that will be displayed if you press the `ESC`
  key.  To disable this feature, set this value to `false`.

**display-times-in-utc**
  Times are displayed in the local timezone by default.  To display
  them in UTC instead, set this value to `true`.

**handle-mouse**
  Hubtty handles mouse input by default.  If you don't want it
  interfering with your terminal's mouse handling, set this value to
  `false`.

**ignore-pending-checks**
  Hubtty retries CI checks that are still pending. Some status contexts,
  such as ``tide``, can stay pending because they reflect merge conditions
  rather than a running job. List their names here to exclude them from
  pending-check retry decisions. They still appear in the check results.

  Example:

  .. code-block:: yaml

     ignore-pending-checks:
       - tide

**expire-age**
  Prune closed pull requests whose last update is older than this interval.
  Hubtty removes their cached records and local pull request head refs. The
  default is ``'2 months'``, using the same units as Hubtty's ``age:`` search
  filter. Set ``expire-age: ''`` to disable pruning.

**size-column**
  By default, the size column is a pair of stacked logarithmic graphs.
  The top, red graph represents the number of lines removed, the
  bottom, green graph the number added.  For an alternate
  representation, use this setting.

  **type**
    A string with one of the following values:

    **graph**
      The default stacked bar graphs.

    **split-graph**
      Show the bar graphs side by side.

    **number**
      A single number for the total lines added and removed.

    **disabled**
      Hide the size column.

  **thresholds**
    A list of integers to determine the magnitude of the graph
    increments, or the color coding of the number. For ``graph``, the
    default is four elements: ``[1, 10, 100, 1000]``. ``split-graph`` and
    ``number`` use eight thresholds, defaulting to
    ``[1, 10, 100, 200, 400, 600, 800, 1000]``.

Example:

.. code-block:: yaml

   size-column:
     type: graph
     thresholds: [1, 10, 100, 1000]
