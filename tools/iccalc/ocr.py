"""Windows built-in OCR (Windows.Media.Ocr) through Windows PowerShell 5.1; nothing to install.

Used only as a digit anchor for page images the host model transcribes: `extract --verify` checks
every number in the transcript against this text. Chinese Windows ships the zh-CN / zh-TW OCR
languages; other systems report `OcrUnavailable` and the caller carries on without OCR.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, cast

# ASCII only: Windows PowerShell 5.1 decodes scripts with the legacy code page. Paths travel in
# environment variables and the result is written as UTF-8 JSON, so console encoding never matters.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, [Type]$type) {
  $task = $asTask.MakeGenericMethod($type).Invoke($null, @($op))
  $task.Wait(-1) | Out-Null
  $task.Result
}
$engine = $null
foreach ($tag in @('zh-Hans-CN', 'zh-Hant-TW')) {
  $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language $tag))
  if ($null -ne $engine) { break }
}
if ($null -eq $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
$results = @()
if ($null -ne $engine) {
  foreach ($path in ($env:IC_OCR_FILES -split '\|')) {
    $entry = @{ file = $path; lines = @(); error = $null }
    try {
      $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
      $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
      try {
        $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
        $max = [Windows.Media.Ocr.OcrEngine]::MaxImageDimension
        if ($decoder.PixelWidth -gt $max -or $decoder.PixelHeight -gt $max) {
          $entry.error = 'too_large'
        } else {
          $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
          $ocr = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
          $entry.lines = @($ocr.Lines | ForEach-Object { $_.Text })
        }
      } finally { $stream.Dispose() }
    } catch { $entry.error = $_.Exception.GetType().Name }
    $results += $entry
  }
}
$language = $null
if ($null -ne $engine) { $language = $engine.RecognizerLanguage.LanguageTag }
$json = ConvertTo-Json -InputObject @{ language = $language; results = @($results) } -Depth 4 -Compress
[IO.File]::WriteAllText($env:IC_OCR_OUT, $json, (New-Object Text.UTF8Encoding $false))
"""

# Windows OCR separates every CJK character with a space; rejoin them.
_CJK_GAP = re.compile(r"(?<=[　-鿿＀-￯]) (?=[　-鿿＀-￯])")
_BASE_TIMEOUT = 60
_PER_IMAGE_TIMEOUT = 5


class OcrUnavailable(Exception):
    """OCR cannot run on this machine; the message is shown to the user as the reason."""


def _powershell() -> str | None:
    # The system copy first: `shutil.which` on Windows also searches the current directory.
    root = os.environ.get("SystemRoot")
    if root:
        candidate = (
            Path(root) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        )
        if candidate.is_file():
            return str(candidate)
    return shutil.which("powershell.exe")


def recognize(images: list[Path], scratch: Path) -> tuple[str, dict[Path, str]]:
    """Return (language tag, text per image). Images that failed are left out of the mapping.

    `scratch` is a directory for the intermediate JSON; it is removed before returning.
    """
    if sys.platform != "win32":
        raise OcrUnavailable("OCR 仅支持 Windows")
    exe = _powershell()
    if exe is None:
        raise OcrUnavailable("找不到 Windows PowerShell")
    if not images:
        return "", {}
    handle, out_name = tempfile.mkstemp(prefix="ocr-", suffix=".json", dir=scratch)
    os.close(handle)
    out_path = Path(out_name)
    env = dict(
        os.environ,
        IC_OCR_FILES="|".join(str(path) for path in images),
        IC_OCR_OUT=str(out_path),
    )
    command = base64.b64encode(_SCRIPT.encode("utf-16-le")).decode("ascii")
    try:
        try:
            subprocess.run(
                [exe, "-NoProfile", "-NonInteractive", "-EncodedCommand", command],
                env=env,
                capture_output=True,
                check=False,
                timeout=_BASE_TIMEOUT + _PER_IMAGE_TIMEOUT * len(images),
            )
        except subprocess.TimeoutExpired as error:
            raise OcrUnavailable("OCR 超时") from error
        except OSError as error:
            raise OcrUnavailable(
                f"无法启动 PowerShell：{type(error).__name__}"
            ) from error
        try:
            raw = out_path.read_text(encoding="utf-8")
            payload = json.loads(raw) if raw.strip() else None
        except (OSError, ValueError) as error:
            raise OcrUnavailable("OCR 没有返回结果") from error
    finally:
        out_path.unlink(missing_ok=True)
    if not isinstance(payload, dict):
        raise OcrUnavailable("OCR 没有返回结果（系统可能禁用了 PowerShell 扩展）")
    data = cast(dict[str, Any], payload)
    language = data.get("language")
    if not isinstance(language, str) or not language:
        raise OcrUnavailable(
            "系统没有安装 OCR 语言包（设置 → 语言 → 中文 → 可选功能：光学字符识别）"
        )
    by_name = {str(path): path for path in images}
    texts: dict[Path, str] = {}
    results = data.get("results")
    for item in cast(list[Any], results) if isinstance(results, list) else []:
        if not isinstance(item, dict):
            continue
        entry = cast(dict[str, Any], item)
        path = by_name.get(str(entry.get("file")))
        lines = entry.get("lines")
        if path is None or entry.get("error") or not isinstance(lines, list):
            continue
        texts[path] = "\n".join(
            _CJK_GAP.sub("", str(line)) for line in cast(list[Any], lines)
        )
    return language, texts
