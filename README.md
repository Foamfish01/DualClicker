# 双通道连点器 by Foamfish01

> 下载：[Releases](https://github.com/Foamfish01/DualClicker/releases/latest) 里的 `DualClicker-v1.0.0.exe`（即 `连点器.exe`），双击即用，无需安装 Python。

- 每路选择点击键（左/右/中键）、填写 CPS 范围，点「点击绑定触发键」后按下鼠标侧键或键盘键（Esc 取消）。
- 点「启用双通道」后按住触发键开始、松开停止；Esc 紧急停止全部。
- 可绑定总开关键，按一下切换全局启用/停用；触发键之间及与总开关键不可重复。
- 「保存当前设置」后可命名载入/删除；窗口大小、HUD 位置随配置记忆。
- 「显示 HUD」看开关与双路 CPS；「编辑 HUD」可拖动、用左右下角折角缩放，完成后锁定并鼠标穿透。
- 关窗口即隐藏到托盘；托盘菜单可显示窗口或退出。
- 配置在 exe 同目录：`configs.json`（命名配置）、`last_session.json`（上次状态）。

## 源码运行

```bash
pip install pynput ttkbootstrap pillow pystray
python auto_clicker.py
```

打包单文件：`pyinstaller -F -w --name 连点器 auto_clicker.py`
