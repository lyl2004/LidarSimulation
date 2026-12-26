# LidarSimulation 单文件 Docker 镜像：Windows 部署指南

本文面向第一次使用 Docker 的用户：收到软件提供方发送的 `lidarsimulation-1.0.tar` 后，在一台尚未安装 Docker 的 Windows 电脑上完成安装，并通过浏览器使用软件。

适用镜像：`lidarsimulation:1.0`，平台为 **Linux / amd64（x86-64）**。镜像内已包含 Web 页面、Python 计算环境、Julia 计算服务及相应依赖。目标电脑无需单独安装 Python、Julia、pixi、Git，也无需获取项目源码或重新构建镜像。

> `tar` 是 Docker 镜像交付文件，不是 Windows 安装程序。完整流程是：检查电脑 → 安装 WSL 2 → 安装并启动 Docker Desktop → 导入镜像 → 创建容器 → 打开网页。首次环境安装通常需要管理员权限、联网和重启；之后日常使用通常在普通 PowerShell 中进行。

## 1. 准备文件与电脑

### 1.1 应收到哪些文件

| 文件 | 用途 |
| --- | --- |
| `lidarsimulation-1.0.tar` | 必需，包含软件镜像 |
| 本部署指南 | 建议随镜像一同发送 |
| 提供方给出的 SHA256 校验值 | 建议提供，用于核对传输完整性 |

仅部署软件时，上述镜像即可。镜像包含打包时内置的默认数据，但**不包含提供方电脑上 Docker 数据卷中的新增计算结果、历史记录和个人配置**。如需这些内容，还应索取独立的数据备份。

### 1.2 电脑条件

| 项目 | 要求或建议 |
| --- | --- |
| 系统 | 建议使用仍受支持的 64 位 Windows 11；具体版本、版本号及 Windows 10 支持情况以 Docker 官方安装页为准 |
| 处理器 | Intel / AMD 的 x86-64 处理器；本交付包不面向 Windows ARM 设备，ARM 设备应向提供方索取适配镜像 |
| 虚拟化 | 在 BIOS/UEFI 中启用 Intel VT-x 或 AMD-V；若 Windows 本身运行在虚拟机中，还需要嵌套虚拟化支持 |
| 内存 | 应满足 Docker Desktop 官方要求；建议至少 8 GB，计算任务建议 16 GB 或更多 |
| CPU | 建议 4 核或更多；实际计算耗时取决于任务参数和分配资源 |
| 磁盘 | 建议 Docker 数据所在磁盘至少预留 30 GB，后续计算结果较多时继续增加 |
| 网络 | 首次安装 Docker Desktop、WSL 及更新时需要联网；镜像已内置应用运行依赖，导入后本地启动无需重新下载这些依赖 |
| 权限 | 能够以管理员身份安装系统组件和软件；受单位管理的电脑应先联系管理员 |
| 浏览器 | 使用较新的 Edge、Chrome 等浏览器 |

当前交付 tar 约 **1.97 GB**，此前本地 Docker 报告的镜像大小约 **8.73 GB**。下载文件大小不等于导入后的磁盘占用，还需要为 Docker/WSL、解包过程和计算数据留出空间；实际占用随 Docker 存储方式而变化。

**把 tar 放在 D 盘，不会自动把 Docker 数据放在 D 盘。** 请检查 Docker Desktop 设置中的磁盘镜像位置（Disk image location，具体菜单名称随版本变化）；默认位置通常位于系统盘用户目录下。

检查虚拟化：按 `Ctrl + Shift + Esc` 打开任务管理器 → “性能” → “CPU”，查看“虚拟化”是否为“已启用”。若未启用，按电脑厂商说明进入 BIOS/UEFI 设置。

官方系统要求：[Docker Desktop Windows 安装说明](https://docs.docker.com/desktop/setup/install/windows-install/)。Docker Desktop 的商业使用许可依组织规模和用途而定，单位部署请同时核对[官方许可说明](https://docs.docker.com/subscription/desktop-license/)。

## 2. 安装并更新 WSL 2

WSL 2 为 Docker Desktop 提供运行 Linux 容器所需的环境。

1. 在开始菜单搜索 **PowerShell** 或 **终端**。
2. 右键选择 **以管理员身份运行**。
3. 输入下面的命令并回车：

```powershell
wsl --install --no-distribution
```

4. 等待命令完成，按提示**重启电脑**，然后再次打开管理员 PowerShell。
5. 依次执行下面的命令，每次等上一条完成后再执行下一条：

```powershell
wsl --update
wsl --set-default-version 2
wsl --status
wsl --version
```

检查重点：WSL 已安装并更新，默认版本为 `2`。Docker Desktop 对 WSL 版本的要求以官方安装页为准，建议使用最新版 WSL。

说明：

- 如果电脑已有 WSL 2，可直接更新并检查，无需重复安装。
- Docker Desktop 使用 WSL 2 后端时，不要求你另外安装 Ubuntu，也不需要在 Linux 命令行中部署本软件。
- 如果旧系统提示不认识 `--no-distribution`，先更新 Windows，或按 [Microsoft WSL 安装指南](https://learn.microsoft.com/windows/wsl/install)操作。也可以使用 `wsl --install`，该命令通常还会安装默认 Linux 发行版；其用户名/密码提示属于该发行版初始化过程。
- 若下载失败，检查联网条件；若提示虚拟化或系统组件未启用，检查 BIOS/UEFI 并按官方指南处理。安装组件后必须完成重启。

## 3. 安装并启动 Docker Desktop

1. 打开 [Docker Desktop Windows 官方下载与安装页面](https://docs.docker.com/desktop/setup/install/windows-install/)。
2. 下载适用于 **Windows x86_64 / AMD64** 的 Docker Desktop 安装程序。
3. 运行安装程序。如果出现后端选项，选择 **Use WSL 2 instead of Hyper-V**；其余步骤按安装向导完成。
4. 若提示重启或退出登录，完成后再继续。
5. 从开始菜单打开 **Docker Desktop**，阅读并接受适用条款，等待引擎启动完成。
6. 在设置中确认使用 WSL 2 引擎，通常位于 **Settings → General → Use the WSL 2 based engine**。菜单随版本可能略有不同。
7. 确认使用 **Linux containers**。如果托盘菜单显示 “Switch to Linux containers”，点击切换；如果显示 “Switch to Windows containers”，说明当前已处于 Linux 模式。

本镜像必须运行在 Linux 容器模式下。不要选择 Windows 容器模式。

### 3.1 确认 Docker 可用

安装后关闭旧的 PowerShell 窗口，重新打开一个**普通 PowerShell**，逐条执行：

```powershell
docker --version
docker version
docker info --format '{{.OSType}}/{{.Architecture}}'
```

预期结果：

- 第一条显示 Docker 命令行版本。
- 第二条同时显示 `Client` 和 `Server` 信息；只有 Client 信息并伴随连接错误，表示引擎尚未就绪。
- 第三条显示 Linux 和 x86-64 架构，常见输出为 `linux/x86_64` 或 `linux/amd64`。

**此检查通过后再导入镜像。** 如果提示 `docker` 不是可识别命令，重新打开终端；仍不行时检查 Docker Desktop 是否安装完成。如果无法连接引擎，请先启动 Docker Desktop 并等待其就绪。

## 4. 放置文件并导入镜像

### 4.1 建立交付文件目录

示例使用 `C:\LidarSim`，也可以自行选择其他有足够空间的目录。在普通 PowerShell 中执行：

```powershell
New-Item -ItemType Directory -Path 'C:\LidarSim' -Force
Set-Location 'C:\LidarSim'
```

通过资源管理器，把收到的 `lidarsimulation-1.0.tar` 和本指南复制到该目录。随后检查：

```powershell
Get-Item -LiteralPath '.\lidarsimulation-1.0.tar'
Get-FileHash -LiteralPath '.\lidarsimulation-1.0.tar' -Algorithm SHA256
```

将 `Hash` 与提供方给出的校验值比较，大小写差异不影响比较。如果不一致，请重新传输文件。

当前 `1.0` 交付文件的 SHA256 为：

```text
200B8E7A602DA761A2BEB1EDAF933415F0DACD3BC3A762DFE0E27AFBEDA0ACF8
```

该值仅适用于本次交付的 tar。提供方重新构建、重新导出或提供压缩包后，必须给出对应文件的新校验值。如果收到的是额外压缩的文件，先按提供方说明解压得到 tar，再按本指南操作。

### 4.2 导入镜像

```powershell
docker load -i '.\lidarsimulation-1.0.tar'
```

导入可能需要几分钟，取决于磁盘速度。成功时应包含：

```text
Loaded image: lidarsimulation:1.0
```

再执行：

```powershell
docker image ls lidarsimulation
```

应看到仓库名称 `lidarsimulation`、标签 `1.0`。

> 导入成功只表示镜像已存入 Docker，**尚未启动软件**。请继续创建容器。这里使用 `docker load`，不要使用 `docker import`；后者用于另一类归档，不能按本指南保留镜像运行配置。

目标用户无需执行 `docker build`，也无需执行项目中的 Compose 构建命令。尤其不要把 `lidarsimulation:1.0` 替换为 `lidarsimulation:all-in-one`，除非提供方交付的实际标签就是后者。

## 5. 创建数据卷并启动软件

以下命令均在普通 PowerShell 中执行。**每条命令保持完整的一行，不要添加 Linux 的反斜杠换行符，也不要复制终端提示符。**

### 5.1 创建持久化数据卷

```powershell
docker volume create lidarsimulation-data
```

数据卷相当于软件独立的数据存储区，保存运行结果、历史记录、相关配置和日志。它保存在 Docker 管理的 Linux 存储中，不是 `C:\LidarSim` 下的普通文件夹。

### 5.2 首次创建并启动容器

```powershell
docker run -d --name lidarsimulation --restart unless-stopped -p 127.0.0.1:8000:8000 -v lidarsimulation-data:/var/lib/lidar lidarsimulation:1.0
```

成功时会输出一串容器 ID。各项含义如下：

| 参数 | 作用 |
| --- | --- |
| `-d` | 后台运行，关闭 PowerShell 窗口后容器仍可运行 |
| `--name lidarsimulation` | 给容器固定名称，方便后续启动和查看日志 |
| `--restart unless-stopped` | Docker 引擎启动后恢复运行；如果手动停止过容器，需要再次手动启动 |
| `-p 127.0.0.1:8000:8000` | 将容器 Web 端口映射到本机 8000，仅允许当前电脑访问 |
| `-v lidarsimulation-data:/var/lib/lidar` | 将软件数据写入持久化数据卷 |
| `lidarsimulation:1.0` | 使用刚导入的镜像 |

本指南默认在本机浏览器使用。与 `-p 8000:8000` 相比，上述绑定范围限制在本机；需要局域网访问时见第 10 节。内部 Julia 服务使用容器内的 2700 端口，普通用户无需映射或访问它。

**`docker run` 只在首次创建容器时执行。** 日后再次打开软件使用 `docker start lidarsimulation`，不要每天重复创建。

## 6. 等待启动，打开 Web 页面

### 6.1 查看启动状态

```powershell
docker ps --filter name=lidarsimulation
docker logs --tail 100 lidarsimulation
```

启动时先初始化数据并启动 Julia 计算服务，再启动 Web 页面。首次启动可能需要数分钟，速度较慢的电脑需要更久；容器输出 ID 后网页并不一定立刻可用。

`docker ps` 中应看到 `lidarsimulation`，状态为 `Up ...`，端口包含 `127.0.0.1:8000->8000/tcp`。`Up` 仅表示容器进程正在运行，需要继续检查页面和服务。

需要持续观察日志时：

```powershell
docker logs -f --tail 100 lidarsimulation
```

看到 Web 服务就绪信息后，按 `Ctrl + C` 退出日志查看即可；这不会停止容器。

### 6.2 在浏览器中打开

在**部署软件的这台电脑**的浏览器地址栏输入：

**[http://localhost:8000/](http://localhost:8000/)**

也可以访问 **[http://127.0.0.1:8000/](http://127.0.0.1:8000/)**。

请使用 `http`，不要输入 `https`。不需要使用日志中出现的容器内部 IP，也不需要在 Docker Desktop 内安装浏览器。

### 6.3 检查 Web 和计算服务

先检查 Web 服务：

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/health'
```

预期包含 `status: ok`、`service: lidar-ui`。

再检查容器内的 Web 和 Julia 服务：

```powershell
docker exec lidarsimulation /opt/venv/bin/python /opt/lidar/docker/healthcheck-all-in-one.py
$LASTEXITCODE
```

检查脚本成功时可能不打印任何文字；紧接着查看 `$LASTEXITCODE`，**`0` 表示两项服务健康检查通过**，`1` 表示至少一项未通过。刚启动时未通过可稍后重试，并查看日志。

当前镜像通过本指南的 `docker run` 启动时，没有自动注册 Docker `HEALTHCHECK`，因此 Docker Desktop 未显示 `healthy` 不等于启动失败；请以上述检查为准。

### 6.4 完成实际功能验收

服务检查通过后，在网页中执行：

1. 打开默认结果，确认图表和数据正常加载。
2. 按软件界面执行一次较小规模的光学重算任务，确认计算完成并能查看结果。
3. 执行一次较小规模的测风计算，确认输出正常。
4. 如有导出/下载按钮，下载一份结果并检查文件。

健康接口通过只能证明服务可响应。实际计算也通过，才完成目标电脑上的功能验收。建议先小任务后大任务，第一次计算可能仍有编译和缓存开销。

## 7. 日常使用：开机、停止、重启与日志

| 场景 | 操作 |
| --- | --- |
| 再次使用软件 | 先打开 Docker Desktop，确认引擎就绪，再执行 `docker start lidarsimulation`，最后打开网页 |
| 查看容器，包括已停止的容器 | `docker ps -a --filter name=lidarsimulation` |
| 停止软件 | `docker stop lidarsimulation` |
| 重新启动软件 | `docker restart lidarsimulation` |
| 查看最近日志 | `docker logs --tail 200 lidarsimulation` |
| 查看 CPU/内存使用 | `docker stats --no-stream lidarsimulation` |

关闭浏览器不会停止软件；关闭 Docker Desktop 或停止 Docker 引擎后，网页将无法访问。关机前建议先停止正在执行的计算，再停止容器。

希望登录 Windows 后自动恢复服务，可在 Docker Desktop 设置中启用登录时启动 Docker Desktop。容器的重启策略只有在 Docker 引擎运行后才生效，也不会自动打开浏览器。

镜像成功导入后，运行时无需再读取原始 tar，可以将它转移到备份磁盘以节省空间；仍建议保留一份用于重装。

## 8. 数据保存、备份与版本更新

### 8.1 哪些操作会保留数据

按第 5 节挂载数据卷后，软件持久化数据写入 `lidarsimulation-data`：

- 关闭浏览器、停止容器、重启电脑后，数据仍保留。
- 删除并重建容器时，挂载**同一个数据卷**可以继续使用原有数据。
- 把镜像 tar 发给另一台电脑，不会自动带走这个数据卷。
- Docker Desktop 恢复出厂设置、卸载时清理数据、删除数据卷或执行卷清理命令，可能删除结果。操作前先备份。

镜像内的默认数据在数据卷首次初始化时复制进去；已有数据目录不会因普通重启而重新覆盖。命名卷方便 Linux 文件权限管理，因此本指南优先使用命名卷，不直接把 Windows 文件夹绑定到 `/var/lib/lidar`。

### 8.2 导出一份数据备份到 Windows

确保计算已经结束。在普通 PowerShell 中执行下面的示例，备份目录名请换成当前日期，并选择一个尚不存在的目录：

```powershell
Set-Location 'C:\LidarSim'
docker stop lidarsimulation
docker cp lidarsimulation:/var/lib/lidar '.\backup-20261013'
docker start lidarsimulation
Get-ChildItem -LiteralPath '.\backup-20261013'
```

这会把数据目录复制到 Windows。`docker cp` 支持从已停止的容器复制文件。先停止再复制可减少备份过程中的数据变化；**只有复制成功并确认备份文件存在，才视为备份完成**。

请把备份和镜像一起保存在可靠位置。迁移或恢复数据时，需要将备份内容放回数据卷，并使容器用户 UID `10001` 有读写权限；如不熟悉 Docker 卷和 Linux 权限，请将备份交给提供方协助恢复，不要直接用空目录替换原数据。

### 8.3 收到新版本镜像时

1. 按上节备份当前数据。
2. 按提供方说明核对并 `docker load` 新版本 tar，确认实际镜像标签。
3. 停止并删除**旧容器**，保留 `lidarsimulation-data` 数据卷。
4. 使用第 5 节的启动命令创建新容器，将末尾镜像标签换成提供方指定的新标签，仍挂载同一个数据卷。
5. 重新执行第 6 节服务和实际功能验收。

不同版本的数据兼容性需由提供方确认。不要在不了解兼容性的情况下清空或覆盖现有卷。单独执行 `docker load` 不会更新已创建的旧容器。

## 9. 常见问题与处理

### 9.1 提示 docker 命令无法识别

安装 Docker Desktop 后重新打开 PowerShell。若仍报错，检查安装是否完成，必要时重新登录或重启 Windows。

### 9.2 Cannot connect / Docker daemon / named pipe 连接错误

先打开 Docker Desktop，等待引擎启动，检查是否处于 Linux 容器模式，再运行 `docker version`。若存在多个 Docker context，可执行 `docker context ls`；Docker Desktop Linux 常见 context 为 `desktop-linux`，确认它确实存在后可用 `docker context use desktop-linux` 切换。

若 Desktop 显示 WSL 错误，检查 WSL 更新、系统重启、虚拟化开关和官方故障说明。不要只因连接失败就反复导入镜像。

### 9.3 导入时提示文件不存在或存储空间不足

检查 PowerShell 当前目录和完整文件名。也可以直接使用绝对路径，例如 `docker load -i 'D:\交付文件\lidarsimulation-1.0.tar'`。

空间不足时检查 **Docker 数据所在磁盘**，不能只看 tar 所在磁盘。不要为了腾出空间直接删除 Docker 数据卷；应先备份并按 Docker Desktop 的存储设置处理。

### 9.4 提示镜像不存在，或尝试联网 pull 后失败

执行 `docker image ls lidarsimulation`，核对是否已经导入以及标签是否为 `1.0`。`docker run` 找不到指定本地镜像时会尝试拉取；本交付流程应先成功 `docker load`，并使用加载输出中的准确标签。

### 9.5 提示容器名称已存在

说明之前已经创建过 `lidarsimulation`。先检查，再启动已有容器：

```powershell
docker ps -a --filter name=lidarsimulation
docker start lidarsimulation
```

若只是日常使用，到这里即可。只有需要更换端口、线程配置或版本时，才停止并删除旧容器后重建，并继续挂载原数据卷。

### 9.6 8000 端口已被占用，改用 9000

下面的命令会删除名为 `lidarsimulation` 的旧容器，**保留本指南创建的命名数据卷**。确认该容器属于本软件且任务已结束后再执行：

```powershell
docker stop lidarsimulation
docker rm lidarsimulation
docker run -d --name lidarsimulation --restart unless-stopped -p 127.0.0.1:9000:8000 -v lidarsimulation-data:/var/lib/lidar lidarsimulation:1.0
```

如果此前创建容器完全失败，前两条可能提示容器不存在，可继续执行创建命令。

随后浏览器访问 **[http://localhost:9000/](http://localhost:9000/)**，Web 健康检查地址相应改为 `http://127.0.0.1:9000/health`。容器内部仍使用 8000，双服务检查脚本无需更改。

不要为了换端口删除 `lidarsimulation-data`，也不要在另一端口重复创建同名容器。

### 9.7 浏览器无法打开页面

依次检查：Docker Desktop 引擎是否就绪 → `docker ps` 是否显示容器运行 → 端口是否对应 → 启动是否完成 → 日志是否报错。

如果容器已退出或反复重启：

```powershell
docker ps -a --filter name=lidarsimulation
docker logs --tail 200 lidarsimulation
```

如果容器仍在运行，但 Julia 服务尚未就绪，可查看内部日志：

```powershell
docker exec lidarsimulation tail -n 100 /var/lib/lidar/log/iitm_server.log
```

已停止的容器不能执行 `docker exec`，可改用 `docker cp lidarsimulation:/var/lib/lidar/log/iitm_server.log '.\iitm_server.log'` 导出日志。将报错文字发给提供方，比仅提供浏览器“无法访问”截图更有帮助。

### 9.8 页面能打开，但计算慢、失败或容器退出

先用较小任务测试，再检查资源占用和日志。诊断异常退出可执行：

```powershell
docker inspect lidarsimulation --format '{{.State.Status}} / ExitCode={{.State.ExitCode}} / OOMKilled={{.State.OOMKilled}}'
docker stats --no-stream lidarsimulation
```

`OOMKilled=true` 表示容器有过内存不足被终止的情况。请减少任务规模或增加 Docker/WSL 可用内存；`ExitCode=137` 也可能有其他被强制终止的原因，需结合日志判断。

WSL 2 模式的 CPU、内存和交换空间限制通常通过 Windows 用户目录的 `.wslconfig` 管理，相关设置界面依 Docker Desktop 版本而异。调整方式参见 [Docker WSL 2 文档](https://docs.docker.com/desktop/features/wsl/)和 [Microsoft WSL 高级配置](https://learn.microsoft.com/windows/wsl/wsl-config)。修改后按官方要求重启 WSL/Docker。

如果希望减少计算线程，可在重建容器时使用以下示例。它设置三个计算环境的线程数为 2，但不构成容器总体 CPU/内存的硬限制：

```powershell
docker run -d --name lidarsimulation --restart unless-stopped -p 127.0.0.1:8000:8000 -e JULIA_NUM_THREADS=2 -e NUMBA_NUM_THREADS=2 -e OMP_NUM_THREADS=2 -v lidarsimulation-data:/var/lib/lidar lidarsimulation:1.0
```

已有同名容器时，先按第 9.6 节停止并删除旧容器，保留数据卷，再执行该创建命令。不要把上述命令当作对现有容器配置的即时修改。

## 10. 可选：允许同一局域网中的其他电脑访问

只在需要时执行。第 5 节默认仅允许部署电脑本机访问。

停止并删除原容器，保留数据卷，然后将端口绑定改为：

```powershell
docker stop lidarsimulation
docker rm lidarsimulation
docker run -d --name lidarsimulation --restart unless-stopped -p 8000:8000 -v lidarsimulation-data:/var/lib/lidar lidarsimulation:1.0
ipconfig
```

从 `ipconfig` 中找到部署电脑实际使用的网卡 IPv4 地址，例如 `192.168.1.50`。其他电脑浏览器访问 `http://192.168.1.50:8000/`；部署电脑仍可访问 `http://localhost:8000/`。

需要满足：双方在可互通的局域网中，部署电脑保持开机且 Docker 引擎运行，Windows 防火墙允许相应的私有网络入站访问。按单位网络策略配置允许规则，无需关闭整个防火墙。当前指南不包含公网发布和访问认证配置；如需公网部署，请联系提供方设计相应方案。

其他电脑仅使用浏览器时无需安装 Docker。注意，其他电脑上的 `localhost` 指向它自己，不能用来访问部署电脑。

## 11. 安装完成后的命令速查

**首次导入并创建**（前提：Docker 已正常运行，PowerShell 已进入 tar 所在目录）：

```powershell
docker load -i '.\lidarsimulation-1.0.tar'
docker volume create lidarsimulation-data
docker run -d --name lidarsimulation --restart unless-stopped -p 127.0.0.1:8000:8000 -v lidarsimulation-data:/var/lib/lidar lidarsimulation:1.0
docker logs --tail 100 lidarsimulation
```

等待服务就绪，浏览器打开 **[http://localhost:8000/](http://localhost:8000/)**，并按第 6 节完成验收。

**以后再次使用**：

```powershell
docker start lidarsimulation
```

**使用结束后停止**：

```powershell
docker stop lidarsimulation
```

## 12. 官方参考资料

- [Docker Desktop Windows 安装与系统要求](https://docs.docker.com/desktop/setup/install/windows-install/)
- [Microsoft WSL 安装指南](https://learn.microsoft.com/windows/wsl/install)
- [Docker Desktop WSL 2 后端](https://docs.docker.com/desktop/features/wsl/)
- [docker image load 命令](https://docs.docker.com/reference/cli/docker/image/load/)
- [Docker Desktop 备份与恢复](https://docs.docker.com/desktop/settings-and-maintenance/backup-and-restore/)

系统安装条件和 Docker Desktop 界面可能随版本更新，请以官方文档为准。应用的镜像标签、文件校验值及版本迁移要求，以实际交付信息为准。
