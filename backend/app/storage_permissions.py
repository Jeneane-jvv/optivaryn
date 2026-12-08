"""Restrict the application's dedicated storage directory before opening SQLite."""

import os
import stat
from pathlib import Path


def restrict_data_directory(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        path.chmod(0o700)
        return
    _restrict_windows_tree(path)


def _restrict_windows_tree(path: Path) -> None:
    """Set protected, current-user-only DACLs on a dedicated local Windows tree.

    New files inherit access from their parent. Existing explicit ACLs are replaced
    as well. Requires a filesystem supporting Windows ACLs and a trusted local
    directory with no concurrent external modification. Any error aborts startup.
    """
    import ctypes as c
    from ctypes import wintypes as w

    path = Path(os.path.abspath(path))
    if path.parent == path:
        raise ValueError("Optivaryn storage must be a dedicated directory, not a drive root")

    def check_entry(entry: Path) -> bool:
        info = entry.lstat()
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Reparse points are not supported in Optivaryn storage")
        if stat.S_ISDIR(info.st_mode):
            return True
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Optivaryn storage must contain only directories and regular, non-hardlinked files")
        return False

    # Reject redirected paths before applying any ACL, including existing children.
    for parent in (*reversed(path.parents), path):
        if not check_entry(parent):
            raise ValueError("Optivaryn storage must be a directory")
    entries = [(path, True)]
    pending = [path]
    while pending:
        for child in pending.pop().iterdir():
            is_dir = check_entry(child)
            entries.append((child, is_dir))
            if is_dir:
                pending.append(child)

    kernel = c.WinDLL("kernel32", use_last_error=True)
    advapi = c.WinDLL("advapi32", use_last_error=True)
    ptr = c.c_void_p

    def bind(lib, name, restype, *argtypes):
        function = getattr(lib, name)
        function.restype = restype
        function.argtypes = argtypes
        return function

    get_process = bind(kernel, "GetCurrentProcess", w.HANDLE)
    close_handle = bind(kernel, "CloseHandle", w.BOOL, w.HANDLE)
    local_free = bind(kernel, "LocalFree", ptr, ptr)
    open_token = bind(advapi, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, c.POINTER(w.HANDLE))
    get_token = bind(advapi, "GetTokenInformation", w.BOOL, w.HANDLE, c.c_int, ptr, w.DWORD, c.POINTER(w.DWORD))
    sid_to_string = bind(advapi, "ConvertSidToStringSidW", w.BOOL, ptr, c.POINTER(w.LPWSTR))
    convert_sd = bind(advapi, "ConvertStringSecurityDescriptorToSecurityDescriptorW", w.BOOL, w.LPCWSTR, w.DWORD, c.POINTER(ptr), c.POINTER(w.DWORD))
    get_owner = bind(advapi, "GetSecurityDescriptorOwner", w.BOOL, ptr, c.POINTER(ptr), c.POINTER(w.BOOL))
    get_dacl = bind(advapi, "GetSecurityDescriptorDacl", w.BOOL, ptr, c.POINTER(w.BOOL), c.POINTER(ptr), c.POINTER(w.BOOL))
    set_security = bind(advapi, "SetNamedSecurityInfoW", w.DWORD, w.LPWSTR, c.c_int, w.DWORD, ptr, ptr, ptr, ptr)

    def require(result):
        if not result:
            raise c.WinError(c.get_last_error())

    token = w.HANDLE()
    require(open_token(get_process(), 0x0008, c.byref(token)))  # TOKEN_QUERY
    try:
        size = w.DWORD()
        get_token(token, 1, None, 0, c.byref(size))  # TokenUser
        if c.get_last_error() != 122 or not size.value:  # ERROR_INSUFFICIENT_BUFFER
            raise c.WinError(c.get_last_error())
        buffer = c.create_string_buffer(size.value)
        require(get_token(token, 1, buffer, size, c.byref(size)))
        # TOKEN_USER starts with SID_AND_ATTRIBUTES, whose first field is PSID.
        sid_ptr = c.cast(buffer, c.POINTER(ptr)).contents
        sid_text = w.LPWSTR()
        require(sid_to_string(sid_ptr, c.byref(sid_text)))
        try:
            sid = sid_text.value
        finally:
            local_free(c.cast(sid_text, ptr))
    finally:
        close_handle(token)

    # Directory ACEs inherit onto both files and subdirectories; file ACEs do not.
    for is_dir in (True, False):
        descriptor = ptr()
        flags = "OICI" if is_dir else ""
        require(convert_sd(f"O:{sid}D:P(A;{flags};FA;;;{sid})", 1, c.byref(descriptor), None))
        try:
            owner, dacl = ptr(), ptr()
            present, defaulted = w.BOOL(), w.BOOL()
            require(get_owner(descriptor, c.byref(owner), c.byref(defaulted)))
            require(get_dacl(descriptor, c.byref(present), c.byref(dacl), c.byref(defaulted)))
            if not owner.value or not present.value or not dacl.value:
                raise RuntimeError("Refusing to set an incomplete Windows storage ACL")
            for entry, entry_is_dir in entries:
                if entry_is_dir == is_dir:
                    # SE_FILE_OBJECT, OWNER | DACL | PROTECTED_DACL.
                    status = set_security(str(entry), 1, 0x80000005, owner, None, dacl, None)
                    if status:
                        raise c.WinError(status)
        finally:
            local_free(descriptor)
