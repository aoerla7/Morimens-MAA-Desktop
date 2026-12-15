# 忘却前夜maa小助手

Windows 桌面工具，支持 Steam 版、台服独立客户端和 MuMu 模拟器。小助手通过画面识别辅助选关、开启游戏内置 AUTO 和重复挑战。项目由玩家独立维护，与游戏官方无隶属关系。

[下载正式版](https://github.com/aoerla7/Morimens-MAA-Desktop/releases/latest) · [提交反馈](https://github.com/aoerla7/Morimens-MAA-Desktop/issues/new/choose) · [更新记录](CHANGELOG.md) · [使用须知](DISCLAIMER.md) · [第三方组件](THIRD_PARTY.md)

## 第一次使用

1. 下载 **Morimens-MAA-Desktop-20261215-04.zip**，完整解压到你管理的可写目录。保留同目录的 activities 和 models。首次使用无需另装资源包。请先看程序旁的[使用说明](使用说明.txt)。
2. 打开「忘却前夜maa小助手.exe」，核对来源后按提示授予权限。阅读使用须知，可关闭启动时检查更新。
3. 在「任务设置」中选择客户端版本。Steam 版和台服版使用 1280×720 或 1920×1080 窗口，MuMu 使用 1920×1080。常规模式先手动选关到编队页，自定义模式在助手里选择活动及关卡。
4. 核对关卡、难度、体力和次数，首次只跑一局并观察全过程。客户端后台运行时保持游戏最小化，打开查看时助手会暂停点击。

自动化可能违反游戏规则，存在账号受限、误点和消耗资源的风险。活动名单由资源包维护，实际开放时间以游戏内为准。高分辨率和多屏环境尚未充分验证。请勿同时运行多个版本。

## 游戏更新与资源回退

Steam 游戏弹出已适配的更新提示时，小助手会复核后点击「确定」，等待游戏退出、启动并进入大学，合计最多 10 分钟。请保持 Steam 登录。自定义模式会重新核对目标，常规模式需手动选好编队再开始。重复提示或无法确认上一局结果时会停止并留图。

小助手的识别资源与游戏更新相互独立。资源窗口显示内置或已安装版本，线上版本相同时无需再装。

在「资源」中检查并安装更新，随后重启助手。也可以直接导入发布页的 stable- 开头的资源 ZIP，无需解压。结束任务后才能切换或回退资源。升级程序请下载完整程序包，保留自己的配置和日志。反馈问题前请遮挡账号、昵称和本机路径。

## 从源码运行

使用 Windows x64、Python 3.14（含 Tk）及简体中文 OCR。下载同版本程序包和签名资源包，按发布页 SHA-256 校验。将程序包内的 models 复制到项目根目录，从资源包取出 templates_mumu 和 templates_steam 两个目录放到根目录。不要覆盖源码中的活动配置。打开 PowerShell 执行下列命令。

~~~powershell
.\tools\setup_env.ps1
.\.venv\Scripts\python.exe -X utf8 autofarm_gui.pyw --selftest
.\.venv\Scripts\python.exe -X utf8 autofarm_gui.pyw
~~~

构建使用 .venv 中的 PyInstaller 和 MorimensFarm.spec。将生成的 EXE 与 activities、models 放在一起。自有源码采用 [MIT](LICENSE)。游戏素材、Tk 图标、OCR 模型和依赖各自保留原有权利。资源签名私钥和实机回放样本不随源码分发。

## 问题反馈与功能建议

在小助手左侧「任务设置」下方，点击 GitHub 图标可打开本页，点击「问题反馈」可提交问题或建议。点击邮箱即可复制地址。

遇到问题时，可以先[查看已有反馈](https://github.com/aoerla7/Morimens-MAA-Desktop/issues)，也可以[报告问题或提出建议](https://github.com/aoerla7/Morimens-MAA-Desktop/issues/new/choose)。请写明使用的平台、分辨率和出错前的操作，方便复现。

反馈区对所有人可见。请遮挡截图和日志中的账号、昵称及本机路径。涉及隐私或素材授权的事项，请通过下方邮箱联系。

## 项目声明

本项目由玩家独立开发和维护，免费提供，与《忘却前夜》官方无隶属或合作关系。自动化操作可能违反游戏规则，也可能导致账号受限或意外消耗游戏资源。请在使用前阅读[完整项目声明与使用须知](DISCLAIMER.md)，自行评估风险。

联系邮箱　[2913375920@qq.com](mailto:2913375920@qq.com)
