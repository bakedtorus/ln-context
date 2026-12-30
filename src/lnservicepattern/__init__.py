"""The standard patterns a hosted service uses to be reached.

The local owner-only socket ingress and the two interaction patterns (request-reply, and the durable message pattern
whose engine is lnmpmc) live here, apart from lncontext: the store's owner process mounts its service through
:class:`lnservicepattern.local_service_host.LocalServiceHost`, and ln-context's MCP servers reach it through
:class:`lnservicepattern.service_client.ServiceClient`.

A service gives :class:`~lnservicepattern.service_settings.ServiceSettings` and one handler per door in a
:class:`~lnservicepattern.service_definition.ServiceDefinition`, and writes no listener, authentication or resend code.
Dependencies run service → this package → lnmpmc; this package does not import lncontext, and lnmpmc does
not import it.

This package head imports no submodule: a user imports the module it needs by name, so the client side
loads none of the server side and a request-reply host loads no durable message engine. Inside the package the ingress
reaches the interaction implementations through :mod:`lnservicepattern.interaction_seam` only, and the client and the
server share :mod:`lnservicepattern.service_wire` only.
"""
