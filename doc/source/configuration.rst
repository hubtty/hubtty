Configuration
-------------

Hubtty uses a YAML based configuration file that it looks for at
``$XDG_CONFIG_HOME/hubtty/hubtty.yaml``.  Several sample configuration files
are included.  You can find them in the examples/ directory of the
`source distribution
<https://github.com/hubtty/hubtty/tree/master/examples>`_ or
the share/hubtty/examples directory after installation.

The sample config files are as follows:

**minimal-hubtty.yaml**
  Only contains the parameters required for Hubtty to actually run.

**reference-hubtty.yaml**
  An exhaustive list of all supported options with examples.

**openshift-hubtty.yaml**
  A configuration designed for OpenShift reviews.

Hubtty uses local git repositories to perform much of its work.  These
can be the same git repositories that you use when developing a
project.  Hubtty will not alter the working directory or index unless
you request it to (and even then, the usual git safeguards against
accidentally losing work remain in place).  You will need to supply
the name of a directory where Hubtty will find or clone git
repositories for your projects as the ``git-root`` parameter.

The config file is designed to support multiple Github instances.  The
first one is used by default, but others can be specified by supplying
the name on the command line.

Configuration Reference
~~~~~~~~~~~~~~~~~~~~~~~

The following describes the values that may be set in the
configuration file.

Servers
+++++++

This section lists the servers that Hubtty can talk to.  Multiple
servers may be listed; by default, Hubtty will use the first one
listed.  To select another, simply specify its name on the command
line.

**servers**
  A list of server definitions.  The format of each entry is described
  below.

  **name (required)**
    A name that describes the server, to reference on the command
    line.

  **url**
    The URL of the Github server.  HTTPS should be preferred.
    Defaults to https://github.com/.

  **api-url**
    The base URL for GitHub API requests. Defaults to
    ``https://api.github.com/`` independently of ``url``. For example, a
    GitHub Enterprise Server REST endpoint uses
    ``https://github.example.com/api/v3/``. Hubtty sends the server's API
    token to this endpoint, so use a trusted HTTPS URL.

  **git-url**
    The URL to clone git repos. By default, <url> is used. For a list
    of valid URLs, see:
    https://www.kernel.org/pub/software/scm/git/docs/git-clone.html#URLS
    Set git-url to ssh://git@github.com in order to clone private repos.

  **git-root (required)**
    A location where Hubtty should store its git repositories.  These
    can be the same git repositories where you do your own work --
    Hubtty will not modify them unless you tell it to, and even then
    the normal git protections against losing work remain in place.

  **dburi**
    The location of Hubtty's sqlite database.  If you have more than
    one server, you should specify a dburi for any additional servers.
    By default a SQLite database called ``$XDG_DATA_HOME/hubtty/hubtty.db``
    is used.

  **log-file**
    By default Hubtty logs errors to a file and truncates that file
    each time it starts (so that it does not grow without bound).  If
    you would like to log to a different location, you may specify it
    with this option. Defaults to ``$XDG_DATA_HOME/hubtty/hubtty.log``.

  **socket**
    Hubtty listens on a unix domain socket for remote commands at
    ``$XDG_RUNTIME_DIR/hubtty.sock``.  This option may be used to change the
    path.

  **lock-file**
    Hubtty uses a lock file per server to prevent multiple processes
    from running at the same time. The default is
    ``$XDG_RUNTIME_DIR/hubtty.servername.lock``.

  **additional-repositories**
    By default hubtty lists all repositories to which the user has explicit
    permission.  You can add extra repositories to this list using the
    additional-repositories.

Example:

.. code-block:: yaml

   servers:
     - name: CHANGEME
       git-root: ~/git/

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
<http://urwid.org/manual/displayattributes.html#foreground-and-background-settings>`_

To list the default palette entries, including generated styles, run
``hubtty --print-palette``.

The following example alters two colors in the default palette, one
color in the light palette, and one color in a custom palette.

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

Palettes may be selected at runtime with the `-p PALETTE` command
line option, or you may set the default palette in the config file.

**palette**
  This option specifies the default palette.

Keymaps
+++++++

Keymaps work the same way as palettes.  Two keymaps are defined
internally, the `default` keymap and the `vi` keymap.  Individual keys
may be overridden and custom keymaps defined and selected in the
config file or the command line.

Each keymap contains a mapping of command -> key(s).  If a command is
not specified, Hubtty will use the keybinding specified in the default
map.  More than one key can be bound to a command.

Run `hubtty --print-keymap` for a list of commands that can be bound.

The following example modifies the `default` keymap:

.. code-block:: yaml

   keymaps:
     - name: default
       diff: 'd'
     - name: custom
       review: ['r', 'R']
     - name: osx #OS X blocks ctrl+o
       pr-search: 'ctrl s'


To specify a sequence of keys, they must be a list of keystrokes
within a list of key series.  For example:

.. code-block:: yaml

   keymaps:
     - name: vi
       quit: [[':', 'q']]

The default keymap may be selected with the `-k KEYMAP` command line
option, or in the config file.

**keymap**
  Set the default keymap.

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
        The color in which to display the text.  This references a
        palette entry.

    **search**
      A hyperlink that will perform a Hubtty search when activated.

      **text**
        The replacement text.

      **query**
        The search query to use.

This example matches Github usernames, and replaces them with a link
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
  selected.  The default is `state:open`.

**pr-list-options**
  This section defines default sorting options for the pull request list.

  **sort-by**
    This key specifies the sort order, which can be `number` (the
    pull request number), `updated` (when the pull request was last updated), or
    `last-seen` (when the pull request was last opened in Hubtty).

  **reverse**
    This is a boolean value which indicates whether the list should be
    in ascending (`true`) or descending (`false`) order.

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
    A regular expression to match against the comment author's name.

For example, to hide comments from a CI system:

.. code-block:: yaml

   hide-comments:
     - author: "^(.*CI|Jenkins)$"

**diff-default**
  Controls which diff is opened when pressing `d` in the pull request
  view.  The values ``first-commit`` (the default) and ``full`` are
  supported.  ``first-commit`` opens the diff for the first (or
  selected) commit.  ``full`` opens a combined diff of all commits in
  the pull request.

**diff-view**
  Specifies how patch diffs should be displayed.  The values `unified`
  or `side-by-side` (the default) are supported.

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

**close-pr-on-review**
  When a review is saved, close the pull request view and pop up to the
  previous screen, which will be the pull request list for the repo.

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
    <https://github.com/github-linguist/linguist/blob/master/lib/linguist/generated.rb>`_.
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

Dashboards
++++++++++

This section defines customized dashboards.  You may supply any
Hubtty search string and bind them to any key.  They will appear in
the global help text, and pressing the key anywhere in Hubtty will
run the query and display the results.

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

Example:

.. code-block:: yaml

   dashboards:
     - name: "My pull requests"
       query: "author:self state:open"
       key: "f2"

Reviewkeys
++++++++++

Reviewkeys are hotkeys that perform immediate reviews within the
pull request screen.  Any pending comments or review messages will be
attached to the review; otherwise an empty review message will be
left.
Reviewkeys appear in the help text for the pull request screen.

**reviewkeys**
  A list of reviewkey definitions, the format of which is described
  below.

  **key**
    This key to which this review action should be bound.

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
    Optional, merge the pull request directly.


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
    If ``true``, the command runs synchronously and its stdout/stderr
    is displayed in a dialog when it finishes.  The default is
    ``false`` (fire-and-forget background execution).

  **timeout**
    Timeout in seconds.  The default is ``30``.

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

Commands run in the directory from which Hubtty was launched.  Use
``cd {repo_path} &&`` or ``git -C {repo_path}`` to operate inside a
repository checkout.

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
  Hubtty re-polls CI checks while any check is still "pending".  Some
  status contexts (like ``tide``) remain pending indefinitely because
  they reflect merge-gate conditions rather than CI jobs.  List their
  names here to exclude them from pending-check polling decisions.

  Example:

  .. code-block:: yaml

     ignore-pending-checks:
       - tide

**expire-age**
  By default, closed pull requests that are older than two months are
  removed from the local database (and their refs are removed from the
  local git repos so that git may garbage collect them).  If you would
  like to change the expiration delay or disable it, uncomment the
  following line.  The time interval is specified in the same way as
  the "age:" term in Github's search syntax.  To disable it
  altogether, set the value to the empty string.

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
      Rather than vertically stacked, the bar graphs are side-by-side

    **number**
      A single number which represents the number of lines changed
      (added and removed).

  **thresholds**
    A list of integers to determine the magnitude of the graph
    increments, or the color coding of the number.  If the type is
    ``graph`` or ``split-graph``, the list should be four elements
    long.  The default is 1, 10, 100, 1000 for a logarithmic
    representation.  If the type is ``number``, the list should be
    eight elements long; the default in that case is 1, 10, 100, 200,
    400, 600, 800, 1000.

Example:

.. code-block:: yaml

   size-column:
     type: graph
     thresholds: [1, 10, 100, 1000]
