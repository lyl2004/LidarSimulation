# 大气激光雷达散射特性仿真

Windows 64 位桌面软件，包含雾、霾、降雨、分层大气、高空气溶胶和测风功能。

## 安装包使用

运行 `LidarSimSetup.exe`，选择可写的纯英文目录（例如 `D:\LidarSim`），安装完成后运行该目录内的 `LidarSim.exe`。
安装包携带 GUI／计算 Python 环境、Julia 运行时及项目依赖，无需另装 pixi 或 Julia。
首次安装会解包环境并预编译 Julia，耗时取决于设备性能；建议安装到新目录，避免旧运行数据混入。

默认结果为 2026-10-29 全量重建的 1550 nm、10 W、1 μs、30 km、1 m 步长、`fast` 精度结果，含两种雾、四种霾、三档降雨及分层大气。仅建立快速档的光学、Mueller 和 T-matrix 缓存，中、高档按需计算。
软件另附一份高空气溶胶功能默认缓存。历史记录初始为空，测风结果按需计算。

测风左侧只读显示当前仪器参数下、所选距离的信号光子率（cps，即光子/秒）；切换大气类型、距离或结果来源时同步更新。本振光子率留空时自动匹配，输入有限正数后覆盖自动匹配值，清空后恢复自动；修改后点击“计算测风”，重新生成直方图和频谱，无需重算大气。两项实际入射光子率仍在结果摘要及导出 JSON 中展示。
测量距离、信号光子率、本振光子率、bin 宽度和死时间五个数据框均提供简洁的物理意义悬停提示。本振输入框下以独立括号小字分别显示“建议本振区间”“匹配值”；仅发生接收光衰时显示第三行“接收光衰后信号”，未施加光衰或来源不可用时隐藏第三行。建议区间以当前接收条件下匹配值的 0.25～4 倍为基础，上限按探测器峰值负荷约束截断，并向下保留四位有效数字，便于直接按显示值输入。这是用于探索直方图变化的建议范围，不保证测风有效性或精度；区间不随手动本振值变化。手动值超过负荷上限时明确拒算，不会自动改写输入；无可用匹配值时显示原因提示。
仪器参数改为内部固定值：波长 1550 nm、脉冲峰值功率 10 W、脉宽 1 μs、接收半径 0.05 m、光学效率 80%，重算及历史结果切换后继续使用这些内部参数；测风设定径向速度固定为 10 m/s。右侧保留回波 SNR、双通道事件时间差直方图和 FFT 频谱，移除功率图、风速数值、设定速度及误差文字；内部风速计算和导出 JSON 保留。本振输入框和大气类型框共用 14 px 普通字体，占位文字继承同样字体。
旧缓存、历史、测风结果和运行状态已清理，当前默认结果直接采用上述仪器参数。后续读取不同仪器参数的历史结果用于测风时，仍按来源仪器元数据与当前固定参数的系统常数比例换算回波功率，同时修正接收门时长及直接探测回波 SNR，保持背景功率不变；来源文件不改写，导出 JSON 记录原始仪器、实际采用仪器及功率缩放比例。接收光衰是否启用由具体场景、距离及探测器负荷决定。
测风统一采用 MATLAB 修正版接收链路；旧的原始 MATLAB 固定光子率对照路径已移除。界面时间输入为 `bin宽度 (ps)`，默认 500 ps；保存与计算仍使用 `dt_ns=0.5`，内部按 `dt_ns × 1e-9` 秒计算，旧设置无需迁移。
测风启动前使用所选来源的回波 SNR 曲线预判：沿用光学摘要中的线性 SNR ≥ 3（`20 log10(3) ≈ 9.54 dB`），以最远达标距离 bin 为动态上限，同时要求所选距离 bin 达标，因此分层场景上限以内的低 SNR 区间也会拒算。功率和 SNR 取同一最近距离 bin，上限精度受来源距离步长限制。
这是基于直接探测回波 SNR 的工程筛选标准，不是经测风精度标定的物理极限；通过预判仍须通过测风频谱判据。SNR 缺失或非有限时不据此拒算，信号功率为零时直接拒算。被拒算时顶部显示原因、回波 SNR 和可测距离上限，仅显示来源信号光子率；隐藏双通道事件直方图、FFT 频谱和本振光子率，不展示空白图。来源曲线和仪器参数变化后按新来源重判，旧版本测风结果自动标记过期。
本振受峰值原生触发率乘恢复时间的负荷上限约束（默认 8.0，按当前仿真模型做的偏激进标定值），恢复时间覆盖概率链、事件链死时间和采样间隔，并保留 5% 本振余量。
当本振限幅仍无法容纳近距离回波时，后台自动在回波与本振混合前施加接收支路光衰；安全负荷下透过率为 1，不改变远距离结果。光衰只作用于信号和同路径背景，暗计数不变。
光衰目标为匹配本振后峰值负荷 6.4（上限的 80%），理想衰减器默认最大范围 80 dB；这些新增控制参数仅在后台配置，诊断数据保存在导出 JSON 中。若超过光衰能力或暗计数自身过高，仍报告无有效风速。
结果界面不再显示光衰分贝值；接收光衰算法与 JSON 诊断保留。
当前概率 FFT 与事件直方图仍是独立链路，该控制不构成真实 SPAD 测风精度保证，也不保证后脉冲总负荷上限。
当前标定在默认背景功率 1e-12 W 下可覆盖常用中远距离场景，近距离强回波由接收光衰减后再匹配本振。该值不是实测 SPAD 安全上限，换用真实器件参数后需要重新标定。

2026-09-21 标定：初扫上限 0.25～128，10～16 附近开始出现严重错峰，选取 8 并加入余量保护。独立细扫 288 组中有效 240 组，最大误差 0.61 m/s，其余因余量不足拒绝；十类场景 × 500/1000/3000 m × -20/0/20 m/s × 两个独立种子的 180 组完整仿真中，有效 96 组（最大误差 0.005 m/s），54 组负荷/余量不足、30 组谱峰在搜索边界，未发现有效结果误差超过 1 m/s。
标定只使用仿真真值评分，不将真值用于运行时本振控制；结果反映当前概率 FFT 模型，不能解释为实际器件精度。复核脚本为 `scripts/calibrate_wind_load.py`（`--fine` 为边界扫描，`--verify` 为完整场景验证，`--output` 指定 JSON 报告）；本次报告保存于 `temp/wind_load_calibration*.json`。

## 源码运行

开发环境需要 pixi，以及加入 PATH 或通过 `JULIA_EXE` 指定的 Julia。

```powershell
pixi run -e gui python -V
pixi run -e mie python -V
.\run_ui.ps1
```

`julia_depot/` 是 Julia 依赖目录，不包含解释器，不能作为仿真结果缓存清理。

## Linux Docker Web 部署

Docker 版本以 Linux Web 服务为目标，不启动桌面窗口。主机安装 Docker Engine 和 Docker Compose 后，在项目根目录执行：

```bash
docker compose build
docker compose up -d
```

浏览器访问 `http://主机地址:8000/`。可通过 `LIDAR_PORT=9000 docker compose up -d` 修改主机端口；`JULIA_NUM_THREADS`、`NUMBA_NUM_THREADS` 和 `OMP_NUM_THREADS` 用于限制计算线程。

Compose 启动两个服务：`ui` 提供 NiceGUI 前端，`iitm` 提供 Julia T-matrix HTTP 计算服务。两者共享名为 `lidar-data` 的 Docker volume，保存默认结果初始化副本、缓存、历史记录、输出和日志；删除容器不会删除该 volume。

UI 镜像同时携带完整的 `temp/lidar_1d` 重算脚本、Julia 项目和预编译依赖，因此网页中的重算按钮可用。重算产生的历史记录、缓存和当前结果写入 `lidar-data`；Julia 依赖随 UI 镜像交付，不依赖第二个数据 volume。

UI 容器以 `/opt/venv/bin/python` 启动，测风和重算子进程共用该环境。启动自检与容器健康检查会验证 NumPy；更新镜像后可用 `docker compose exec ui /opt/venv/bin/python -c "import numpy, matplotlib; print(numpy.__version__, matplotlib.__version__)"` 检查计算依赖，再分别执行一次光学重算和测风计算。

构建镜像时会执行 Julia 依赖实例化和预编译，因此首次构建可能较长；运行容器时直接使用镜像内依赖。生产环境应固定镜像 tag，并在升级前备份 `lidar-data` volume。

### 单镜像、单容器交付

上面的默认 `compose.yaml` 保留 UI 与 IITM 两个服务，适合开发和服务拆分部署。需要交付一个 Docker 镜像文件时，使用 `docker/Dockerfile.all-in-one`：它把 NiceGUI、Mie 计算、Julia IITM HTTP 服务和两套 Julia 依赖都放入同一个镜像，容器内由入口脚本管理两个进程。

```bash
# 构建单镜像
docker build -f docker/Dockerfile.all-in-one -t lidarsimulation:1.0 .

# 导出为可拷贝的单文件（目标主机只需要 Docker）
docker save -o lidarsimulation-1.0.tar lidarsimulation:1.0

# 目标主机导入并运行
docker load -i lidarsimulation-1.0.tar
docker volume create lidarsimulation-data
docker run -d --name lidarsimulation --restart unless-stopped \
  -p 8000:8000 -v lidarsimulation-data:/var/lib/lidar \
  lidarsimulation:1.0
```

Windows PowerShell 也可以直接运行 `.\scripts\build_docker_image.ps1 -Tag lidarsimulation:1.0 -OutputTar lidarsimulation-1.0.tar` 完成构建和导出；加 `-NoSave` 只构建本地镜像。

也可以使用单服务 Compose 文件完成构建和运行：

```bash
docker compose -f compose.single.yaml up --build -d
```

浏览器仍访问 `http://主机地址:8000/`。`lidarsimulation-data` 只保存运行结果、缓存、历史记录和日志；Julia 运行时及预编译依赖已经固化在镜像内，因此不会再依赖第二个容器或宿主机上的 Julia/pixi。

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
