"""access — how a process reaches the project's store.

Discovery alone decides where the store is (:mod:`~lncontext.store.store_discovery`). This layer answers the next
question: one owner process per store holds it open on this machine (:mod:`.direct_owner_service`), and every MCP server
is a client of it over a local socket (:mod:`.direct_owner_client`). A store directory another server's file marks as
its own is never opened here; the refusal names the file and what to do
(:mod:`~lncontext.store.external_store_marker`).
"""
