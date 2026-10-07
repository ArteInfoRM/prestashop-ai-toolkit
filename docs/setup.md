# Setup

Requirements: Git, Python 3.10 or later, an AI assistant able to run local
commands, and network access to the shop. No pip packages or Composer needed.

Clone the actual repository URL once published, then open its root directory.
Use relative commands below; Windows users can replace `python3` with `py -3`.

```sh
python3 tools/ps_api.py init
```

This creates an ignored `local/` directory and copies the example configuration
without overwriting an existing file. On POSIX systems the directory is created
with mode 700 and the configuration with mode 600. On Windows restrict access
to your user through filesystem permissions. The file is plaintext, not encrypted.

Edit local/shops.json privately. Use a separate key per site and purpose. Start
with GET-only permissions on the resources actually needed. Enable the legacy
Webservice in Advanced Parameters > Webservice and activate each key.

```sh
python3 tools/ps_api.py sites
python3 tools/ps_api.py check --site shop-demo --credential read
```

Replace `shop-demo` with your actual alias. Aliases are local labels, not domains.
The check performs an authenticated GET of the API root. Success confirms that
the endpoint responds with a Webservice resource listing; it does not prove
access to every resource or any write permission.

On another PC repeat these steps or transfer your configuration using a private
channel. Git intentionally does not synchronize local keys. Paths are resolved
relative to the client file, so the client can also be invoked by absolute path.

Before publishing, review Git-visible and staged files and preserve the MIT
license and copyright notices in LICENSE.
Never initialize Git in a parent workspace or force-add local/. No Git remote,
commit, tag or publication is created by the client.

## Optional local commit guard

To run the secret check automatically before commits in this clone:

```sh
git config --local core.hooksPath .githooks
```

This affects this repository only. It must be repeated on each new clone and
does not alter user or global Git configuration. The bundled hook fails if the
staged content contains a recognized secret or a forbidden local file. It is
not installed automatically and does not replace reviewing the staged diff.

Reference: [Create Webservice access](https://devdocs.prestashop-project.org/8/webservice/tutorials/creating-access/).
