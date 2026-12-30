"""Select the OS local stream transport at one boundary.

POSIX gets the standard library's AF_UNIX stream socket; Windows gets
:class:`lnservicepattern.windows_unix_socket.WindowsUnixSocket`, the AF_UNIX adapter for Python builds without
AF_UNIX. The local socket ingress and its clients open their local streams here.
"""
import socket
import sys


def local_stream() -> socket.socket:
    if sys.platform == "win32":
        from lnservicepattern.windows_unix_socket import WindowsUnixSocket
        return WindowsUnixSocket()
    return socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
