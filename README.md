# 照片工具箱（Photo Toolkit）

在 macOS Finder 或 Windows 资源管理器中右键 JPG/JPEG 照片或文件夹，即可统计拍摄焦距、移除 HDR 增益图或清除机身序列号。可以只处理选中的照片，也可以处理整个文件夹，并按需包含子文件夹。

## 清除后会影响画质吗？

**不会重新压缩 JPEG 主图。** 工具保留原有的主图压缩数据，因此分辨率和清晰度不变，也不会引入再次保存 JPEG 时可能产生的压缩损失。测试中，处理前后的主图压缩数据逐字节相同，抽样解码后的像素也完全一致。EXIF 和测试样本中已有的 ICC 色彩配置均保留。对于受支持的三图相机 JPG，内嵌预览图也会原样保留。

**清除 HDR 增益图会改变 HDR 屏幕上的高光。** 增益图记录了如何从标准动态范围（SDR）主图还原 HDR 亮度。原本按 SDR 显示时，画面应保持一致。在原本会使用增益图的 iPhone 或 HDR 显示器上，灯光、反光等亮部会回到主图的亮度。删除后无法只凭处理过的 JPG 恢复原始增益图。要同时保留这两种呈现，请在处理前开启「保留原图备份」。 [Apple 对 HDR 增益图显示的说明](https://developer.apple.com/videos/play/wwdc2024/10177/?time=1195)

**去除机身序列号不会重新压缩 JPG 主图，也会保留原来的 HDR 效果。** 在支持此操作的版本（1.4.0 起）中，工具只修改包含机身序列号的元数据。照片的分辨率、清晰度和色彩保持不变，HDR 增益图也会保留，因此在同一设备上仍能看到原有的 HDR 高光。测试样本的主图压缩数据和 HDR 增益图在处理前后逐字节一致。如果无法单独清除机身序列号，工具会跳过该照片并保留原图。

## 下载与安装

1.4.8 安装后的应用显示为「清除JPG HDR小工具」。

| 平台 | 1.4.8 安装包 |
| --- | --- |
| Mac · Apple 芯片（M 系列） | [下载 arm64 DMG](https://github.com/Kikuku10/photo-toolkit/releases/download/v1.4.8/ClearJPGHDR-1.4.8-arm64.dmg) |
| Mac · Intel 处理器 | [下载 x86_64 DMG](https://github.com/Kikuku10/photo-toolkit/releases/download/v1.4.8/ClearJPGHDR-1.4.8-x86_64.dmg) |
| Windows | [下载 x64 安装程序](https://github.com/Kikuku10/photo-toolkit/releases/download/v1.4.8/ClearJPGHDR-1.4.8-windows-x64-setup.exe) |

[1.4.8 发行说明](https://github.com/Kikuku10/photo-toolkit/releases/tag/v1.4.8) · [安装包 SHA-256 校验值](https://github.com/Kikuku10/photo-toolkit/releases/download/v1.4.8/SHA256SUMS.txt)

### Windows

运行安装程序，安装到当前账户。支持 Windows 10/11 x64 和可运行 x64 应用的 Windows 11 on Arm。Python、ExifTool 和 Perl 随安装包提供。从开始菜单打开「清除JPG HDR小工具」可以切换右键菜单、设置原图备份。卸载入口在 Windows「已安装的应用」中。

Windows 10 的操作在右键菜单内。Windows 11 普通安装后，入口在 **右键 → 显示更多选项**。设置窗口会显示当前菜单位置。系统已启用开发者模式，或部署方已为随附的菜单身份包提供 Windows 信任的签名时，可注册到 Windows 11 新版右键菜单。资源管理器可能先把多个操作归入带应用名的系统子菜单，此时「一级菜单」指打开该子菜单后直接看到的操作。[微软的 Windows 11 右键菜单说明](https://blogs.windows.com/blog/2021/07/19/extending-the-context-menu-and-share-dialog-in-windows-11/)

### macOS

1. 在「关于本机」查看芯片或处理器，下载上表对应的 DMG。最低系统版本为 macOS 13。
2. 打开 DMG，将「清除JPG HDR小工具」拖到旁边的「Applications」文件夹。Python、Perl 和 ExifTool 均随 App 安装。
3. 从「应用程序」启动小工具，点击「管理扩展…」启用 Finder 扩展，然后右键选择照片或文件夹。

Mac 1.4.3 加入了 Finder 工具栏按钮「JPG 照片工具」。如果工具栏中还没有这个按钮，在 Finder 的「显示 → 自定工具栏…」（View → Customize Toolbar…）中把它拖到工具栏。在 iCloud Drive 等右键菜单缺少照片工具的位置，也可以点它选择要执行的操作。

在 iCloud Drive 中，打开目标文件夹并点「JPG 照片工具」。选择文件夹分组中的操作，即使高亮了一张照片，仍会按当前打开的文件夹处理。首次使用时，macOS 可能询问是否允许小工具控制 Finder，以读取该窗口的文件夹或所选照片。授权后按提示在目标窗口再点一次即可。

如果未允许读取 Finder，或窗口没有可确定的文件夹，工具会打开文件选择器。工具栏中的操作跟随小工具的右键菜单开关。

本版使用本地签名，未经 Apple 公证。首次启动若被 Gatekeeper 拦截，可在核实下载来源后按 [Apple 的首次打开说明](https://support.apple.com/zh-cn/102445) 操作。

## 设置

双击「清除JPG HDR小工具」打开设置。备份开关下方的「画质说明」介绍主图和 HDR 高光在处理后会有哪些变化。

在「右键菜单管理」中可分别开关三项功能。关闭某项后，各个范围的菜单都会隐藏该功能。

| 设置 | 默认值 | 作用 |
| --- | --- | --- |
| 清除 JPG HDR 增益图 | 开 | 移除受支持的 HDR 增益图 |
| 统计焦距 | 开 | 读取实际拍摄焦距，默认按照片占比从高到低排列，占比相同时按焦距从短到长排列。没有有效焦距的照片单独计入跳过 |
| 去除机身序列号 | 开 | 移除可识别的机身序列号，保留镜头序列号 |
| 保留原图备份 | 关 | 开启后，只在即将处理照片时，在同一目录保存完整原图，如 `照片.jpg_original` |

备份关闭时直接修改原文件。备份开启时，如果已有同名备份或备份失败，会保留原图并报告失败。需要恢复时，可将备份复制到其他目录，再删去副本文件名末尾的 `_original`。

统计焦距只读取照片，同一张照片在一次选择中只计一次。统计优先读取 EXIF 实际焦距，缺失时读取 XMP 实际焦距。只有 35 mm 等效焦距的照片计入跳过。去除机身序列号和清除 HDR 共用备份设置，备份中保留原始信息。

### 选择处理范围（1.4.7 起）

在 Finder 工具栏点「JPG 照片工具」，再点对应分组下的操作。三个范围均支持统计焦距、移除 HDR 增益图和移除机身序列号。

| 范围 | 处理哪些 JPG/JPEG |
| --- | --- |
| 所选照片 | 仅处理高亮的照片，支持多选 |
| 仅当前文件夹 | 处理当前打开的文件夹内的照片 |
| 当前文件夹及子文件夹 | 同时处理当前层和所有下级文件夹内的照片 |

从 1.4.8 起，打开设置，在「一级菜单显示的范围」勾选常用范围。默认一级只显示「仅当前文件夹」，另两个范围收在菜单末尾的「更多操作」。可勾选多个范围。全部勾选时，所有适用的操作都直接显示。全部取消时，从「更多操作」进入。上方的三个功能开关在两级菜单中都生效。

右键照片时，文件夹操作以照片所在目录为起点。右键文件夹时，以所选目录为起点。照片和文件夹混选时，文件夹操作使用显式选中的目录。

递归处理会跳过目录链接。多个目录重叠时，同一张照片只处理一次。开启「保留原图备份」后，每张成功修改的照片旁都会保留原图，包括子文件夹中的照片。

从 1.4.2 起，焦距统计会自动推荐一至三支定焦。每行左侧显示该焦距下第一张有效照片的缩略图。拖动窗口边缘可调整宽高，较长的列表可在窗口内滚动。点击「实际焦距」「张数」或「占比」表头可排序，再点一次可反向排序。

在支持大图预览的版本中，单击缩略图即可从该焦距的第一张照片开始浏览。按 ← 或 →，或点「上一张」「下一张」翻页。同一焦距的照片排在一起，各焦距组跟随表格当前的排序。按 Esc 返回统计表。

推荐按同一画幅的实际焦距估算。在预设的常见定焦中，如果照片焦距与镜头焦距之比介于 1/1.2 和 1.2 之间，就算覆盖。工具比较单支、双支和三支组合。每增加一支，组合须额外覆盖至少两张照片，且新增张数须达到有效照片总数的 15%。覆盖张数相同时，优先选整体更接近原拍摄焦距的组合。每张照片只计入最接近的一支，缺失焦距的照片不进入分母。

去除机身序列号时，工具检查 EXIF、XMP 及可识别的相机厂商字段。若嵌入的缩略图另存有机身号，或无法在保留其他拍摄信息的同时清除，整张照片会跳过，结果窗口会说明原因。

从 1.3.1 起，每次右键清除结束后都会弹出一次结果，例如「成功 1 个，跳过 2 个，失败 0 个」。跳过时会说明原因，失败时会列出文件名和原因。对已清除的照片再次操作会计入跳过。

从 1.3.2 起，清除时会显示进度窗口。扫描所选文件或文件夹后，进度条按已处理项数和总数更新。成功、跳过和失败的项目都会计入进度，结束后自动切换到结果汇总。

支持 MPF 中明确标记为「主图＋增益图」的 JPEG，也支持已验证的「主图＋大预览图＋增益图」相机 JPEG。后一种只移除增益图及其声明，保留原有预览图，并更新多图索引。普通 JPEG、主图自身为 HDR、增益图未明确标记或多图结构无法安全识别时，工具会跳过该文件。

## 从源码构建

### Windows

在 Windows 上准备 Visual Studio C++ 桌面生成工具（x64 和 ARM64 目标）、Windows SDK、.NET Framework 4.x 编译器、Python 3 和 NSIS 3。将 `makensis` 加入 PATH，并在仓库根目录的 PowerShell 执行：

```powershell
.\windows\build.ps1 -OutputDirectory build-native
py -3 packaging/windows/build_windows.py --native-dir build-native --output build-windows-x64
```

生成的安装程序在 `build-windows-x64/`。Windows 版的照片处理测试可针对已安装的程序执行：

```powershell
$app = Join-Path $env:LOCALAPPDATA 'Programs\ClearJPGHDR'
$env:CLEAR_HDR_TEST_ENGINE = Join-Path $app 'clear_hdr.py'
& "$app\runtime\python.exe" -I -B -X utf8 -m unittest discover -s tests -v
```

### macOS

构建机需要 macOS、Xcode 或 Command Line Tools 和网络连接。打包脚本下载固定版本的工具、校验 SHA-256，并编译当前架构的 Perl。首次构建需要几分钟。

在项目根目录运行：

```sh
/usr/bin/python3 finder-menu/build_app.py --dmg build
```

App 和 DMG 都在 `build/`。重复构建时请指定新目录。可编辑的图标源文件在 [assets/AppIcon.svg](assets/AppIcon.svg)，修改后运行 `/usr/bin/python3 assets/build_icon.py` 重新生成 ICNS。

## 测试

```sh
/usr/bin/python3 packaging/verify_app.py "build/清除JPG HDR小工具.app"
```

测试通过 App 内的 Python 和 ExifTool 处理临时副本，检查主图、EXIF、ICC、文件属性、备份以及异常处理。测试图片来自 libavif，来源和许可见 [tests/fixtures](tests/fixtures/)。
