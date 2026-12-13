# Mercury Monitor

Windows 桌面悬浮窗，默认以紧凑模式显示 Linux 主机上 GPU 0–3 的利用率。展开后可查看显存、温度、功耗、计算进程和用户。支持 SSH 直连、单台跳板机转发，也可选用局域网只读看板。

## 安装

准备 Windows 和 Python 3.12。目标机需要 Python 3、可用的 nvidia-smi，以及读取四张 GPU 的权限。使用跳板机时需要允许 SSH TCP 转发。在项目目录运行下列 PowerShell 命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pythonw.exe -B monitor.py
```

首次启动会打开空白连接设置。要修改连接，点击悬浮窗齿轮或右键托盘图标，选择 **SSH 连接与跳板机…**。

![空白的连接设置窗口](docs/connection.png)

1. 直连时取消勾选「通过跳板机连接」。使用跳板机时，分别填写跳板机地址和从跳板机可达的目标机地址、端口与用户名。
2. 从管理员或其他可信渠道获取每台主机的 SSH 主机密钥指纹，粘贴完整的 SHA256 指纹。程序会在每一跳发送登录凭据之前校验指纹。指纹变化时请先向管理员确认。
3. 每台主机可以分别使用密码或本地 SSH 私钥。选择私钥后，密码栏用于输入私钥口令。无口令的私钥可以留空。需要人工交互的二次认证暂不支持。
4. 填写目标机上的 python3 或其绝对路径，点击 **测试并保存**。只有登录成功并收到四张 GPU 的有效数据后才会保存。测试失败或取消会保留原连接。

Windows DPAPI 将连接信息按当前 Windows 用户加密，存放在 `%USERPROFILE%\AppData\Local\MercuryMonitor\connection.dpapi`。私钥保留在原位置。已保存的密码不会回填到输入框，只有该主机、端口、用户名、指纹和密钥路径都未改变时，留空才沿用原密码。要移除保存的配置，请退出应用后删除上述文件。已有本地适配器的安装会回到原连接。

## 桌面操作

- 拖动标题栏调整位置，点击 GPU 展开进程。默认每 15 秒刷新，登录失败或指纹不符后暂停重试。临时网络中断时保留旧数据并标为过期。
- 可选运行 `.\Install-Shortcuts.ps1`，为当前用户创建桌面、开始菜单和登录自启快捷方式。移除启动文件夹中的 Mercury Monitor 快捷方式即可取消自启。
- 运行 `.\.venv\Scripts\python.exe -B monitor.py --status` 检查本地窗口、卡数、样本年龄和共享状态。

## 可选的局域网共享

默认关闭。只在受信任的私有网络使用。看板提供明文 HTTP，无登录验证。允许访问的设备可查看实时 GPU 指标、用户名、进程名和 PID。切换采集目标时，已开启的共享也会跟随切换。局域网客户端不接收 SSH 凭据，不提供远端命令或登录设置。

在采集端建立独立的快照目录，并在 `%USERPROFILE%\AppData\Local\MercuryMonitor\host.json` 中设置 `publish_to` 为该目录的绝对路径。已有文件时请保留其他字段。重启桌面程序。以下示例中的地址和目录需要换成自己的值。

```json
{"publish_to":"C:/MonitorData"}
```

```powershell
.\.venv\Scripts\python.exe -B -m lan --interface 192.168.1.20/24 --data C:\MonitorData
```

仅允许实际可信子网访问 TCP 18787，不要对公网转发。服务要求私有 IPv4 和 /24 或更小的子网。其他设备可以访问 `http://192.168.1.20:18787/monitor/`，或在已安装依赖的电脑上运行 `.\.venv\Scripts\python.exe -B monitor.py --connect 192.168.1.20`。

网页中的 Windows 下载链接需要另行构建只读查看器。将 PyInstaller 安装到虚拟环境，运行 `.\Build-Viewer.ps1 -ServerIP 192.168.1.20`，再把 `dist\MercuryMonitor.exe` 放入快照目录。此查看器内嵌指定的局域网地址，不要将它提交到仓库。需要自行配置 SSH 的用户请按上面的源码安装步骤运行桌面端。

## 开发与测试

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -v
```

测试使用本机临时 SSH 服务、临时密钥和模拟 GPU 数据。采集端仅发送固定的 snapshot.py 读取脚本。修改该脚本后需核对内容、保留 LF 换行并同步 collector.py 中的 SHA-256 校验值。避免提交本地配置、真实监控截图、密钥或构建产物。
