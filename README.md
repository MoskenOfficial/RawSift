# 重要申明
本项目为免费开源项目，仅供学习、个人使用。

禁止未经许可单独打包、分发、二次售卖。

作者：MoskenOfficial

项目地址：https://github.com/MoskenOfficial/RawSift


# RawSift

这是一款轻量级 Windows 桌面图片查看器，面向摄影图片的查看、筛选与 RAW/JPEG 对比。它不生成转换后的中间图片，图像在内存中以 RGB 数组显示。Fujifilm RAF 保留专用解码路径；DNG 及其他 RAW 通过 rawpy 调用 LibRaw；HEIC/HEIF 通过 pillow-heif 解码；JPEG、PNG、TIFF、BMP、WebP、GIF 由 Qt 图片读取器加载。

## 技术栈

- Python
- PySide6：桌面界面
- rawpy / LibRaw：RAW 与 DNG 解码和去马赛克
- pillow-heif：HEIC / HEIF 解码
- NumPy：图像像素数据

## 启动

需要 Windows 10/11 与 Python 3.11（当前验证环境为 64 位 Python 3.11）。在仓库根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

也可以直接使用虚拟环境解释器运行入口文件（请在仓库根目录执行，路径按你的实际仓库位置调整）：

```powershell
.\.venv\Scripts\python.exe main.py
```

## 支持格式和主要功能

RAW：RAF、DNG、CR2、CR3、NEF、ARW、RW2。

普通图片：JPEG、HEIC、HEIF、PNG、TIFF、BMP、WebP、GIF。

- 更专业的 Fujifilm RAF 解码路径。RawSift 的 Fujifilm RAF 解码通过 rawpy 调用 LibRaw 完成，打开 RAF 时先显示相机内嵌 JPEG 预览，同时在后台完成完整 RAW 解码，PPG 在 X-Trans RAF 上比 LibRaw 默认去马赛克快约 25–30%，实际支持的机型取决于随 rawpy 提供的 LibRaw 版本。

- 连拍序列折叠。按拍摄时间自动聚类，相邻两张间隔不超过 0.5 秒的连拍 RAW 或 JPEG 会折叠成一个堆栈。左右键或顶栏翻页时，一个堆栈只算一张。在缩略图面板中可以展开堆栈，查看并选择其中的单张图片。

- RAW/JPEG 一键切换。同一目录存在同名 RAW/JPEG 配对文件时，顶栏提供 RAW 和 JPG 切换按钮，也可按 J 一键切换。放大后切换会保持当前视口位置和画面相对位置。

- RAW/JPEG 并排比较。可将配对 RAW 与 JPEG 放入同一比较工作区并排显示。顶栏基于 EXIF 标注曝光补偿 EV 与白平衡是否一致或模式变化。悬停可查看两边的快门、光圈、ISO、曝光补偿与白平衡信息。支持同步缩放、直方图和图像信息卡片。

- 清晰度快速标记。在缩略图网格中计算拉普拉斯方差清晰度评分，自动标出可能清晰度较低的拍摄原片，并支持按阈值隐藏低分图。RAW 和 DNG 复用内嵌 JPEG 预览评分，界面标注仅供参考。

- 部分键盘操作。当前已支持左右方向键翻页、Ctrl+O 打开、J 切换 RAW/JPEG、F11 沉浸预览、Delete 删除、Esc 退出并排比较。完整键盘操作仍在完善中。

- 多图并排网格。除 RAW/JPEG 配对并排比较外，提供最多 6 张图片的并排网格。主页内嵌紧凑网格，独立窗口显示大图网格。可拖入累加图片，悬浮查看文件名与可用拍摄参数，并从当前网格移除图片。

- 相机、镜头与曝光参数。底栏显示相机、镜头、ISO、快门、光圈、焦距。带同名配对 RAW 的 JPEG 会继承同源 RAW 的相机、镜头与曝光信息。RAF 机型从文件头部识别，其他 RAW 格式的机型字段受 rawpy 公共接口限制。

RAW 状态栏会显示文件格式和 LibRaw 输出色彩空间。RAW 像素以 sRGB 解码，普通图片保留其图片读取器的颜色解释；两者都只在内存中显示。

## 版本

版本号唯一来源为 `app/__init__.py` 中的 `__version__`（当前为 `1.0.1`）。窗口标题、`main.py --version` 与 `build.spec` 构建元数据均引用该值，`CHANGELOG.md` 记录对应版本变化。

## 测试

当前包含最小 smoke 测试 `tests/test_smoke.py`，检查 `app.__version__`、主要模块导入以及 `QApplication` + `MainWindow(compact_home=True)` 的创建与退出。旧 DPI 渲染一致性测试已移除（原因见 `CHANGELOG.md`），当前 smoke 测试不包含 DPI 像素级断言。

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

也可以先运行静态编译检查：

```powershell
.\.venv\Scripts\python.exe -m compileall -q app core models workers tests main.py install_association.py tools
```

GitHub Actions 配置位于 `.github/workflows/ci.yml`。

## 许可证

本项目源码采用 MIT License，见 [LICENSE](LICENSE)。当前仅提供源代码，暂无官方预编译二进制；仓库中的构建说明仅供自行构建参考。第三方依赖许可证与待确认项见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [LICENSES/README.md](LICENSES/README.md)。

## Windows 桌面打包

打包为不弹出终端的 Windows onedir 应用（首次启动快，不需要解包单文件包）。当前仅提供源代码，暂无官方预编译二进制；以下命令仅供自行构建参考。打包前请先按「启动」一节创建 `.venv` 并安装 `requirements.txt`。自行分发二进制时，请遵守各依赖对应的开源许可。

1. 准备 Windows 图标文件 `app_icon.ico`，放在项目根目录。建议包含 16、32、48、256 像素图像。
2. 安装仅用于构建和快捷方式的依赖（请先完成运行依赖安装）：

   ```powershell
   .\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
   ```

3. 在 Windows 上运行 `build.bat`。输出程序位于 `dist\RawSift\RawSift.exe`。
4. 注册当前 Windows 用户的 RAW/图片“打开方式”选项并创建桌面快捷方式：

   ```powershell
   .\.venv\Scripts\python.exe install_association.py --exe .\dist\RawSift\RawSift.exe --shortcut
   ```

   脚本会把 RawSift 加入各图片扩展名的“打开方式”，并把快捷方式指向当前构建。Windows 10/11 的默认应用记录（UserChoice）由系统哈希保护，程序无法直接改写：若 .jpg/.png 等已被 Microsoft 照片等应用占用，请到“设置 → 应用 → 默认应用 → 按文件类型选择默认应用”中改为 RawSift，或右键文件 →“打开方式”→“始终使用此应用”；也可以运行 `install_association.py --exe .\dist\RawSift\RawSift.exe --open-defaults` 直接打开对应设置页。

快捷方式与任务栏使用同一个打包程序图标 `app_icon.ico`。也可以把任一支持的文件路径作为命令行参数打开（同时传入一对 RAW 与同名 JPEG 时直接进入并排比较）：

```powershell
.\dist\RawSift\RawSift.exe "C:\Photos\sample.RAF"
```

卸载当前用户的“打开方式”注册：

```powershell
.\.venv\Scripts\python.exe install_association.py --uninstall
```

LibRaw 对 RAW 文件和相机型号的支持取决于随 rawpy 提供的 LibRaw 版本；CR3 或较新的相机型号可能需要更新版本。AppUserModelID 在程序启动时设置，用于任务栏分组；注册表脚本负责“打开方式”和快捷方式。PyInstaller 构建配置会收集 rawpy 包内的 LibRaw 相关 DLL。PyInstaller 和 pywin32 是构建/安装辅助依赖，不会加入应用的 RAW 解码运行热路径。
