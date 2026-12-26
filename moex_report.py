#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ежедневный отчёт по инструментам Московской биржи с отправкой в Telegram.
Запускается по расписанию (на VPS — systemd-таймером): 12:00 и 19:00 по Москве, только в будни.

Токен бота и CHAT_ID берутся только из переменных окружения TELEGRAM_TOKEN
и CHAT_ID. На VPS они задаются в файле /etc/moex-report.env (см. README).

Состав отчёта:
  - акции (цена, изменение %, объём);
  - индексы (значение, изменение %; объёма торгов у индексов нет);
  - нефтяные фьючерсы Brent и WTI (ближайший активный контракт).
"""

import datetime
import json
import os
import re
import socket
import sys
import urllib.error
import urllib.parse
import urllib.request

# ---------------- Настройки ----------------
# Секреты в коде не храним: только переменные окружения.
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
CHAT_ID = os.environ.get("CHAT_ID", "").strip()

# Москва живёт в UTC+3 круглый год (с 2014 года). Фиксированный сдвиг не зависит
# от часового пояса сервера и от наличия пакета tzdata.
MSK = datetime.timezone(datetime.timedelta(hours=3), "MSK")

# Если основной адрес Telegram недоступен (например, с российского VPS),
# повторяем отправку на резервный IP Telegram Bot API. TLS-сертификат при этом
# по-прежнему проверяется для имени api.telegram.org. Пустое значение отключает
# резервный маршрут.
TELEGRAM_API_HOST = "api.telegram.org"
TELEGRAM_API_FALLBACK_IP = os.environ.get(
    "TELEGRAM_API_FALLBACK_IP", "149.154.167.220").strip()

SHARES = [
    ("SBER", "Сбер"),
    ("NVTK", "НОВАТЭК"),
    ("TATN", "Татнефть"),
    ("ROSN", "Роснефть"),
    ("GAZP", "Газпром"),
    ("GMKN", "Норникель"),
    ("YDEX", "Яндекс"),
]

INDICES = [
    ("IMOEX2", "Индекс МосБиржи"),
    ("RGBI", "Индекс гос. облигаций RGBI"),
]

# Нефтяные фьючерсы: (метка, regex по SHORTNAME контракта).
# "BR-11.26" = Brent, "WTI-10.26" = WTI; мини-версии BRM отсекаются.
FUTURES = [
    ("Brent", r"^BR-\d{1,2}\.\d{2}$"),
    ("WTI", r"^WTI-\d{1,2}\.\d{2}$"),
]

ISS = "https://iss.moex.com/iss"
UA = "Mozilla/5.0 (MOEX report bot)"

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "moex_report.log")


def log(msg):
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write("{} {}\n".format(datetime.datetime.now(MSK).isoformat(), msg))
    except Exception:
        pass


def fetch_json(url, post_data=None):
    if post_data is None:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
    else:
        req = urllib.request.Request(url, data=post_data, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def fetch_json_via_ip(url, host, ip, post_data=None):
    """То же, что fetch_json, но для host соединяемся с указанным IP.

    Имя host остаётся в URL, поэтому проверка TLS-сертификата и Host-заголовок
    не меняются. Подмена DNS действует только на время запроса.
    """
    original_getaddrinfo = socket.getaddrinfo

    def getaddrinfo_for_host(requested_host, port, *args, **kwargs):
        if requested_host == host:
            return original_getaddrinfo(ip, port, *args, **kwargs)
        return original_getaddrinfo(requested_host, port, *args, **kwargs)

    socket.getaddrinfo = getaddrinfo_for_host
    try:
        return fetch_json(url, post_data=post_data)
    finally:
        socket.getaddrinfo = original_getaddrinfo


def block_cols(block):
    return {name: i for i, name in enumerate(block.get("columns", []))}


def fmt(x, dec=2):
    if x is None:
        return "—"
    return "{:,.{d}f}".format(x, d=dec).replace(",", " ").replace(".", ",")


def fmt_compact(x, dec=2):
    if x is None:
        return "—"
    a = abs(x)
    if a >= 1e9:
        return "{:.{d}f} млрд".format(x / 1e9, d=dec).replace(".", ",")
    if a >= 1e6:
        return "{:.{d}f} млн".format(x / 1e6, d=dec).replace(".", ",")
    if a >= 1e3:
        return "{:.1f} тыс".format(x / 1e3).replace(".", ",")
    return "{:.0f}".format(x)


def signed(x, dec=2):
    if x is None:
        return "—"
    return "{:+.{d}f}".format(x, d=dec).replace(".", ",")


def send_telegram(text):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        raise RuntimeError("Не заданы переменные окружения TELEGRAM_TOKEN и/или CHAT_ID")
    url = "https://{}/bot{}/sendMessage".format(TELEGRAM_API_HOST, TELEGRAM_TOKEN)
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    try:
        return fetch_json(url, post_data=data)
    except urllib.error.HTTPError:
        # Сервер ответил (например, 401 из-за неверного токена) — сеть работает.
        raise
    except Exception as primary_error:
        if not TELEGRAM_API_FALLBACK_IP:
            raise
        log("Основной адрес Telegram недоступен ({}); пробую резервный IP {}".format(
            primary_error, TELEGRAM_API_FALLBACK_IP))
        try:
            result = fetch_json_via_ip(
                url, TELEGRAM_API_HOST, TELEGRAM_API_FALLBACK_IP, post_data=data)
        except Exception as fallback_error:
            log("Резервный IP Telegram тоже недоступен: {}".format(fallback_error))
            raise fallback_error from primary_error
        log("Отправка через резервный IP Telegram удалась")
        return result


def get_shares():
    secids = ",".join(s[0] for s in SHARES)
    url = "{}/engines/stock/markets/shares/boards/TQBR/securities.json".format(ISS)
    url += "?iss.meta=off&iss.only=marketdata&securities=" + secids
    data = fetch_json(url)
    md = data.get("marketdata", {})
    cols = block_cols(md)
    rows = {r[cols["SECID"]]: r for r in md.get("data", [])}

    data_dt = None
    if "SBER" in rows:
        s = rows["SBER"][cols["SYSTIME"]]
        try:
            data_dt = datetime.datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
        except (ValueError, TypeError):
            data_dt = None

    out = []
    for secid, name in SHARES:
        r = rows.get(secid)
        if not r:
            out.append((name, secid, None, None, None, None))
            continue
        out.append((
            name, secid,
            r[cols["LAST"]],
            r[cols["LASTCHANGEPRCNT"]],
            r[cols["VOLTODAY"]],
            r[cols["VALTODAY"]],
        ))
    return out, data_dt


def get_indices():
    secids = ",".join(s[0] for s in INDICES)
    url = "{}/engines/stock/markets/index/boards/SNDX/securities.json".format(ISS)
    url += "?iss.meta=off&iss.only=marketdata&securities=" + secids
    data = fetch_json(url)
    md = data.get("marketdata", {})
    cols = block_cols(md)
    rows = {r[cols["SECID"]]: r for r in md.get("data", [])}

    out = []
    for secid, name in INDICES:
        r = rows.get(secid)
        if not r:
            out.append((name, secid, None, None))
            continue
        out.append((name, secid, r[cols["CURRENTVALUE"]], r[cols["LASTCHANGEPRC"]]))
    return out


def resolve_futures():
    url = "{}/engines/futures/markets/forts/securities.json".format(ISS)
    url += "?iss.meta=off&iss.only=securities"
    data = fetch_json(url)
    sec = data.get("securities", {})
    cols = block_cols(sec)
    today = datetime.datetime.now(MSK).date()

    result = {}
    for label, pattern in FUTURES:
        pat = re.compile(pattern)
        cands = []
        for r in sec.get("data", []):
            sn = r[cols["SHORTNAME"]]
            if pat.match(sn):
                ltd = r[cols["LASTTRADEDATE"]]
                try:
                    d = datetime.date.fromisoformat(ltd)
                except (ValueError, TypeError):
                    continue
                cands.append((d, sn, r[cols["SECID"]]))
        cands.sort()
        chosen = None
        for d, sn, secid in cands:
            if d >= today:
                chosen = (sn, secid)
                break
        if chosen is None and cands:
            chosen = (cands[-1][1], cands[-1][2])
        result[label] = chosen
    return result


def get_future_marketdata(secid):
    url = "{}/engines/futures/markets/forts/boards/RFUD/securities/{}.json".format(ISS, secid)
    url += "?iss.meta=off&iss.only=marketdata"
    data = fetch_json(url)
    md = data.get("marketdata", {})
    cols = block_cols(md)
    rows = md.get("data", [])
    if not rows:
        return None
    r = rows[0]
    return {
        "last": r[cols["LAST"]],
        "chg": r[cols["LASTCHANGEPRCNT"]],
        "vol": r[cols["VOLTODAY"]],
        "val": r[cols["VALTODAY"]],
    }


def main():
    today = datetime.datetime.now(MSK).date()
    shares, data_dt = get_shares()
    indices = get_indices()
    fut_res = resolve_futures()

    lines = ["📊 <b>МосБиржа — сводка</b>"]
    if data_dt is not None:
        if data_dt.date() < today:
            lines.append("⚠ Данные за последнюю торговую сессию: {} МСК".format(
                data_dt.strftime("%d.%m.%Y %H:%M")))
        else:
            lines.append("Данные на {} МСК".format(data_dt.strftime("%d.%m.%Y %H:%M")))

    lines.append("")
    lines.append("<b>Акции</b>")
    for name, secid, last, chg, vol, val in shares:
        if last is None:
            lines.append("• {} (<code>{}</code>): н/д".format(name, secid))
            continue
        lines.append(
            "• {} (<code>{}</code>): {} ₽  {}%  · об. {} шт / {} ₽".format(
                name, secid, fmt(last), signed(chg), fmt_compact(vol), fmt_compact(val)))

    lines.append("")
    lines.append("<b>Индексы</b>")
    for name, secid, cur, chg in indices:
        if cur is None:
            lines.append("• {} (<code>{}</code>): н/д".format(name, secid))
            continue
        lines.append(
            "• {} (<code>{}</code>): {}  {}%".format(name, secid, fmt(cur), signed(chg)))

    lines.append("")
    lines.append("<b>Нефть (фьючерсы)</b>")
    for label, _ in FUTURES:
        chosen = fut_res.get(label)
        if not chosen:
            lines.append("• {}: н/д".format(label))
            continue
        sn, secid = chosen
        m = get_future_marketdata(secid)
        if not m:
            lines.append("• {} (<code>{}</code>): н/д".format(label, sn))
            continue
        lines.append(
            "• {} (<code>{}</code>): {} $  {}%  · об. {} конт / {} ₽".format(
                label, sn, fmt(m["last"]), signed(m["chg"]),
                fmt_compact(m["vol"]), fmt_compact(m["val"])))

    lines.append("")
    lines.append("Источник: Мосбиржа (ISS API)")
    text = "\n".join(lines)
    send_telegram(text)
    log("Отчёт отправлен в Telegram")


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    log("Запуск")
    try:
        main()
        print("OK")
    except Exception as e:
        print("ERROR:", e)
        log("Ошибка: {}".format(e))
        try:
            send_telegram("⚠ Не удалось сформировать отчёт МосБиржи: {}".format(e))
        except Exception:
            pass
        sys.exit(1)
