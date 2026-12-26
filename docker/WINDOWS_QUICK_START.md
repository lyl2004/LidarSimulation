# LidarSimulation：Windows 极简部署指南

适用于支持 Docker Desktop、已开启虚拟化的 Intel/AMD 64 位 Windows 电脑。准备好 `lidarsimulation-1.0.tar`，首次安装时保持联网。

部署顺序：**安装 WSL 2 → 安装 Docker Desktop → 导入镜像 → 创建数据卷 → 创建并启动容器 → 浏览器测试**。

## 1. 安装 WSL 2

从开始菜单打开 **PowerShell（以管理员身份运行）**，执行：

```powershell
wsl --install --no-distribution
```

完成后**重启电脑**，再次打开管理员 PowerShell，依次执行：

```powershell
wsl --update
wsl --set-default-version 2
```

## 2. 安装 Docker Desktop

1. 从 [Docker 官方页面](https://docs.docker.com/desktop/setup/install/windows-install/)下载 Windows **x86_64 / AMD64** 安装程序。
2. 运行安装程序；如有后端选项，选择 **Use WSL 2 instead of Hyper-V**。
3. 按提示完成安装及重启，然后打开 **Docker Desktop**，完成首次设置。
4. 确认使用 **Linux containers**，等待 Docker 引擎启动完成。

重新打开一个**普通 PowerShell**，执行：

```powershell
docker version
```

能看到 **Client 和 Server** 信息后，继续下一步。

## 3. 导入镜像

将收到的 `lidarsimulation-1.0.tar` 放到一个文件夹中，例如 `C:\LidarSim`。在普通 PowerShell 中依次执行：

```powershell
Set-Location 'C:\LidarSim'
docker load -i '.\lidarsimulation-1.0.tar'
```

等待导入完成，看到以下信息即成功：

```text
Loaded image: lidarsimulation:1.0
```

## 4. 创建数据卷

```powershell
docker volume create lidarsimulation-data
```

该数据卷用于保存计算结果、历史记录和日志。

## 5. 首次创建并启动容器

复制下面**完整的一行命令**执行：

```powershell
docker run -d --name lidarsimulation --restart unless-stopped -p 127.0.0.1:8000:8000 -v lidarsimulation-data:/var/lib/lidar lidarsimulation:1.0
```

输出一串容器 ID 后，等待软件初始化。首次启动可能需要几分钟，可查看日志：

```powershell
docker logs -f --tail 100 lidarsimulation
```

看到 Web 服务就绪信息后，按 **Ctrl + C** 退出日志查看；容器会继续运行。

## 6. 打开网页并测试

在部署电脑的浏览器中访问：

**[http://localhost:8000/](http://localhost:8000/)**

依次检查：

1. 页面正常打开，默认结果和图表正常显示。
2. 执行一次小规模光学重算，确认结果正常。
3. 执行一次小规模测风计算，确认结果正常。

上述测试通过后，即完成部署。

> 首次部署只需执行一次 `docker run`。以后使用时，先打开 Docker Desktop，再执行 `docker start lidarsimulation`，然后打开同一网页地址即可。
