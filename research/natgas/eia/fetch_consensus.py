"""Investing.com, событие 386 (EIA Natural Gas Storage): история Actual/Forecast(консенсус)/Previous."""
from playwright.sync_api import sync_playwright
import re, json, time, csv
rows, ts = {}, "2026-11-30 15:30:00"
with sync_playwright() as p:
    b = p.chromium.connect_over_cdp("http://localhost:29229"); pg = b.contexts[0].new_page()
    pg.goto("https://www.investing.com/economic-calendar/natural-gas-storage-386", timeout=90000, wait_until="domcontentloaded"); pg.wait_for_timeout(5000)
    for it in range(400):
        r = pg.evaluate("""async(ts)=>{const f=new URLSearchParams({eventID:'616000',event_attr_ID:'386',event_timestamp:ts,is_speech:'0'});
          const x=await fetch('/economic-calendar/more-history',{method:'POST',headers:{'X-Requested-With':'XMLHttpRequest','Content-Type':'application/x-www-form-urlencoded'},body:f}); return await x.text()}""", ts)
        h = json.loads(r).get("historyRows", "")
        new = 0
        for m in re.finditer(r'event_timestamp="([^"]+)">(.*?)</tr>', h, re.S):
            cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", m.group(2), re.S)]
            if m.group(1) not in rows: rows[m.group(1)] = cells[2:5]; new += 1
        if not new: break
        ts = min(rows)
        if ts < "2009-12-01": break
        time.sleep(1.0)
    pg.close()
with open("consensus_investing.csv", "w", newline="") as f:
    w = csv.writer(f); w.writerow(["ts_gmt", "actual", "forecast", "previous"])
    for k in sorted(rows): w.writerow([k] + rows[k])
print(len(rows), min(rows), max(rows))
