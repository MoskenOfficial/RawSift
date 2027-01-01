# Changelog

## [1.0.1] - 2027-01-01

### 修复
- 修复 RAW / JPEG 并排比较窗口底部圆角描边缺失的问题。
- 修复并排比较顶栏曝光信息显示异常：改为直接显示 EXIF 曝光补偿（如 -1 EV），不再出现重复或误导的曝光差值。
- 修复单图查看器最大化 / 还原时画面分两步跳动的问题，切换改为一步到位。

### 优化
- 最大化 / 还原采用屏幕快照覆盖切换，过渡无中间帧，并重绘最大化与还原图标。
- 移除打开图片时的窗口放大动画，打开图片更干脆利落。
- 顶栏悬停提示改为逐项显示快门、光圈、ISO、曝光补偿与白平衡。

### 调整
- 主页窗口保持为独立启动器，从主页打开的单图及 RAW / JPEG 配对改为在独立查看器窗口中显示。
- 非 RAW / JPEG 文件（如 PNG、TIFF、WebP 等）隐藏顶栏的 RAW / JPG 互换按钮。
- 单图查看器窗口右上角在最小化与关闭之间新增最大化 / 还原按钮。
- 清理未使用的 EXIF 辅助函数与无用导入。

## [Unreleased]

## [1.0.0] - 2026-12-31

### Added
- RawSift Windows 桌面图片查看器源码版本：支持 RAW（RAF、DNG、CR2、CR3、NEF、ARW、RW2）与 JPEG、HEIC/HEIF、PNG、TIFF、BMP、WebP、GIF 查看。
- RAW / JPEG 配对并排比较、并排网格（最多 6 张）及独立并排网格窗口。
- 缩略图面板、连拍堆栈展开/折叠、收藏夹、图像信息卡、直方图、缩放/拖动与沉浸预览。
- 本地清晰度评分、EXIF 信息读取、Windows 打开方式注册与桌面快捷方式脚本、PyInstaller onedir 构建配置。
- 最小 smoke 测试（模块导入与 MainWindow 创建/退出）与 Windows GitHub Actions CI 配置。

### Changed
- 统一 RawSift 命名并清理发布仓库；保留 `QSettings("RAFViewer", "RAF Viewer")` 以兼容旧版收藏与窗口设置。
- 版本号统一来自 `app/__init__.py` 的 `__version__`（1.0.0），窗口标题、CLI `--version` 与 `build.spec` 引用同一来源。
- 依赖版本固定到已验证组合：PySide6 6.12.1、rawpy 0.28.0、numpy 2.4.6、pillow-heif 1.9.0；构建依赖 PyInstaller 6.22.3、pywin32 312。

### Removed
- 移除旧的 DPI 渲染一致性测试 `test_high_dpi_consistency`：该测试依赖已不在当前实现中的渲染接口，已不再适用；当前由 `tests/test_smoke.py` 提供基础导入与启动 smoke 检查，不宣称覆盖 DPI 像素级回归。

### Known limitations
- 仅支持 Windows 桌面环境；RAW 相机型号支持取决于随 rawpy 提供的 LibRaw 版本。
- v1.0.0 为源码发布，当前不提供官方预编译二进制，也不承诺二进制下载；第三方许可证审查（尤其 pillow-heif Windows wheel 捆绑 libx265 GPLv2 的分发策略）与二进制发布策略均待人工确认，详见 `THIRD_PARTY_NOTICES.md`。
