"""Windows account identity and owner-only filesystem objects.

Only the account SID, LocalSystem and Administrators may hold allow ACEs.
Existing insecure objects are refused, never silently repaired.
"""
from __future__ import annotations

import ctypes as c
import os
import sys
from contextlib import contextmanager
from ctypes import wintypes as w
from functools import lru_cache
from pathlib import Path
from lnservicepattern.local_socket_access import AF_UNIX_REPARSE_TAG

# Every name below is a Windows API: mypy judges the rest of this module per platform, and an import
# anywhere else fails loudly here instead of at the first missing Windows attribute.
if sys.platform != "win32":
    raise ImportError(f"{__name__} is Windows-only; imported on {sys.platform}")

K = c.WinDLL("kernel32", use_last_error=True)
A = c.WinDLL("advapi32", use_last_error=True)
U = c.WinDLL("userenv", use_last_error=True)


def api(dll, name, result, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = result, args
    return f


close = api(K, "CloseHandle", w.BOOL, w.HANDLE)
free = api(K, "LocalFree", c.c_void_p, c.c_void_p)
_current = api(K, "GetCurrentProcess", w.HANDLE)
_token = api(A, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, c.POINTER(w.HANDLE))
_info = api(A, "GetTokenInformation", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD))
_sid_text = api(A, "ConvertSidToStringSidW", w.BOOL, c.c_void_p, c.POINTER(w.LPWSTR))
_profile = api(U, "GetUserProfileDirectoryW", w.BOOL, w.HANDLE, w.LPWSTR, c.POINTER(w.DWORD))
_descriptor = api(A, "ConvertStringSecurityDescriptorToSecurityDescriptorW", w.BOOL, w.LPCWSTR, w.DWORD, c.POINTER(c.c_void_p), c.c_void_p)
_security = api(A, "GetSecurityInfo", w.DWORD, w.HANDLE, c.c_int, w.DWORD, c.POINTER(c.c_void_p), c.c_void_p, c.POINTER(c.c_void_p), c.c_void_p, c.POINTER(c.c_void_p))
_ace = api(A, "GetAce", w.BOOL, c.c_void_p, w.DWORD, c.POINTER(c.c_void_p))
_create_dir = api(K, "CreateDirectoryW", w.BOOL, w.LPCWSTR, c.c_void_p)
_create_file = api(K, "CreateFileW", w.HANDLE, w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE)
_file_info = api(K, "GetFileInformationByHandleEx", w.BOOL, w.HANDLE, c.c_int, c.c_void_p, w.DWORD)



class Security(c.Structure):
    _fields_ = [("length", w.DWORD), ("descriptor", c.c_void_p), ("inherit", w.BOOL)]


class AttributeTag(c.Structure):
    # FILE_ATTRIBUTE_TAG_INFO, the FileAttributeTagInfo (9) class of GetFileInformationByHandleEx.
    _fields_ = [("attributes", w.DWORD), ("tag", w.DWORD)]


class Acl(c.Structure):
    _fields_ = [("revision", w.BYTE), ("reserved", w.BYTE), ("size", w.WORD), ("count", w.WORD), ("reserved2", w.WORD)]


def check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


def sid_text(sid):
    text = w.LPWSTR()
    check(_sid_text(sid, c.byref(text)))
    try:
        return text.value
    finally:
        free(text)


@lru_cache(maxsize=1)
def account() -> tuple[str, Path]:
    token = w.HANDLE()
    check(_token(_current(), 8, c.byref(token)))
    try:
        size = w.DWORD()
        _info(token, 1, None, 0, c.byref(size))
        data = c.create_string_buffer(size.value)
        check(_info(token, 1, data, size, c.byref(size)))
        sid = sid_text(c.cast(data, c.POINTER(c.c_void_p))[0])
        size = w.DWORD()
        _profile(token, None, c.byref(size))
        home = c.create_unicode_buffer(size.value)
        check(_profile(token, home, c.byref(size)))
        return sid, Path(home.value).resolve(strict=True)
    finally:
        close(token)


@contextmanager
def security_attributes():
    sid, _ = account()
    descriptor = c.c_void_p()
    check(_descriptor(f"O:{sid}D:P(A;OICI;FA;;;{sid})(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)", 1, c.byref(descriptor), None))
    attrs = Security(c.sizeof(Security), descriptor, False)
    try:
        yield c.byref(attrs)
    finally:
        free(descriptor)


def require_private_handle(handle):
    owner, acl, descriptor = c.c_void_p(), c.c_void_p(), c.c_void_p()
    error = _security(handle, 1, 5, c.byref(owner), None, c.byref(acl), None, c.byref(descriptor))
    if error:
        raise c.WinError(error)
    try:
        sid, _ = account()
        if sid_text(owner) != sid or not acl:
            raise PermissionError("object owner or DACL is not private")
        allowed = {sid, "S-1-5-18", "S-1-5-32-544", "S-1-3-4"}  # OWNER RIGHTS, after owner equality
        for index in range(c.cast(acl, c.POINTER(Acl)).contents.count):
            ace = c.c_void_p()
            check(_ace(acl, index, c.byref(ace)))
            kind = c.c_ubyte.from_address(ace.value).value
            # Reject unfamiliar ACE formats rather than infer their authority.
            if kind == 1:  # deny ACE grants no access
                continue
            if kind != 0 or sid_text(ace.value + 8) not in allowed:
                raise PermissionError("object grants access outside the account")
    finally:
        free(descriptor)


def open_private(path: Path, *, create=False, exclusive=False, directory=False, writable=False):
    import msvcrt
    disposition = 1 if exclusive else (4 if create else 3)
    access = 0x80000000 | (0x40000000 if writable else 0)
    flags = 0x00200000 | (0x02000000 if directory else 0)  # open reparse point, backup semantics
    with security_attributes() as attrs:
        handle = _create_file(str(path), access, 3, attrs, disposition, flags, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        # Opening the link itself prevents following a substituted reparse point.
        if path.lstat().st_file_attributes & 0x400:
            raise PermissionError("reparse points are not private objects")
        require_private_handle(handle)
        if directory:
            result, handle = handle, None
            return result
        fd = msvcrt.open_osfhandle(handle, os.O_RDWR if writable else os.O_RDONLY)
        handle = None
        if os.fstat(fd).st_nlink != 1:
            os.close(fd)
            raise PermissionError("hard-linked private object")
        return fd
    finally:
        if handle:
            close(handle)


def require_private(path: Path, *, directory=False):
    handle = open_private(path, directory=directory)
    if directory:
        close(handle)
    else:
        os.close(handle)


def require_private_socket(path: Path) -> None:
    """Refuse an AF_UNIX socket file that is not this account's private object.

    ``require_private`` refuses every reparse point, and an AF_UNIX socket file is one, so a socket endpoint gets its
    own check. The path is opened without following a reparse point (FILE_FLAG_OPEN_REPARSE_POINT, with
    FILE_FLAG_BACKUP_SEMANTICS so a directory junction opens too and is judged by its tag). On that one handle the
    reparse tag must be AF_UNIX's; any other tag (symbolic link, junction, ...) or no reparse point at all is refused.
    Then ``require_private_handle`` applies the owner and DACL rules of ``require_private`` to the same handle, so
    the tag and the security descriptor judged belong to one file. The open asks only READ_CONTROL and
    FILE_READ_ATTRIBUTES and shares read, write and delete, so it never blocks the listener's own unlink.
    A refusal, and a denied open, is a PermissionError; any other OS failure propagates as the OSError it is.
    """
    handle = _create_file(str(path), 0x00020000 | 0x0080, 7, None, 3, 0x00200000 | 0x02000000, None)
    if handle == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        info = AttributeTag()
        check(_file_info(handle, 9, c.byref(info), c.sizeof(info)))
        if not info.attributes & 0x400 or info.tag != AF_UNIX_REPARSE_TAG:
            raise PermissionError(f"not an AF_UNIX socket file (attributes {info.attributes:#x}, "
                                  f"reparse tag {info.tag:#x})")
        require_private_handle(handle)
    finally:
        close(handle)


def private_directory(path: Path):
    if not path.parent.exists():
        private_directory(path.parent)
    with security_attributes() as attrs:
        if not _create_dir(str(path), attrs) and c.get_last_error() != 183:
            raise c.WinError(c.get_last_error())
    if not path.is_dir():
        raise NotADirectoryError(path)
    require_private(path, directory=True)
