Authentication
==============

Sign in with a device code
--------------------------

When no token is configured for the selected server, Hubtty starts GitHub's
OAuth device flow. Open the verification URL it prints, enter the one-time
code, and authorize Hubtty. The token is saved for future runs.

An organization with OAuth app access restrictions may require an owner to
approve Hubtty before it can access organization resources. See
`GitHub's OAuth app approval guide`_. If reviews fail to upload, check the
organization's policy and whether your account can review the pull request.

.. _GitHub's OAuth app approval guide: https://docs.github.com/en/organizations/managing-oauth-access-to-your-organizations-data/approving-oauth-apps-for-your-organization

.. _authentication-config-file:

Use a personal access token
---------------------------

If you use a personal access token, follow `GitHub's token guide`_ to choose
one that covers the repositories and actions you need and is allowed by your
organization. Fine-grained tokens have limitations for workflows such as
reviewing public repositories you don't belong to and reading check runs.

For a classic token, choose ``public_repo`` for public repositories or ``repo``
if you need private repository access. Hubtty's device flow also requests
``read:org`` for organization access. See `GitHub's scope reference`_ for what
these scopes allow. Personal access tokens are still subject to organization
policies and may require approval or single sign-on authorization.

Store the token in ``~/.config/hubtty/hubtty_auth.yaml`` (or
``$XDG_CONFIG_HOME/hubtty/hubtty_auth.yaml`` if ``XDG_CONFIG_HOME`` is set).
The top-level key must match the server's ``name`` in ``hubtty.yaml``:

.. code-block:: yaml

   github.com:
     token: YOUR_TOKEN

This file contains the token in plain text. Keep it private (file mode
``0600``) and don't commit it to a repository. To trigger device-code sign-in
again, remove the token entry for the selected server and restart Hubtty.

.. _GitHub's token guide: https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/managing-your-personal-access-tokens
.. _GitHub's scope reference: https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/scopes-for-oauth-apps

Authenticate Git fetches
------------------------

The token above authenticates Hubtty's API requests. Git uses its own
credentials when cloning or fetching. If the API can see a private
repository but Git can't fetch it, check your HTTPS credentials or set
``git-url: ssh://git@github.com`` in the server entry to use your GitHub SSH
credentials. See :ref:`server-settings`.
