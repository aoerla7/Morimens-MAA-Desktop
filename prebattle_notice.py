import base64
import os
import subprocess
import cv2
import numpy as np

_OCR = r"""$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.InMemoryRandomAccessStream,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Globalization.Language,Windows.Foundation,ContentType=WindowsRuntime]
$asTask=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'} | Select-Object -First 1
function Wait-WinRtResult($op,$t){$asTask.MakeGenericMethod($t).Invoke($null,@($op)).GetAwaiter().GetResult()}
$stream=[Windows.Storage.Streams.InMemoryRandomAccessStream]::new()
$out=[System.IO.WindowsRuntimeStreamExtensions]::AsStreamForWrite($stream)
$data=[Convert]::FromBase64String([Console]::ReadLine())
$out.Write($data,0,$data.Length)
$out.Flush()
$stream.Seek(0)
$decoder=Wait-WinRtResult ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp=Wait-WinRtResult ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('zh-Hans-CN'))
$result=Wait-WinRtResult ($engine.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
[Console]::OutputEncoding=[Text.Encoding]::UTF8
[Console]::WriteLine($result.Text)"""


def read_notice(view):
    """用本机 Windows 中文 OCR 读取提示，不传输截图。无中文组件时交给用户。"""
    panel = view[250:695, 308:1610]
    data = base64.b64encode(cv2.imencode(".png", panel)[1])
    shell = os.path.join(os.environ["SystemRoot"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    try:
        result = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", _OCR],
                                input=data + b"\n", capture_output=True, timeout=9,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode:
        return ""
    return "".join(result.stdout.decode("utf-8", "replace").split())

def notice_mask(view):
    gray = cv2.cvtColor(view[250:695, 308:1610], cv2.COLOR_BGR2GRAY)
    return gray > 145


def same_notice(a, b):
    if a is None or b is None:
        return False
    return np.count_nonzero(a ^ b) <= max(20, np.count_nonzero(a | b) * .035)


def classify(text):
    # 「无法重复生效」里的“复生”是“重复生效”的一部分，不是复活提示。
    text = text.replace("重复生效", "")
    if any(word in text for word in (
            "购买", "买入", "支付", "消耗", "补充", "兑换", "充值", "恢复", "体力",
            "复活", "复生", "重生", "重试", "救援", "花费", "使用", "不足", "货币",
            "结晶", "钻石", "付费", "补给", "消費", "購買", "體力", "復活")):
        return "blocked"
    if any(word in text for word in ("仍要进行调查", "是否继续调查", "是否仍要调查", "是否进行调查",
                                     "是否继续进行调查", "是否仍要进入战斗", "是否继续战斗", "是否仍要出战")):
        return "ordinary"
    return "unknown"
