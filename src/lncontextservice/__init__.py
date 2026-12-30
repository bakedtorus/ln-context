"""lncontextservice — where an agent reaches ln-context: the MCP surface, the hooks, and the plugin skill.

The surface (:mod:`.surface`) answers the record tools over MCP; the hooks (:mod:`.hooks`) supply coordinates and keep
the per-session state; :mod:`.access` decides how this process reaches a store — through the one owner process of
this machine — and holds the profile home's ln-context part; :mod:`.operational_space` bounds
the logs and journals ln-context keeps beside a store and in the profile home. The memory itself — the store, the
search index and the window engine — is :mod:`lncontext` (core), which this package reads and which never reads it
back. :mod:`.installer` wires the hosts of one machine to all of it.
"""
