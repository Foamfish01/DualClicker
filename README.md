<p align="center"><img src="assets/dualclicker.svg" width="72" alt="DualClicker"></p>

# DualClicker · 双通道连点器

Windows 鼠标连点工具，作者 [Foamfish01](https://github.com/Foamfish01)。两路独立设置点击键、触发键和速度，可同时运行。按住触发键开始，松开即停。

**[下载 Windows 版 v1.1.0（EXE）](https://github.com/Foamfish01/DualClicker/releases/download/v1.1.0/DualClicker-v1.1.0.exe)**　·　[便携包与源码（ZIP）](https://github.com/Foamfish01/DualClicker/releases/download/v1.1.0/DualClicker-v1.1.0.zip)　·　[最新发布](https://github.com/Foamfish01/DualClicker/releases/latest)　·　[使用指南](docs/guide.md)　·　[更新日志](CHANGELOG.md)

双击 EXE 即可运行，无需安装 Python。使用 ZIP 时先解压，再打开 `连点器.exe`。

**本文截图和操作对应 main 开发预览版。** 上方正式版下载仍为 v1.1.0。想体验新托盘、深色外观和节奏预演，请按下方步骤运行源码或构建 `DualClicker.exe`。

<p align="center">
  <img src="docs/images/dualclicker.png" width="720" alt="双通道连点器主窗口，两路独立调速，下方可打开方案、预演和悬浮窗">
</p>

## 第一次使用

1. 在「通道一」选择「左键」，点「点击绑定」后按下一个键，例如 `F6`。只用一路时，另一路可留空。
2. 将「速度」设为 8–12 CPS（每秒点击次数）。点「预演」看两路 5 秒的模拟节奏，预演不会发送点击。按 `Esc` 关闭预演。
3. 点「启用双通道」，把指针移到目标位置。按住刚绑定的键开始，松开停止。

第二路可绑定另一个键。点「方案」保存这组设置。总开关键按一下切换启用状态，通道触发键则需要按住。

| 想做什么 | 操作 |
| --- | --- |
| 停下两路，保留启用状态 | 按 `Esc` 或点「全部停止」。松开触发键后重新按下即可继续 |
| 暂时停用 | 在主窗口或托盘选「停用双通道」，也可按已绑定的总开关键 |
| 收起或退出 | 点关闭按钮收进系统托盘。单击或右键托盘图标打开面板，点「退出」完全关闭 |

## 托盘与外观

托盘面板可查看两路计数、启停任务、载入固定方案和切换主题。双击托盘图标回到完整主窗。`Ctrl+M` 可切换迷你窗口。主窗、设置、托盘和悬浮窗统一使用微软雅黑。

<p align="center">
  <img src="docs/images/dark.png" width="720" alt="深色主题下的 DualClicker 主窗口">
</p>
<p align="center">
  <img src="docs/images/tray-dark.png" width="310" alt="托盘快捷面板">
  <img src="docs/images/settings-dark.png" width="364" alt="外观与玻璃效果设置">
</p>

右上角进入「设置」，也可以按 `Ctrl+,`。浅色、深色和跟随系统均支持减少动态效果和高对比实色背景。画质选「均衡」可保留滑杆折射，减少面板绘制开销。

## 任务与方案

- 在「设置 → 任务」指定每次按住的次数、时长和分轮休息，也能设置两路的合计上限。交替点击时，通道一控制两路的触发、节奏和任务。
- 「预演」可重播同一段时间序列，或重新采样并对照固定、平滑两种节奏。预演不调用系统点击。
- 单个方案支持搜索、固定、复制、重命名和导入导出。导出不包含应用路径、屏幕信息与使用历史。
- 在「设置 → 应用」可限定目标程序。前台或指针落点不符合条件时停止，回到目标后需要重新按键。

## 速度和悬浮窗

点「速度」右侧的菜单，选择平滑随机、均匀随机或固定速度。切到固定速度时取区间中点。拖动滑杆两端调上下限，拖中间平移范围，拖动中按 `Esc` 取消。用 `Ctrl+Z` 和 `Ctrl+Y` 撤销、重做参数修改，历史最多保留 20 步。

<p align="center">
  <img src="docs/images/hud.png" width="400" alt="悬浮窗显示运行状态、两路点击键和近期速度">
</p>

打开「悬浮窗」查看近期输出速度。点「编辑」移动或缩放，双击悬浮窗或点「完成」恢复鼠标穿透。找不到时，右键托盘图标选「找回悬浮窗」。

## 从旧版升级

先从托盘退出旧版，备份并保留 `configs.json` 和 `last_session.json`。将新版 EXE 放进原目录，启动后核对按键与速度。预览版会只读导入上述旧文件，之后分别写入 `configs.v2.json` 和 `last_session.v2.json`。主题、悬浮窗布局与目标应用留在本机 `preferences.v2.json`。重复启动会唤回已有预览窗口，旧版需单独退出。

[配置迁移、按键冲突与常见问题](docs/guide.md) · [版本变化](CHANGELOG.md) · [规划记录](docs/roadmap.md) · [离线交互规划](docs/roadmap.html)

## 从源码运行

在 Windows 和 Python 3.12 环境中，进入项目目录执行以下命令。

```powershell
python -m pip install -r requirements.txt
python auto_clicker.py
```

测试使用模拟输出和临时配置。构建单文件 EXE 和 ZIP 还需要 PyInstaller 和 Pillow。

```powershell
python -m unittest discover -s tests -v
python -m pip install pyinstaller pillow
python build_release.py --preview
```

加 `--preview` 输出到 `dist/preview/`，直接运行 `python build_release.py` 输出到 `dist/`。产物为 `DualClicker.exe` 和 `DualClicker-portable.zip`，不含个人配置。
