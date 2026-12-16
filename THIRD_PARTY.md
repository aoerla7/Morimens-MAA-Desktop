# 第三方组件与许可

正式版自有源码使用 MIT 许可。程序图标来自 Python 随附的 Tk 8.6，见 licenses/Tk.txt。下列组件由各自权利人提供，适用各自的许可。组件许可优先适用于相应部分，使用须知不限制这些许可赋予的权利。

## MaaFramework

程序使用 MaaXYZ 的 [MaaFramework 5.10.0](https://github.com/MaaXYZ/MaaFramework/tree/v5.10.0) 框架和 [MaaFw 5.10.0 Windows 发行包](https://pypi.org/project/MaaFw/5.10.0/)。原始框架与 Python 绑定的对应源码可从[该版本源码归档](https://github.com/MaaXYZ/MaaFramework/archive/refs/tags/v5.10.0.zip)取得。许可为 GNU LGPL v3，随附 licenses/MaaFramework-LGPL.md 与 licenses/GPL-3.0.txt。

允许为调试修改后的库而进行必要的逆向工程。默认使用程序随附的框架，可在 EXE 同目录创建 MaaRuntime 目录，放入自行构建、接口兼容且可信的完整 Windows x64 MaaFw 包，保留 MaaRuntime/maa/__init__.py 和 MaaRuntime/maa/bin/MaaFramework.dll 等对应目录结构，重启后加载。移出 MaaRuntime 可恢复默认库。此目录用于本机自行替换库，不由在线更新写入。工具以管理员权限运行，请勿加载不可信的组件。

## OCR 识别资料

det.onnx、rec.onnx 与 keys.txt 取自 [sut114514/MorimensMAA 的固定版本](https://github.com/sut114514/MorimensMAA/tree/1d887f3ca5e3398c569f4e97f41210892bb2a9a1/resource/base/model/ocr)，未修改。该项目按文件历史区分 MIT 与 Apache-2.0，请见 licenses/MorimensMAA-LICENSE.txt 和相应许可文本。第三方素材保留原有权利。另附 [MaaCommonAssets](https://github.com/MaaXYZ/MaaCommonAssets) 的许可说明。

## 其他组件

Python、Tcl/Tk、OpenCV、NumPy、keyboard、psutil、cryptography、CFFI、pycparser、StrEnum 等各自的许可与版权信息见 licenses 目录。使用 [PyInstaller](https://pyinstaller.org/) 打包。游戏界面识别图片及游戏标识的权利归相应权利人所有。

## GitHub 图标

项目主页入口使用 GitHub 提供的[浅色界面图标](https://github.githubassets.com/favicons/favicon.png)和[深色界面图标](https://github.githubassets.com/favicons/favicon-dark.png)。GitHub 标识归 GitHub 所有，用于指示项目链接。
