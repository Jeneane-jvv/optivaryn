"""Verify storage filesystem restrictions, not HTTP caller authentication."""

import json
import os
import stat
import subprocess
from pathlib import Path


def _powershell(path, script):
    # Use the Windows system PowerShell rather than executing a PATH lookup.
    import ctypes
    from ctypes import wintypes

    get_system_directory = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW
    get_system_directory.argtypes = [wintypes.LPWSTR, wintypes.UINT]
    get_system_directory.restype = wintypes.UINT
    buffer = ctypes.create_unicode_buffer(32768)
    length = get_system_directory(buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise ctypes.WinError(ctypes.get_last_error())
    executable = Path(buffer.value) / "WindowsPowerShell/v1.0/powershell.exe"
    return subprocess.run(
        [str(executable), "-NoProfile", "-NonInteractive", "-Command", "$ErrorActionPreference='Stop'; " + script],
        env={**os.environ, "OPTIVARYN_ACL_TEST_PATH": str(path)},
        shell=False, check=True, capture_output=True, text=True, timeout=30,
    ).stdout


def _assert_windows_acl(path, *, protected):
    result = json.loads(_powershell(path, r"""
        $sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
        $acl = Get-Acl -LiteralPath $env:OPTIVARYN_ACL_TEST_PATH
        $rules = @($acl.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]) | ForEach-Object {
            @{ sid = $_.IdentityReference.Value; type = [int]$_.AccessControlType; rights = [int]$_.FileSystemRights }
        })
        @{ current = $sid.Value; owner = $acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value;
           protected = $acl.AreAccessRulesProtected; rules = $rules } | ConvertTo-Json -Compress -Depth 4
    """))
    assert result["owner"] == result["current"]
    if protected:
        assert result["protected"]
    assert result["rules"]
    for rule in result["rules"]:
        assert rule["sid"] == result["current"]
        assert rule["type"] == 0  # Allow
    assert any(rule["rights"] & 0x1F01FF == 0x1F01FF for rule in result["rules"])


def _assert_private(path):
    if os.name == "nt":
        _assert_windows_acl(path, protected=True)
    else:
        assert stat.S_IMODE(path.stat().st_mode) == 0o700


def test_data_directory_is_owner_only(client, settings):
    _assert_private(settings.data_dir)
    if os.name == "nt":
        # New storage created after startup must inherit the restricted ACL.
        _assert_windows_acl(settings.db_path, protected=False)
        _assert_windows_acl(settings.media_dir, protected=False)


def test_existing_open_data_directory_is_restricted_at_startup(settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings.data_dir.mkdir(parents=True)
    if os.name == "nt":
        # Seed an explicit Everyone rule on both directory and file, not just inheritance.
        old_file = settings.data_dir / "acl-test.txt"
        old_file.write_text("disposable test data", encoding="utf-8")
        for path in (settings.data_dir, old_file):
            _powershell(path, r"""
                $acl = Get-Acl -LiteralPath $env:OPTIVARYN_ACL_TEST_PATH
                $everyone = [System.Security.Principal.SecurityIdentifier]::new('S-1-1-0')
                $rule = [System.Security.AccessControl.FileSystemAccessRule]::new($everyone, 'Read', 'Allow')
                $acl.AddAccessRule($rule)
                Set-Acl -LiteralPath $env:OPTIVARYN_ACL_TEST_PATH -AclObject $acl
            """)
    else:
        settings.data_dir.chmod(0o755)
    with TestClient(create_app(settings), base_url="http://localhost"):
        _assert_private(settings.data_dir)
        if os.name == "nt":
            _assert_windows_acl(old_file, protected=True)
            assert old_file.read_text(encoding="utf-8") == "disposable test data"
