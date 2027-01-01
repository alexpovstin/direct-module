"""Create new protected evidence files; never repair or modify existing owners."""
import ctypes as c
import os
import struct
from contextlib import ExitStack
from pathlib import Path


def windows_private_create(path, data=None):
    """Native CREATE_NEW/CreateDirectoryW, explicit user owner and protected one-user DACL."""
    from ctypes import wintypes as w

    directory = data is None
    path = Path(path)
    if os.name != "nt" or not path.is_absolute() or ".." in path.parts:
        raise ValueError("private_path_invalid")
    k = c.WinDLL("kernel32", use_last_error=True)
    a = c.WinDLL("advapi32", use_last_error=True)
    P, D = c.c_void_p, w.DWORD

    def bind(dll, name, result, args):
        fn = getattr(dll, name)
        fn.restype, fn.argtypes = result, args
        return fn

    create = bind(k, "CreateFileW", w.HANDLE, [w.LPCWSTR, D, D, P, D, D, w.HANDLE])
    mkdir = bind(k, "CreateDirectoryW", w.BOOL, [w.LPCWSTR, P])
    close = bind(k, "CloseHandle", w.BOOL, [w.HANDLE])
    localfree = bind(k, "LocalFree", P, [P])
    proc = bind(k, "GetCurrentProcess", w.HANDLE, [])
    drive = bind(k, "GetDriveTypeW", w.UINT, [w.LPCWSTR])
    filetype = bind(k, "GetFileType", D, [w.HANDLE])
    infofn = bind(k, "GetFileInformationByHandle", w.BOOL, [w.HANDLE, P])
    write = bind(k, "WriteFile", w.BOOL, [w.HANDLE, P, D, c.POINTER(D), P])
    flush = bind(k, "FlushFileBuffers", w.BOOL, [w.HANDLE])
    opentoken = bind(a, "OpenProcessToken", w.BOOL, [w.HANDLE, D, c.POINTER(w.HANDLE)])
    tokeninfo = bind(a, "GetTokenInformation", w.BOOL, [w.HANDLE, c.c_int, P, D, c.POINTER(D)])
    sidlength = bind(a, "GetLengthSid", D, [P])
    validsid = bind(a, "IsValidSid", w.BOOL, [P])
    sidstring = bind(a, "ConvertSidToStringSidW", w.BOOL, [P, c.POINTER(P)])
    validacl = bind(a, "IsValidAcl", w.BOOL, [P])
    getsec = bind(a, "GetSecurityInfo", D, [w.HANDLE, c.c_int, D, c.POINTER(P), P, c.POINTER(P),
                                         P, c.POINTER(P)])
    getctrl = bind(a, "GetSecurityDescriptorControl", w.BOOL, [P, c.POINTER(w.WORD), c.POINTER(D)])
    sddl = bind(a, "ConvertStringSecurityDescriptorToSecurityDescriptorW", w.BOOL,
                [w.LPCWSTR, D, c.POINTER(P), c.POINTER(D)])

    class Info(c.Structure):
        _fields_ = [("attributes", D), ("creation", w.FILETIME), ("access", w.FILETIME),
                    ("write", w.FILETIME), ("volume", D), ("high", D), ("low", D),
                    ("links", D), ("index_high", D), ("index_low", D)]

    class Attrs(c.Structure):
        _fields_ = [("nLength", D), ("lpSecurityDescriptor", P), ("bInheritHandle", w.BOOL)]

    def sidbytes(ptr):
        if not ptr or not validsid(ptr):
            raise ValueError("private_sid_invalid")
        return c.string_at(ptr, sidlength(ptr))

    def checked(handle, is_directory, stack):
        if handle == c.c_void_p(-1).value:
            raise OSError("private_create_refused")
        stack.callback(close, handle)
        info = Info()
        if (filetype(handle) != 1 or not infofn(handle, c.byref(info))
                or bool(info.attributes & 0x10) != is_directory or info.attributes & 0x400
                or (not is_directory and info.links != 1)):
            raise ValueError("private_file_type")
        return handle

    def descriptor(handle, expected, is_directory):
        owner, dacl, sd = P(), P(), P()
        rc = getsec(handle, 1, 5, c.byref(owner), None, c.byref(dacl), None, c.byref(sd))
        if rc or not sd:
            if sd:
                localfree(sd)
            raise ValueError("private_security_refused")
        try:
            flags, rev = w.WORD(), D()
            if (not getctrl(sd, c.byref(flags), c.byref(rev)) or flags.value & 0x1004 != 0x1004
                    or not dacl or not validacl(dacl) or sidbytes(owner) != expected):
                raise ValueError("private_security_mismatch")
            size = struct.unpack("<H", c.string_at(dacl, 4)[2:4])[0]
            raw = c.string_at(dacl, size)
            if len(raw) < 16:
                raise ValueError("private_dacl_mismatch")
            revision, _, length, count, _ = struct.unpack_from("<BBHHH", raw)
            kind, aceflags, aclength, mask = struct.unpack_from("<BBHI", raw, 8)
            if (revision not in (2, 4) or length != len(raw) or count != 1 or kind != 0
                    or aceflags != (3 if is_directory else 0) or aclength != len(raw)-8
                    or mask != 0x001f01ff or raw[16:] != expected):
                raise ValueError("private_dacl_mismatch")
        finally:
            localfree(sd)

    if drive(path.anchor) != 3:
        raise ValueError("private_volume_invalid")
    with ExitStack() as stack:
        token = w.HANDLE()
        if not opentoken(proc(), 8, c.byref(token)):
            raise ValueError("private_identity_refused")
        stack.callback(close, token)
        size = D()
        tokeninfo(token, 1, None, 0, c.byref(size))
        if not 0 < size.value <= 65536:
            raise ValueError("private_identity_refused")
        buf = c.create_string_buffer(size.value)
        if not tokeninfo(token, 1, buf, size.value, c.byref(size)):
            raise ValueError("private_identity_refused")
        ptr = c.cast(buf, c.POINTER(P))[0]
        user = sidbytes(ptr)
        sidptr = P()
        if not sidstring(ptr, c.byref(sidptr)):
            raise ValueError("private_identity_refused")
        stack.callback(localfree, sidptr)
        sid = c.wstring_at(sidptr)
        # Pin every existing ancestor; do not grant, repair or replace any path.
        for parent in reversed(path.parents):
            checked(create(str(parent), 0x80, 1, None, 3, 0x02200000, None), True, stack)
        sd, length = P(), D()
        ace = "OICI" if directory else ""
        if not sddl("O:"+sid+"D:P(A;"+ace+";FA;;;"+sid+")", 1, c.byref(sd), c.byref(length)):
            raise ValueError("private_descriptor_refused")
        stack.callback(localfree, sd)
        attrs = Attrs(c.sizeof(Attrs), sd, False)
        if directory:
            if not mkdir(str(path), c.byref(attrs)):
                raise OSError("private_create_refused")
            h = checked(create(str(path), 0x20080, 1, None, 3, 0x02200000, None), True, stack)
            descriptor(h, user, True)
            return
        h = checked(create(str(path), 0x40020080, 0, c.byref(attrs), 1, 0x00200000, None),
                    False, stack)
        descriptor(h, user, False)
        if data:
            blob = c.create_string_buffer(data)
            written = D()
            if not write(h, blob, len(data), c.byref(written), None) or written.value != len(data):
                raise OSError("private_write_refused")
        if not flush(h):
            raise OSError("private_flush_refused")
        descriptor(h, user, False)


def make_private_dir(path):
    if os.name == "nt":
        windows_private_create(path)
    else:
        path.mkdir(exist_ok=False)


def write_private(path, data):
    if os.name == "nt":
        windows_private_create(path, data)
    else:
        with path.open("xb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
