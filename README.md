# 大气激光雷达散射特性仿真

Windows 64 位桌面软件，包含雾、霾、降雨、分层大气、高空气溶胶和测风功能。

## 安装包使用

运行 `LidarSimSetup.exe`，选择可写的纯英文目录（例如 `D:\LidarSim`），安装完成后运行该目录内的 `LidarSim.exe`。
安装包携带 GUI／计算 Python 环境、Julia 运行时及项目依赖，无需另装 pixi 或 Julia。
首次安装会解包环境并预编译 Julia，耗时取决于设备性能；建议安装到新目录，避免旧运行数据混入。

默认结果为 2026-09-18 保存的 1550 nm、30 km、1 m 步长、`fast` 精度结果，含两种雾、四种霾、三档降雨及分层大气。
软件另附一份高空气溶胶功能默认缓存。历史记录初始为空，测风结果按需计算。

## 源码运行

开发环境需要 pixi，以及加入 PATH 或通过 `JULIA_EXE` 指定的 Julia。

```powershell
pixi run -e gui python -V
pixi run -e mie python -V
.\run_ui.ps1
```

`julia_depot/` 是 Julia 依赖目录，不包含解释器，不能作为仿真结果缓存清理。

## 数据与缓存

- `app/`、`src/`：界面及公共模块。
- `temp/lidar_1d/*.py`、`temp/lidar_1d/julia/`：正式计算入口。
- `temp/lidar_1d/data/Raindrop_Qback_Realistic.csv`：降雨计算输入，必须随安装包交付。
- `temp/lidar_1d/default_result/`：唯一主默认结果，含参数、摘要、曲线、图片和光学／Mueller 缓存。
- `temp/lidar_1d/cache_store/`：可重建的分层缓存与索引；初始不复制整套默认结果，也不声明不存在的精度种子。
- `temp/lidar_1d/outputs_high_altitude/cache/`：独立高空气溶胶默认缓存。
- `outputs_high_precision_latest/`、`run_history/`、`runtime_state/`、`wind_results/`：位于 `temp/lidar_1d/` 下的运行输出与状态；目录名不代表实际计算精度。

## 构建与验证

需要 Go、Inno Setup 6、GUI／MIE 环境中的 conda-pack，以及 `scripts/build_installer/dist/julia/` 或 `julia-win64.zip`。

```powershell
.\scripts\build_installer\build.ps1 -CleanBuild -AppVersion "1.2.0"
.\scripts\build_installer\verify_build.ps1 -TestInstall
```

`-CleanBuild` 重建 Python 环境包与可执行文件，保留 Julia 运行时和依赖；`-Repack` 还会重建 Julia depot，可能需要网络。
每次构建均重新收集结果与状态，默认历史为空，防止旧 `dist/` 数据进入新包。
安装包输出到 `scripts/build_installer/dist/LidarSimSetup.exe`。
