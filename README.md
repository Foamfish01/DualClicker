# DualClicker · 双通道连点器

Windows 鼠标连点工具，作者 [Foamfish01](https://github.com/Foamfish01)。按住触发键开始，松开即停。两路可以同时运行，各自选择鼠标按键、触发键和速度。

**[下载 Windows 版 v1.1.0（EXE）](https://github.com/Foamfish01/DualClicker/releases/download/v1.1.0/DualClicker-v1.1.0.exe)**　·　[便携包与源码（ZIP）](https://github.com/Foamfish01/DualClicker/releases/download/v1.1.0/DualClicker-v1.1.0.zip)　·　[最新发布](https://github.com/Foamfish01/DualClicker/releases/latest)　·　[使用指南](docs/guide.md)　·　[更新日志](CHANGELOG.md)

双击下载的 EXE 即可运行，无需安装 Python。使用 ZIP 时，先解压，再打开其中的 `连点器.exe`。

<p align="center">
  <img src="docs/images/dualclicker.png" width="720" alt="双通道连点器主界面。通道一用 F6 触发左键平滑随机连点，通道二用 F7 触发右键固定速度连点">
</p>

## 第一次使用

以图中的左键连点为例。**F6、F7、F8 是演示绑定**，首次使用请自行选键。

1. 在「通道一」选择「左键」，点击「触发键」旁的「点击绑定」，按下 `F6` 或鼠标侧键。
2. 把「速度范围」设为 `8` 到 `12`，保留「平滑随机」。CPS 表示每秒点击次数。
3. 点击「启用双通道」，将指针移到目标位置。按住 `F6` 开始，松开停止。只用一路时，另一路留空即可。

需要两路时，给「通道二」绑定另一个键。图中按住 `F7` 会以固定 6 CPS 点击右键，按一下 `F8` 可切换总开关。

| 想做什么 | 操作 |
| --- | --- |
| 立即停下两路 | 按 `Esc` 或点击「全部停止」。松开触发键后可重新按下 |
| 暂时不响应触发键 | 点击「停用双通道」，或按一次已绑定的总开关键 |
| 保持后台运行 | 点右上角关闭按钮，程序会收进系统托盘 |
| 完全退出 | 右键托盘图标，选择「退出程序」 |

## 速度和悬浮窗

点击各通道「速度范围」右侧的菜单，可在**平滑随机**和**均匀随机**之间切换。前者让相邻点击的速度平缓变化，后者每次独立抽取速度。把上下限设为相同数值即可**固定速度**。

<p align="center">
  <img src="docs/images/hud.png" width="400" alt="运行中的 HUD 显示左键 10.6 CPS 和右键 6.0 CPS">
</p>

打开 **HUD**，即可在其他窗口上方查看两路输出按键和近期速度。点「编辑」后拖动浮窗，拖动左右下角缩放。双击 HUD 或点「完成」锁定，鼠标即可穿透。截图使用模拟输出，数字演示程序的计时读数。

## 从 v1.0.0 升级

先从系统托盘退出旧版。将新版 EXE 放进原目录，保留 `configs.json` 和 `last_session.json`。启动后确认按键与速度，再点击「启用双通道」。旧配置默认使用平滑随机，想沿用原来的节奏可逐路选择「均匀随机」。

[配置迁移、按键冲突与常见问题](docs/guide.md) · [版本变化](CHANGELOG.md)

## 从源码运行

在 Windows 和 Python 3.12 环境中，进入项目目录执行以下命令。

```powershell
python -m pip install -r requirements.txt
python auto_clicker.py
```

运行自动化测试时使用模拟输出和临时配置。构建单文件 EXE 和 ZIP 需要额外安装 PyInstaller 与 Pillow。

```powershell
python -m unittest discover -s tests -v
python -m pip install pyinstaller pillow
python build_release.py
```

构建产物位于 `dist` 目录。分发包不含本机个人配置。
