"""Use Windows DPAPI so the project can be launched from this same PC."""
import os
import subprocess


def convert_key(value, *, encrypt):
    if os.name != "nt":
        raise ValueError("仅 Windows 支持在本机加密记住 Key，可选择仅本次使用。")
    machine_scope = encrypt or value.startswith("machine:")
    if not encrypt and machine_scope:
        value = value.removeprefix("machine:")
    scope = "LocalMachine" if machine_scope else "CurrentUser"
    transform = (
        "$b=[Text.Encoding]::UTF8.GetBytes($v); [Convert]::ToBase64String([Security.Cryptography.ProtectedData]::Protect($b,$null,$scope))"
        if encrypt else
        "$b=[Convert]::FromBase64String($v); [Text.Encoding]::UTF8.GetString([Security.Cryptography.ProtectedData]::Unprotect($b,$null,$scope))"
    )
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
         "$ErrorActionPreference='Stop'; [void][Reflection.Assembly]::LoadWithPartialName('System.Security'); "
         f"$scope='{scope}'; $v=[Console]::In.ReadToEnd().Trim(); " + transform],
        input=value, text=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=20,
    )
    if proc.returncode or not proc.stdout.strip():
        raise ValueError("当前 Windows 用户无法读取或保存该凭据，请重新输入 Key。")
    return ("machine:" if encrypt else "") + proc.stdout.strip()
