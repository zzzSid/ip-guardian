#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP="$APP_DIR/ip-guardian.py"
UNIT_DIR="$HOME/.config/systemd/user"
CONFIG_DIR="$HOME/.config/ip-guardian"
UNIT="$UNIT_DIR/ip-guardian.service"
LOCAL_TYPELIB="$HOME/.local/share/ip-guardian/usr/lib/x86_64-linux-gnu/girepository-1.0"

usage() {
  printf '用法：%s install|uninstall|status\n' "$0"
}

case "${1:-}" in
  install)
    command -v python3 >/dev/null || { echo "缺少 python3" >&2; exit 1; }
    if [[ -f "$LOCAL_TYPELIB/AyatanaAppIndicator3-0.1.typelib" ]]; then
      export GI_TYPELIB_PATH="$LOCAL_TYPELIB${GI_TYPELIB_PATH:+:$GI_TYPELIB_PATH}"
    fi
    if ! command -v notify-send >/dev/null || ! /usr/bin/python3 -c 'import gi; gi.require_version("Gtk", "3.0"); gi.require_version("AyatanaAppIndicator3", "0.1")' 2>/dev/null; then
      echo "正在通过 Ubuntu 软件源安装桌面通知和顶栏依赖..."
      sudo apt-get install -y libnotify-bin python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1
    fi
    mkdir -p "$UNIT_DIR" "$CONFIG_DIR"
    if [[ ! -e "$CONFIG_DIR/config.env" ]]; then
      cat > "$CONFIG_DIR/config.env" <<'EOF'
# IPOK 的风险评分阈值；只有分数明确可用时才会比较。
RISK_THRESHOLD=10
EOF
    fi
    cat > "$UNIT" <<EOF
[Unit]
Description=IP Guardian public IP monitor
After=network-online.target graphical-session.target
Wants=network-online.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 "$APP" --config "$CONFIG_DIR/config.env"
Restart=on-failure
RestartSec=30
Environment=GI_TYPELIB_PATH=$LOCAL_TYPELIB

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user import-environment DISPLAY WAYLAND_DISPLAY XAUTHORITY DBUS_SESSION_BUS_ADDRESS 2>/dev/null || true
    systemctl --user enable ip-guardian.service
    systemctl --user restart ip-guardian.service
    echo "已安装并启动。查看日志：journalctl --user -u ip-guardian -f"
    ;;
  uninstall)
    systemctl --user disable --now ip-guardian.service 2>/dev/null || true
    rm -f "$UNIT"
    systemctl --user daemon-reload
    echo "已卸载服务；配置保留在 $CONFIG_DIR/config.env"
    ;;
  status)
    systemctl --user status ip-guardian.service --no-pager
    ;;
  *) usage; exit 2 ;;
esac
