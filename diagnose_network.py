#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Диагностика сетевой ошибки отчёта МосБиржи на VPS.
Запуск: python3 /tmp/diagnose_network.py
Секреты не печатает: токен используется только для запросов getMe/getChat.
"""

import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


ENV_FILE = "/etc/moex-report.env"
UA = "Mozilla/5.0 (MOEX report bot)"


def read_env():
    values = {}
    try:
        with open(ENV_FILE, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    except OSError as e:
        print("ENV ERROR: {}".format(e))
    return values


def check_dns_tcp(host, port=443, timeout=6):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except Exception as e:
        print("DNS FAIL {}: {}: {}".format(host, type(e).__name__, e))
        return
    seen = set()
    for family, socktype, proto, _, sockaddr in infos:
        addr = sockaddr[0]
        if (family, addr) in seen:
            continue
        seen.add((family, addr))
        kind = "IPv6" if family == socket.AF_INET6 else "IPv4"
        s = socket.socket(family, socktype, proto)
        s.settimeout(timeout)
        started = time.monotonic()
        try:
            s.connect(sockaddr)
            print("TCP {:<16} [{:<39}] {:<4} OK   {:.2f}s".format(
                host, addr, kind, time.monotonic() - started))
        except Exception as e:
            print("TCP {:<16} [{:<39}] {:<4} FAIL {:.2f}s: {}".format(
                host, addr, kind, time.monotonic() - started, e))
        finally:
            s.close()


def check_http(label, url, timeout=35):
    print("HTTP {} ...".format(label), end=" ", flush=True)
    started = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(200)
            print("OK HTTP {} in {:.2f}s ({} bytes)".format(
                r.status, time.monotonic() - started, len(body)))
            return True
    except urllib.error.HTTPError as e:
        e.read(200)
        print("server answered HTTP {} in {:.2f}s (network OK)".format(
            e.code, time.monotonic() - started))
        return True
    except Exception as e:
        print("FAIL after {:.2f}s: {}: {}".format(
            time.monotonic() - started, type(e).__name__, e))
        return False


def telegram_api(env, method, params=None, timeout=35):
    token = env.get("TELEGRAM_TOKEN", "")
    if not token:
        print("TELEGRAM {}: токен не найден в {}".format(method, ENV_FILE))
        return False
    url = "https://api.telegram.org/bot{}/{}".format(token, method)
    data = None
    if params:
        data = urllib.parse.urlencode(params).encode("utf-8")
    print("TELEGRAM {} ...".format(method), end=" ", flush=True)
    started = time.monotonic()
    try:
        req = urllib.request.Request(
            url, data=data, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8"))
        print("OK in {:.2f}s, ok={}, result={}".format(
            time.monotonic() - started, body.get("ok"),
            json.dumps(body.get("result"), ensure_ascii=False)[:300]))
        return True
    except urllib.error.HTTPError as e:
        raw = e.read(500)
        try:
            body = json.loads(raw.decode("utf-8"))
            info = "HTTP {}, error_code={}, description={}".format(
                e.code, body.get("error_code"), body.get("description"))
        except Exception:
            info = "HTTP {}".format(e.code)
        print("FAIL in {:.2f}s: {}".format(time.monotonic() - started, info))
        return False
    except Exception as e:
        print("FAIL after {:.2f}s: {}: {}".format(
            time.monotonic() - started, type(e).__name__, e))
        return False


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    print("Python:", sys.version.split()[0], "| time:", time.strftime("%Y-%m-%d %H:%M:%S %Z"))
    print("\n=== 1. DNS и TCP-соединение (порт 443) ===")
    for host in ("iss.moex.com", "api.telegram.org"):
        check_dns_tcp(host)

    print("\n=== 2. HTTP-запросы без токена ===")
    check_http(
        "MOEX index",
        "https://iss.moex.com/iss/index.json",
    )
    check_http(
        "MOEX shares",
        "https://iss.moex.com/iss/engines/stock/markets/shares/boards/TQBR/"
        "securities.json?iss.meta=off&iss.only=marketdata&securities=SBER",
    )
    check_http(
        "MOEX futures list",
        "https://iss.moex.com/iss/engines/futures/markets/forts/securities.json"
        "?iss.meta=off&iss.only=securities",
    )
    check_http(
        "Telegram (dummy token)",
        "https://api.telegram.org/bot0:invalid/getMe",
    )

    print("\n=== 3. Проверка сохранённого токена (только getMe/getChat) ===")
    env = read_env()
    token = env.get("TELEGRAM_TOKEN", "")
    chat_id = env.get("CHAT_ID", "")
    print("ENV: TELEGRAM_TOKEN present: {}, length: {}; CHAT_ID present: {}, value: {}".format(
        bool(token), len(token), bool(chat_id), chat_id))
    if token and telegram_api(env, "getMe"):
        if chat_id:
            telegram_api(env, "getChat", {"chat_id": chat_id})


if __name__ == "__main__":
    main()
