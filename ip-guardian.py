#!/usr/bin/env python3
"""Monitor the current public IP with IPOK and notify on policy violations."""

from __future__ import annotations

import argparse
import ipaddress
import json
import logging
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

API_URL = "https://ipok.io/api/ip"
IP_CHECK_URL = "https://api.ipify.org"
USER_AGENT = "IP-Guardian/1.0 (Ubuntu desktop monitor; https://ipok.io)"
LOG = logging.getLogger("ip-guardian")


def read_config(path: Path) -> dict[str, str]:
    config: dict[str, str] = {}
    if not path.exists():
        return config
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        config[key.strip()] = value.strip().strip("\"'")
    return config


def fetch_public_ip(timeout: int) -> str:
    request = urllib.request.Request(IP_CHECK_URL, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            ip = response.read().decode("ascii").strip()
        return str(ipaddress.ip_address(ip))
    except (urllib.error.URLError, TimeoutError, UnicodeDecodeError, ValueError) as exc:
        raise RuntimeError(f"无法检查公网出口 IP: {exc}") from exc


def fetch_ip_data(timeout: int, ip: str | None = None) -> dict[str, Any]:
    url = API_URL if ip is None else f"{API_URL}?{urllib.parse.urlencode({'ip': ip})}"
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"无法查询 IPOK: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("geo"), dict):
        raise RuntimeError("IPOK 响应缺少 geo 数据")
    return payload


def assess(payload: dict[str, Any], threshold: float) -> tuple[str, str, float | None, list[str]]:
    geo = payload["geo"]
    ip = str(geo.get("ip") or "未知 IP")
    try:
        ipaddress.ip_address(ip)
    except ValueError:
        raise RuntimeError("IPOK 响应中的 IP 地址无效")

    country = str(geo.get("country") or "未知国家/地区").strip()
    country_code = str(geo.get("countryCode") or geo.get("country_code") or "").upper()
    # IPOK may return a two-letter country in `country`, or a display name.
    if not country_code and len(country) == 2 and country.isalpha():
        country_code = country.upper()
    if not country_code:
        country_code = {"UNITED STATES": "US", "UNITED STATES OF AMERICA": "US", "美国": "US"}.get(country.upper(), "")

    reasons: list[str] = []
    if country_code != "US":
        reasons.append(f"国家/地区为 {country}（要求：美国）")

    risk: float | None = None
    assessment = payload.get("riskAssessment")
    if isinstance(assessment, dict) and assessment.get("scoreAvailable") is True:
        raw_risk = assessment.get("score")
        if raw_risk is None:
            raw_risk = (payload.get("riskBreakdown") or {}).get("final")
        if raw_risk is None:
            raw_risk = payload.get("risk")
        try:
            risk = float(raw_risk)
        except (TypeError, ValueError):
            risk = None
    if risk is not None and risk > threshold:
        reasons.append(f"IP 风险值为 {risk:g}（阈值：>{threshold:g}）")
    return ip, country, risk, reasons


def notify(title: str, message: str) -> None:
    try:
        subprocess.run(
            ["notify-send", "--urgency=critical", "--app-name=IP Guardian", title, message],
            check=True,
            timeout=10,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        LOG.error("发送桌面通知失败：%s", exc)


class TrayMonitor:
    def __init__(self, args: argparse.Namespace, appindicator: Any, gtk: Any, glib: Any):
        self.args = args
        self.AppIndicator = appindicator
        self.Gtk = gtk
        self.GLib = glib
        self.config = read_config(args.config)
        self.interval = max(args.interval, 1)
        self.refresh_interval = max(args.refresh_interval, self.interval)
        self.threshold = args.threshold
        if "RISK_THRESHOLD" in self.config and args.threshold == 10:
            try:
                self.threshold = float(self.config["RISK_THRESHOLD"])
            except ValueError:
                LOG.warning("RISK_THRESHOLD 配置无效，使用默认值 10")
        self.previous_alert_key: tuple[str, ...] | None = None
        self.last_ip: str | None = None
        self.last_lookup = 0.0
        self.retry_after = 0.0
        self.last_result = "正在检查公网 IP…"
        self.indicator = appindicator.Indicator.new(
            "ip-guardian", "network-transmit-receive", appindicator.IndicatorCategory.APPLICATION_STATUS
        )
        self.indicator.set_status(appindicator.IndicatorStatus.ACTIVE)
        self.indicator.set_title("IP Guardian")
        self.menu = gtk.Menu()
        self.status_item = gtk.MenuItem(label=self.last_result)
        self.status_item.set_sensitive(False)
        self.menu.append(self.status_item)
        self.menu.append(gtk.SeparatorMenuItem())
        self.quit_item = gtk.MenuItem(label="退出 IP Guardian")
        self.quit_item.connect("activate", lambda *_: gtk.main_quit())
        self.menu.append(self.quit_item)
        self.menu.show_all()
        self.indicator.set_menu(self.menu)
        self.update_indicator("IP ?", self.last_result, warning=False)

    def update_indicator(self, label: str, details: str, warning: bool) -> None:
        self.indicator.set_label(label, "US · R 100")
        self.indicator.set_icon_full(
            "dialog-warning" if warning else "network-transmit-receive",
            "IP Guardian 告警" if warning else "IP Guardian 正常",
        )
        self.indicator.set_title("IP Guardian")
        self.status_item.set_label(details)

    def check(self) -> bool:
        try:
            observed_ip = fetch_public_ip(self.args.timeout)
            now = time.monotonic()
            changed = observed_ip != self.last_ip
            refresh_due = self.last_ip is not None and now - self.last_lookup >= self.refresh_interval
            if (changed or self.last_ip is None or refresh_due) and now >= self.retry_after:
                data = fetch_ip_data(self.args.timeout, observed_ip if changed and self.last_ip is not None else None)
                ip, country, risk, reasons = assess(data, self.threshold)
                if ip != observed_ip:
                    raise RuntimeError(f"出口 IP 检查结果 {observed_ip} 与 IPOK 返回结果 {ip} 不一致，稍后重试")
                risk_text = "不可用" if risk is None else f"{risk:g}"
                LOG.info("IP=%s 国家/地区=%s 风险值=%s", ip, country, risk_text)
                alert_key = tuple([ip, *reasons]) if reasons else None
                if reasons and alert_key != self.previous_alert_key:
                    notify("IP Guardian · IPOK 网络告警", f"当前出口 IP：{ip}\n" + "\n".join(reasons))
                self.previous_alert_key = alert_key
                self.last_ip = ip
                self.last_lookup = now
                self.retry_after = 0.0
                state = "告警：" + "；".join(reasons) if reasons else "正常"
                label = f"{country} · R {risk_text}" if risk is not None else f"{country} · R ?"
                self.last_result = f"{state} | {ip} | {country} | 风险 {risk_text}"
                self.update_indicator(label, self.last_result, warning=bool(reasons))
            elif self.last_ip is not None and changed:
                self.last_result = f"检测到 IP 变化，等待 IPOK 查询 | {observed_ip}"
                self.update_indicator("IP 变化…", self.last_result, warning=True)
        except RuntimeError as exc:
            LOG.warning("本轮检查未完成：%s", exc)
            self.retry_after = time.monotonic() + 60
            self.last_result = f"查询失败，稍后重试 | {exc}"
            self.update_indicator("查询失败", self.last_result, warning=True)
        return True

    def run(self) -> int:
        LOG.info(
            "监控已启动，每 %d 秒检查出口 IP，每 %d 小时刷新 IPOK 风险数据，风险阈值 > %g",
            self.interval,
            self.refresh_interval // 3600,
            self.threshold,
        )
        self.check()
        self.GLib.timeout_add_seconds(self.interval, self.check)
        self.Gtk.main()
        return 0


def run_once(args: argparse.Namespace) -> int:
    try:
        ip = fetch_public_ip(args.timeout)
        data = fetch_ip_data(args.timeout)
        result_ip, country, risk, reasons = assess(data, args.threshold)
        risk_text = "不可用" if risk is None else f"{risk:g}"
        print(f"IP={result_ip} 国家/地区={country} 风险值={risk_text}")
        if result_ip != ip:
            print(f"警告：IP 检查端点返回 {ip}")
        if reasons:
            print("告警：" + "；".join(reasons))
    except RuntimeError as exc:
        LOG.warning("检查未完成：%s", exc)
        return 1
    return 0


def run(args: argparse.Namespace) -> int:
    if args.once:
        return run_once(args)
    try:
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("AyatanaAppIndicator3", "0.1")
        from gi.repository import AyatanaAppIndicator3, GLib, Gtk
    except (ImportError, ValueError) as exc:
        LOG.error("无法启动顶栏状态图标。请安装：sudo apt install gir1.2-ayatanaappindicator3-0.1 python3-gi (%s)", exc)
        return 2
    monitor = TrayMonitor(args, AyatanaAppIndicator3, Gtk, GLib)
    return monitor.run()


def main() -> int:
    parser = argparse.ArgumentParser(description="使用 IPOK 监控公网 IP 国家/地区和风险值")
    parser.add_argument("--interval", type=int, default=5, help="出口 IP 检查间隔秒数，默认 5，最小 1")
    parser.add_argument("--refresh-interval", type=int, default=21600, help="无 IP 变化时刷新 IPOK 风险数据的秒数，默认 21600（6 小时）")
    parser.add_argument("--threshold", type=float, default=10, help="风险告警阈值，默认 10（严格大于时告警）")
    parser.add_argument("--timeout", type=int, default=20, help="单次请求超时秒数")
    parser.add_argument("--config", type=Path, default=Path.home() / ".config/ip-guardian/config.env")
    parser.add_argument("--once", action="store_true", help="只检查一次后退出")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
