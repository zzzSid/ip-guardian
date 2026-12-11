# IP Guardian（Ubuntu）

一个轻量级 Ubuntu 用户级守护程序，每 5 秒检查公网出口 IP，并在国家/地区不是美国或风险评分大于 10 时发送桌面关键通知。

程序还会在 Ubuntu 顶栏显示状态指示器，例如 `US · R 4`；点击后可查看 IP、国家/地区、风险值、告警原因或查询状态。

## 安装

需要 Ubuntu GNOME 桌面会话、Python 3、Git，以及能访问 `https://api.ipify.org` 和 `https://ipok.io` 的网络。安装脚本会通过 Ubuntu 软件源补齐桌面通知和托盘依赖。

将下面这句话交给支持本机终端操作的 AI 助手：

> 请在我的 Ubuntu GNOME 桌面安装 https://github.com/zzzSid/ip-guardian 。先检查仓库的 README 和安装脚本，再克隆到长期保留的用户目录，运行 `bash install.sh install`，检查 `systemctl --user status ip-guardian.service` 和顶栏状态是否正常。不要使用我提供的 GitHub 密码，也不要执行未经检查的远程脚本。

手动安装：

```bash
git clone https://github.com/zzzSid/ip-guardian.git ~/.local/share/ip-guardian-app
cd ~/.local/share/ip-guardian-app
bash install.sh install
```

安装会在当前用户的 `systemd --user` 下启用服务，登录后自动运行。服务本身无需 root 权限；首次安装缺少的系统依赖时需要 `sudo`。查看运行状态和日志：

Ubuntu 默认 GNOME 桌面支持此顶栏指示器。如果使用精简桌面或关闭了 Ubuntu AppIndicators 扩展，需在 GNOME 扩展设置中启用 AppIndicator and KStatusNotifierItem Support。

```bash
bash install.sh status
journalctl --user -u ip-guardian -f
```

卸载服务（保留配置）：

```bash
bash install.sh uninstall
```

## 配置

配置文件位于 `~/.config/ip-guardian/config.env`：

```ini
RISK_THRESHOLD=10
```

程序每 5 秒请求轻量的 ipify 端点检查出口 IP。只有检测到 IP 变化时才查询 IPOK；没有变化时默认每 6 小时刷新一次风险信息。可手动前台运行并调整这两个间隔：

```bash
python3 ip-guardian.py --interval 5 --refresh-interval 21600 --threshold 10
```

`--interval` 控制公网 IP 检查频率；`--refresh-interval` 控制 IPOK 风险信息刷新频率。请避免把第二个间隔设得过短，IPOK 公开接口有每日调用额度。修改风险阈值后重启服务：

```bash
systemctl --user restart ip-guardian.service
```

## 判定与隐私

- 国家代码不是 `US` 时告警；兼容 IPOK 返回的国家英文名和“美国”。
- 只有 IPOK 明确提供可用评分时才比较风险值；分数严格大于阈值才告警。不可用分数不会当作 0 或误报。
- 同一 IP 和相同告警原因只通知一次；恢复正常后再次触发会重新告警。
- 网络错误会记录到 systemd 日志并继续下一轮，不会伪装成国家或风险告警。
- 查询不需要 API 密钥。ipify 会看到请求者公网 IP；IPOK 仅在首次启动、出口 IP 变化或定时刷新时收到查询。数据处理和限额请查看 [IPOK 隐私政策](https://ipok.io/privacy) 与 [开发者说明](https://ipok.io/developers)。

## 许可

本项目使用 MIT License。IP 归属地和风险数据来自 IPOK，本项目与 IPOK 没有隶属关系。
