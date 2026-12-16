import os
import sys
import time
import ctypes
import subprocess
import winreg
from datetime import datetime
import requests

CHECK_INTERVAL = 5

if getattr(sys, "frozen", False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

LOG_PATH = os.path.join(BASE_DIR, "auto_tz.log")
HOME_TZ_FILE = os.path.join(BASE_DIR, "home_tz.txt")

PREFERRED_ZONES = {
    "Europe/Helsinki": "FLE Standard Time",
    "Europe/Kyiv": "FLE Standard Time",
    "Europe/Amsterdam": "W. Europe Standard Time",
    "Europe/Berlin": "W. Europe Standard Time",
    "Europe/Paris": "Romance Standard Time",
    "Europe/Warsaw": "Central European Standard Time",
    "Europe/London": "GMT Standard Time",
    "Europe/Istanbul": "Turkey Standard Time",
    "Europe/Moscow": "Russian Standard Time",
    "Asia/Almaty": "West Asia Standard Time",
    "Asia/Yekaterinburg": "Ekaterinburg Standard Time",
    "America/New_York": "Eastern Standard Time",
    "America/Los_Angeles": "Pacific Standard Time",
}

COUNTRY_TO_TZ = {
    "FI": "FLE Standard Time",
    "EE": "FLE Standard Time",
    "LV": "FLE Standard Time",
    "LT": "FLE Standard Time",
    "UA": "FLE Standard Time",
    "DE": "W. Europe Standard Time",
    "NL": "W. Europe Standard Time",
    "SE": "W. Europe Standard Time",
    "NO": "W. Europe Standard Time",
    "CH": "W. Europe Standard Time",
    "AT": "W. Europe Standard Time",
    "IT": "W. Europe Standard Time",
    "FR": "Romance Standard Time",
    "ES": "Romance Standard Time",
    "BE": "Romance Standard Time",
    "PL": "Central European Standard Time",
    "CZ": "Central European Standard Time",
    "GB": "GMT Standard Time",
    "IE": "GMT Standard Time",
    "TR": "Turkey Standard Time",
    "RU": "Russian Standard Time",
    "KZ": "West Asia Standard Time",
    "AE": "Arabian Standard Time",
    "US": "Eastern Standard Time",
    "CA": "Eastern Standard Time",
    "JP": "Tokyo Standard Time",
    "SG": "Singapore Standard Time",
    "HK": "China Standard Time",
}

IP_CHECKERS = [
    ("https://api.ipify.org", "text"),
    ("http://checkip.amazonaws.com", "text"),
    ("https://ipinfo.io/ip", "text"),
    ("https://ipv4.icanhazip.com", "text"),
    ("https://v4.ident.me", "text"),
    ("https://1.1.1.1/cdn-cgi/trace", "cf"),
]

GEO_PROVIDERS = [
    {"url": "https://ipwho.is/", "type": "ipwho"},
    {"url": "https://ipapi.co/json/", "type": "ipapi"},
    {"url": "https://api.ip.sb/geoip", "type": "ipsb"},
]


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def show_error_popup(text: str):
    ctypes.windll.user32.MessageBoxW(0, text, "AutoTimezoneVPN — Ошибка запуска", 0x10)


def log(msg: str):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except Exception:
        pass


def run_silent(cmd: list):
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def get_current_win_tz() -> str:
    res = run_silent(["tzutil", "/g"])
    tz = res.stdout.strip()
    return tz if tz else "Russian Standard Time"


def get_or_init_home_tz() -> str:
    """Читает домашний пояс из файла, а при первом запуске сохраняет текущий системный."""
    try:
        if os.path.exists(HOME_TZ_FILE):
            with open(HOME_TZ_FILE, "r", encoding="utf-8") as f:
                saved = f.read().strip()
                if saved:
                    return saved
    except Exception:
        pass

    current = get_current_win_tz()
    try:
        with open(HOME_TZ_FILE, "w", encoding="utf-8") as f:
            f.write(current)
    except Exception:
        pass
    return current


def load_windows_offset_map() -> dict:
    offset_map = {}
    reg_path = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Time Zones"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path) as key:
            count = winreg.QueryInfoKey(key)[0]
            for i in range(count):
                tz_name = winreg.EnumKey(key, i)
                with winreg.OpenKey(key, tz_name) as subkey:
                    tzi, _ = winreg.QueryValueEx(subkey, "TZI")
                    bias = int.from_bytes(tzi[:4], byteorder="little", signed=True)
                    utc_offset_min = -bias
                    if utc_offset_min not in offset_map:
                        offset_map[utc_offset_min] = tz_name
    except Exception as e:
        log(f"Ошибка чтения реестра: {e}")
    return offset_map


def get_current_ip():
    headers = {"User-Agent": "Mozilla/5.0", "Connection": "close"}
    for url, mode in IP_CHECKERS:
        try:
            resp = requests.get(url, headers=headers, timeout=3)
            if resp.status_code != 200:
                continue
            text = resp.text.strip()
            if mode == "cf":
                for line in text.splitlines():
                    if line.startswith("ip="):
                        return line.split("=", 1)[1].strip()
            elif mode == "text" and 7 <= len(text) <= 15:
                return text
        except Exception:
            continue
    return None


def is_domestic_internet_alive() -> bool:
    try:
        resp = requests.head(
            "https://ya.ru",
            headers={"User-Agent": "Mozilla/5.0", "Connection": "close"},
            timeout=3,
            allow_redirects=True,
        )
        return resp.status_code < 500
    except Exception:
        return False


def get_cloudflare_geo():
    try:
        resp = requests.get(
            "https://1.1.1.1/cdn-cgi/trace",
            headers={"User-Agent": "Mozilla/5.0", "Connection": "close"},
            timeout=3,
        )
        if resp.status_code == 200:
            ip, loc = None, None
            for line in resp.text.splitlines():
                if line.startswith("ip="):
                    ip = line.split("=", 1)[1].strip()
                elif line.startswith("loc="):
                    loc = line.split("=", 1)[1].strip().upper()
            return ip, loc
    except Exception:
        pass
    return None, None


def resolve_geo_tz(offset_map: dict, expected_ip: str):
    """Определяет таймзону и сверяет, что ответ пришел именно для expected_ip."""
    headers = {"User-Agent": "Mozilla/5.0", "Connection": "close"}
    for p in GEO_PROVIDERS:
        try:
            resp = requests.get(p["url"], headers=headers, timeout=4)
            if resp.status_code != 200:
                continue
            data = resp.json()

            resp_ip = data.get("ip")
            if resp_ip and "." in resp_ip and resp_ip != expected_ip:
                continue

            iana, offset_min = None, None
            if p["type"] == "ipwho":
                tz_obj = data.get("timezone", {})
                iana = tz_obj.get("id")
                off_sec = tz_obj.get("offset")
                if off_sec is not None:
                    offset_min = int(off_sec // 60)
            elif p["type"] == "ipapi":
                iana = data.get("timezone")
                utc_off = data.get("utc_offset")
                if utc_off and len(utc_off) == 5:
                    sign = 1 if utc_off[0] == "+" else -1
                    offset_min = sign * (int(utc_off[1:3]) * 60 + int(utc_off[3:5]))
            elif p["type"] == "ipsb":
                iana = data.get("timezone")
                off_sec = data.get("offset")
                if off_sec is not None:
                    offset_min = int(off_sec // 60)

            win_tz = PREFERRED_ZONES.get(iana)
            if not win_tz and offset_min is not None:
                win_tz = offset_map.get(offset_min)

            if win_tz:
                return win_tz, iana
        except Exception:
            continue

    cf_ip, country = get_cloudflare_geo()
    if country and country in COUNTRY_TO_TZ:
        if not cf_ip or "." not in cf_ip or cf_ip == expected_ip:
            return COUNTRY_TO_TZ[country], f"CF:{country}"

    return None, None


def set_win_tz(win_tz: str):
    if get_current_win_tz() == win_tz:
        return

    res = run_silent(["tzutil", "/s", win_tz])
    if res.returncode == 0:
        log(f"OK -> Часовой пояс изменен на: {win_tz}")
        run_silent(["w32tm", "/resync"])
    else:
        log(f"Ошибка tzutil: {res.stderr.strip()}")


def main():
    if not is_admin():
        show_error_popup(
            "Программу нужно запускать от имени Администратора "
            "(или через Планировщик заданий с наивысшими правами), "
            "иначе Windows запретит менять часовой пояс."
        )
        sys.exit(1)

    try:
        with open(LOG_PATH, "w", encoding="utf-8") as f:
            f.write("")
    except Exception:
        pass

    home_tz = get_or_init_home_tz()
    offset_map = load_windows_offset_map()
    ip_cache = {}
    last_ip = None
    fail_streak = 0
    log(f"Старт. Загружено поясов: {len(offset_map)}, домашний пояс: {home_tz}")

    while True:
        ip = get_current_ip()

        if ip:
            fail_streak = 0
            if ip != last_ip:
                log(f"Смена IP: {last_ip} -> {ip}")
                if ip in ip_cache:
                    win_tz = ip_cache[ip]
                    log(f"Из кэша -> {win_tz}")
                    set_win_tz(win_tz)
                    last_ip = ip
                else:
                    win_tz, source = resolve_geo_tz(offset_map, ip)
                    if win_tz:
                        log(f"Определено ({source}) -> {win_tz}")
                        ip_cache[ip] = win_tz
                        set_win_tz(win_tz)
                        last_ip = ip
                    else:
                        log(f"GeoIP недоступны для {ip}, временный откат на {home_tz}")
                        set_win_tz(home_tz)
                        last_ip = ip
        else:
            fail_streak += 1
            if fail_streak >= 2 and last_ip != "DIRECT_HOME":
                if is_domestic_internet_alive():
                    log(f"VPN отключен (зарубежные API недоступны), возврат на {home_tz}")
                    set_win_tz(home_tz)
                    last_ip = "DIRECT_HOME"

        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    main()