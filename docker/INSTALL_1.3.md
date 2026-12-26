# LidarSimulation 1.3 Docker 部署

交付文件：`lidarsimulation-1.3.tar`，镜像：`lidarsimulation:1.3`，平台：Linux AMD64。
目标电脑需安装并启动 Docker（Windows 使用 Docker Desktop 的 Linux 容器模式）。镜像包含 Python、Julia、依赖和 10 W 快速档完整默认结果，可离线导入。

在 tar 文件所在目录执行：

```powershell
docker load -i lidarsimulation-1.3.tar
docker volume create lidarsimulation-data-1-3
docker run -d --name lidarsimulation-1-3 --restart unless-stopped -p 127.0.0.1:8000:8000 -v lidarsimulation-data-1-3:/var/lib/lidar lidarsimulation:1.3
```

初始化后访问 http://localhost:8000/ 。若 8000 端口已占用，可将 `127.0.0.1:8000:8000` 改为 `127.0.0.1:8003:8000`，再访问 http://localhost:8003/ 。

升级时请使用上述独立的新数据卷，以加载本版本重新生成的快速档默认结果。已有数据卷会保留原来的结果与设置；直接复用旧卷不会自动替换为新版默认缓存。

查看启动日志：`docker logs -f --tail 100 lidarsimulation-1-3`。
以后使用：启动 Docker，再执行 `docker start lidarsimulation-1-3`。
数据卷保存运行结果、历史和日志；中、高档缓存按需计算。

核对文件完整性：在 PowerShell 执行 `Get-FileHash .\lidarsimulation-1.3.tar -Algorithm SHA256`，与同目录的 `.tar.sha256` 文件比较。
