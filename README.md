<p align="center"><img src="assets/dualclicker.svg" width="72" alt="DualClicker"></p>

# DualClicker · 双通道连点器

Windows 双通道鼠标连点工具，作者 [Foamfish01](https://github.com/Foamfish01)。两路可分别设置点击键、触发键和速度。

**[下载 Windows 版 v1.1.0（EXE）](https://github.com/Foamfish01/DualClicker/releases/download/v1.1.0/DualClicker-v1.1.0.exe)**　·　[便携包与源码（ZIP）](https://github.com/Foamfish01/DualClicker/releases/download/v1.1.0/DualClicker-v1.1.0.zip)　·　[最新发布](https://github.com/Foamfish01/DualClicker/releases/latest)　·　[使用指南](docs/guide.md)　·　[更新日志](CHANGELOG.md)

双击正式版 EXE 即可运行，无需安装 Python。使用正式版 ZIP 时先解压，再打开 `连点器.exe`。

**以下截图和操作对应尚未发布的 `main` 开发预览。** 上方下载仍为 v1.1.0。体验按键切换、启动延时和定点点击，请[从源码运行](#从源码运行)或自行构建 `DualClicker.exe`。

<p align="center">
  <img src="docs/images/dualclicker.png" width="720" alt="DualClicker 主窗口，两路分别设置速度、点击键和触发键">
</p>

## 第一次使用

1. 点「绑定触发键」，按下一个键，例如 `F6`。通道一默认点击左键，另一路可以留空。
2. 把速度设为 8–12 CPS（每秒点击次数）。点「预演」查看 5 秒模拟时间轴，按 `Esc` 退出。预演不移动鼠标，也不发送点击。
3. 点红色的「热键已关闭」，按钮变绿并显示「热键已开启」。将鼠标移到目标位置，按住 `F6` 开始，松开停止。

| 想做什么 | 操作 |
| --- | --- |
| 按一次开始，再按停止 | 在「设置 → 连点任务 → 触发方式」切换。可另设启动延时、次数和时长 |
| 停下两路，保留待命 | 按 `Esc`，或在任务进行时点窗口顶部的「停止本次」。倒计时和轮间休息也可取消 |
| 禁用触发键 | 点绿色的「热键已开启」，按钮变红。也可点底栏的键盘图标，绑定开关快捷键 |
| 固定点击位置 | 在「连点任务」点「跟随鼠标」，手动选点。触发前将鼠标移入已选的前台窗口，开始点击后移开鼠标即停。[查看保护条件](docs/guide.md#定点点击) |

## 窗口与托盘

拖窄主窗口可按标签切换通道，拖矮时先显示两路速度和按键，再继续拖矮就进入迷你窗口。按 `Ctrl+M` 切换窗口大小，`Ctrl+,` 打开设置。最小化收至任务栏，有系统托盘时点关闭会收进托盘。单击或右键点击托盘图标可控制热键、停止本次任务或载入方案。主题、设置和退出在「…」菜单中。双击托盘图标可回到主窗口。

<p align="center">
  <img src="docs/images/dark.png" width="720" alt="深色主题下拖动通道二的速度上限，透明滑块折射下方轨道">
</p>
<p align="center">
  <img src="docs/images/tray-dark.png" width="310" alt="托盘快捷面板">
  <img src="docs/images/settings-dark.png" width="364" alt="外观与玻璃效果设置">
</p>

主窗、托盘和弹窗使用不透明底板。按钮按下时，触点附近会亮起，边缘轻微舒展，松手后回弹。透明控件只折射窗内内容。拖动速度滑块时，下面的轨道和刻度会随弧面弯折。两个滑块合拢时只显示一个固定速度，拉开即可分别调节上下限。绑定按键、打开设置或预演时，后面的窗口会逐渐模糊。按 `Esc` 回到上一层。可在「设置 → 外观」切换浅色、深色或跟随系统，调整玻璃效果，或开启减少动态效果和高对比实色背景。

<p align="center">
  <img src="docs/images/frost.png" width="762" alt="绑定触发键时，主窗口虚化，弹窗保持清晰">
</p>

<p align="center">
  <img src="docs/images/hud.png" width="246" alt="紧凑悬浮窗显示状态和两路近期输出速度">
</p>

悬浮窗默认采用 246 × 40 的紧凑布局。点「编辑」移动或缩放，双击悬浮窗或点「完成」恢复鼠标穿透。托盘面板可找回悬浮窗。

## 任务与方案

[设置首页](docs/images/settings.png) · [窄窗](docs/images/narrow.png) · [迷你窗口](docs/images/mini.png)

- 在「方案 → 更多 → 从模板新建」可添加一键双击或一键三击。

- 在「连点任务」选择各自触发、后按优先或交替点击。两路可共用合计上限。展开「更多节奏选项」可设置渐入和分轮休息。
- 在「应用保护」可限定目标程序。前台窗口或指针落点不符合条件时停止点击。
- 「方案」支持搜索、固定和导入导出。导出含绑定按键与任务，排除应用路径、定点坐标和使用记录。载入后需重新开启热键。

从旧版升级时，先从托盘退出旧版，备份 `configs.json` 和 `last_session.json`。预览版只读旧文件，新配置单独保存。

[升级与回退](docs/guide.md#升级与回退) · [更新日志](CHANGELOG.md) · [规划记录](docs/roadmap.md) · [离线交互规划](docs/roadmap.html)

## 从源码运行

在 Windows 和 Python 3.12 环境中，进入项目目录执行以下命令。

```powershell
python -m pip install -r requirements.txt
python auto_clicker.py
```

测试使用模拟输出和临时配置。运行依赖包含 NumPy 和 Pillow，分别用于计算折射和高斯模糊。构建单文件 EXE 和 ZIP 还需安装 PyInstaller。

```powershell
python -m unittest discover -s tests -v
python -m pip install pyinstaller
python build_release.py --preview
```

加 `--preview` 输出到 `dist/preview/`，直接运行 `python build_release.py` 输出到 `dist/`。产物为 `DualClicker.exe` 和 `DualClicker-portable.zip`，不含个人配置。
