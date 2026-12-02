#!/usr/bin/env python3
"""Verified regional fundamentals + same-day extended-hours research screener."""
import argparse, datetime as dt, html, json, os, sys, time
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

ROOT=Path(__file__).resolve().parents[1]
CFG=json.loads((ROOT/"config/regions.json").read_text())
API="https://financialmodelingprep.com/stable"
POLY="https://api.polygon.io"
TODAY_UTC=dt.datetime.now(dt.timezone.utc)
FMP=os.getenv("FMP_API_KEY","").strip()
POLY_KEY=os.getenv("POLYGON_API_KEY","").strip()
S=requests.Session(); S.headers.update({"User-Agent":"GlobalStockScreener/1.0"})
LIMITS=[]
FMP_BLOCKED=False

def get_json(url, params=None, timeout=25):
    try:
        r=S.get(url,params=params,timeout=timeout); r.raise_for_status()
        return r.json()
    except Exception as e:
        global FMP_BLOCKED
        status=getattr(getattr(e,"response",None),"status_code",None)
        if status in (402,403) and "financialmodelingprep.com" in url: FMP_BLOCKED=True
        LIMITS.append(f"API request failed ({url.split('?')[0]}): {type(e).__name__}"+(f" HTTP {status}" if status else "")+"; details redacted to protect API keys.")
        return None

def fmp(path, params):
    if not FMP: return None
    p=dict(params or {}); p["apikey"]=FMP
    return get_json(API+"/"+path.lstrip("/"),p)

def poly(path,params=None):
    if not POLY_KEY:return None
    p=dict(params or {});p["apiKey"]=POLY_KEY
    return get_json(POLY+"/"+path.lstrip("/"),p)

def as_float(v):
    try:
        if v is None or v=="" or v=="N/A":return None
        return float(v)
    except (ValueError,TypeError):return None

def date_val(v):
    try:return dt.date.fromisoformat(str(v)[:10])
    except Exception:return None

def candidates(region, spec):
    # FMP's paid screener is optional. A maintained seed universe allows a no-key run.
    found={}
    if FMP:
        for country in spec["countries"]:
            if FMP_BLOCKED: break
            rows=fmp("company-screener",{"marketCapMoreThan":2000000000,"country":country,"limit":1000,"isEtf":"false","isFund":"false"})
            if isinstance(rows,list):
                for x in rows:
                    sym=x.get("symbol"); name=x.get("companyName") or x.get("name")
                    if sym and name: found[(x.get("cik") or x.get("companyName") or sym).lower()]=(x|{"symbol":sym,"companyName":name,"country":country})
            time.sleep(.08)
    if found:return list(found.values())
    seed=json.loads((ROOT/"config/free_universe.json").read_text()).get(region,[])
    return [{"symbol":x[0],"companyName":x[1],"country":x[2],"exchange":x[3]} for x in seed]

def latest_quarter(symbol):
    inc=fmp("income-statement",{"symbol":symbol,"period":"quarter","limit":8})
    if not isinstance(inc,list) or not inc:return None
    inc=sorted(inc,key=lambda x:str(x.get("date","")),reverse=True)
    for q in inc:
        rev=as_float(q.get("revenue")); prev=as_float(q.get("revenue") if False else None)
        d=date_val(q.get("date"))
        if rev is None or not d:continue
        # Find comparable quarter one year earlier by fiscal period date.
        old=next((x for x in inc if date_val(x.get("date")) and abs((date_val(x["date"])-d).days-365)<=20),None)
        if old is None:continue
        oldrev=as_float(old.get("revenue"))
        if oldrev is None or oldrev<=0:continue
        yoy=(rev/oldrev-1)*100
        return {"date":str(d),"revenue":rev,"revenue_yoy_pct":yoy,"reported_eps":as_float(q.get("eps") if q.get("eps") is not None else q.get("epsdiluted")),"period":q.get("period"),"year":q.get("calendarYear")}
    return None

def earnings_data(symbol, quarter_date):
    # FMP earnings endpoint supplies reported EPS and estimate when available.
    rows=fmp("earnings",{"symbol":symbol,"limit":12})
    if not isinstance(rows,list):return None
    target=date_val(quarter_date)
    for e in rows:
        d=date_val(e.get("date") or e.get("reportedDate"))
        if d and target and abs((d-target).days)<=45:
            actual=as_float(e.get("epsActual")); consensus=as_float(e.get("epsEstimated") if e.get("epsEstimated") is not None else e.get("epsEstimate"))
            if actual is not None and consensus is not None:return {"actual":actual,"consensus":consensus,"announcement_date":str(d)}
    return None

def yahoo_fundamental_screen(region):
    """Free-data fallback using Yahoo Finance; coverage and analyst estimates vary."""
    try: import yfinance as yf
    except ImportError:
        LIMITS.append("Free fallback unavailable: install yfinance (requirements.txt)."); return [],0
    passed=[]; excluded=0
    for co in candidates(region,CFG[region]):
        symbol=co["symbol"]
        try:
            t=yf.Ticker(symbol); info=t.get_info()
            cap=as_float(info.get("marketCap"))
            stmt=t.quarterly_income_stmt
            revrow=next((r for r in stmt.index if str(r).lower() in ("total revenue","operating revenue")),None)
            revs=[] if revrow is None else [as_float(v) for v in stmt.loc[revrow].tolist()]
            dates=list(stmt.columns)
            q=None
            if revrow is not None:
                for i in range(min(len(revs),len(dates))):
                    curdate=date_val(dates[i]); cur=revs[i]
                    if cur is None or curdate is None:continue
                    prior=next((revs[j] for j,d in enumerate(dates) if j!=i and date_val(d) and abs((date_val(d)-curdate).days-365)<=25 and revs[j] is not None),None)
                    if prior and prior>0:
                        q={"date":str(curdate),"revenue":cur,"revenue_yoy_pct":(cur/prior-1)*100};break
            earnings=t.get_earnings_dates(limit=8)
            e=None
            target=date_val(q["date"]) if q else None
            if earnings is not None and len(earnings) and target:
                for _,row in earnings.iterrows():
                    actual=as_float(row.get("Reported EPS")); estimate=as_float(row.get("EPS Estimate"))
                    stamp=row.name
                    stamp_date=date_val(stamp)
                    # Match the earnings event to the fiscal quarter being screened.
                    if stamp_date and abs((stamp_date-target).days)<=75 and actual is not None and estimate is not None and actual>estimate:
                        e={"actual":actual,"consensus":estimate,"announcement_date":str(stamp_date)};break
            if cap is None or cap<2e9 or not q or q["revenue_yoy_pct"]<10 or not e:
                excluded+=1;continue
            beat=(e["actual"]-e["consensus"])/abs(e["consensus"])*100 if e["consensus"] else None
            if beat is None:excluded+=1;continue
            passed.append({"id":symbol.lower(),"ticker":symbol,"name":co.get("companyName") or info.get("shortName"),"exchange":co.get("exchange") or info.get("exchange"),"country":co.get("country"),"market_cap_usd":cap,"quarter_date":q["date"],"quarter_revenue":q["revenue"],"revenue_yoy_pct":q["revenue_yoy_pct"],"actual_eps":e["actual"],"consensus_eps":e["consensus"],"eps_beat_pct":beat,"earnings_date":e["announcement_date"],"source":"Yahoo Finance (unofficial free data)"})
        except Exception as err:
            LIMITS.append(f"Yahoo data unavailable for {symbol}: {type(err).__name__}; skipped.")
        time.sleep(.35)
    return passed,excluded

def fundamental_screen(region,spec):
    if not FMP or FMP_BLOCKED:
        LIMITS.append("Using Yahoo Finance free fallback and curated seed tickers; global coverage and EPS estimates are not guaranteed.")
        return yahoo_fundamental_screen(region)
    eligible=[]; excluded=0
    for co in candidates(region,spec):
        if FMP_BLOCKED: break
        symbol=co["symbol"]
        cap=as_float(co.get("marketCap"))
        q=latest_quarter(symbol)
        if cap is None or cap<2e9 or not q or q["revenue_yoy_pct"]<10 or q["reported_eps"] is None:
            excluded+=1;continue
        e=earnings_data(symbol,q["date"])
        if not e or e["actual"]<=e["consensus"]:
            excluded+=1;continue
        consensus=e["consensus"]
        beat=(e["actual"]-consensus)/abs(consensus)*100 if consensus else None
        if beat is None:excluded+=1;continue
        eligible.append({"id":str(co.get("cik") or co.get("companyName") or symbol).lower(),"ticker":symbol,"name":co.get("companyName"),"exchange":co.get("exchangeShortName") or co.get("exchange"),"country":co.get("country"),"market_cap_usd":cap,"quarter_date":q["date"],"quarter_revenue":q["revenue"],"revenue_yoy_pct":q["revenue_yoy_pct"],"actual_eps":e["actual"],"consensus_eps":consensus,"eps_beat_pct":beat,"earnings_date":e["announcement_date"],"source":"FMP"})
        time.sleep(.05)
    if not eligible:
        LIMITS.append("FMP returned no verified qualifying rows; retrying with the free Yahoo Finance fallback.")
        return yahoo_fundamental_screen(region)
    return eligible,excluded

def after_hours(symbol, region, spec, day):
    tz=ZoneInfo(spec["timezone"]); localdate=dt.date.fromisoformat(day)
    start=dt.datetime.combine(localdate,dt.time(0),tz).astimezone(dt.timezone.utc)
    end=dt.datetime.combine(localdate+dt.timedelta(days=1),dt.time(0),tz).astimezone(dt.timezone.utc)
    # Regular close from daily aggregate; extended-hours bars are filtered to local time after official close.
    daily=poly(f"v1/open-close/{symbol}/{day}",{"adjusted":"true"})
    close=as_float(daily.get("close")) if isinstance(daily,dict) and daily.get("status")=="OK" else None
    ag=poly(f"v2/aggs/ticker/{symbol}/range/1/minute/{int(start.timestamp()*1000)}/{int(end.timestamp()*1000)}",{"adjusted":"true","sort":"desc","limit":50000})
    if close is None or not isinstance(ag,dict) or not ag.get("results"):return {"close":close,"ah":None,"pct":None,"observed_at":None,"status":"No verified close or extended-hours trade"}
    close_time=dt.time.fromisoformat(spec["close"])
    bars=[]
    for b in ag["results"]:
        stamp=dt.datetime.fromtimestamp(b["t"]/1000,dt.timezone.utc).astimezone(tz)
        if stamp.date()==localdate and stamp.time()>close_time and as_float(b.get("c")) is not None:
            bars.append((stamp,as_float(b["c"])))
    if not bars:return {"close":close,"ah":None,"pct":None,"observed_at":None,"status":"No after-hours minute trade returned"}
    stamp,ah=max(bars,key=lambda x:x[0])
    pct=(ah/close-1)*100 if close else None
    return {"close":close,"ah":ah,"pct":pct,"observed_at":stamp.isoformat(),"status":"Observed extended-hours minute aggregate"}

def yahoo_after_hours(symbol,spec,day):
    """Free Yahoo chart fallback; extended-hours bars are best-effort, not guaranteed."""
    try:
        import yfinance as yf
        hist=yf.Ticker(symbol).history(period="2d",interval="1m",prepost=True,auto_adjust=False)
        if hist is None or hist.empty:return {"close":None,"ah":None,"pct":None,"observed_at":None,"status":"Yahoo returned no intraday bars"}
        tz=ZoneInfo(spec["timezone"]); frame=hist.copy()
        idx=frame.index
        if getattr(idx,"tz",None) is None: frame.index=idx.tz_localize("UTC")
        else: frame.index=idx.tz_convert("UTC")
        frame=frame[frame.index.tz_convert(tz).date==dt.date.fromisoformat(day)]
        if frame.empty:return {"close":None,"ah":None,"pct":None,"observed_at":None,"status":"No Yahoo bars for local market date"}
        local=frame.index.tz_convert(tz); close_time=dt.time.fromisoformat(spec["close"])
        regular=frame[local.time<=close_time]
        extended=frame[local.time>close_time]
        if regular.empty or extended.empty:return {"close":None,"ah":None,"pct":None,"observed_at":None,"status":"Yahoo extended-hours bars unavailable"}
        close=as_float(regular.iloc[-1]["Close"]); ah=as_float(extended.iloc[-1]["Close"])
        pct=(ah/close-1)*100 if close else None
        return {"close":close,"ah":ah,"pct":pct,"observed_at":str(extended.index[-1].tz_convert(tz)),"status":"Yahoo extended-hours estimate (unofficial)"}
    except Exception as err:
        LIMITS.append(f"Yahoo intraday unavailable for {symbol}: {type(err).__name__}; skipped.")
        return {"close":None,"ah":None,"pct":None,"observed_at":None,"status":"Yahoo intraday data unavailable"}

def safe_write(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(obj,indent=2,ensure_ascii=False,default=str))

def render_report(report):
    rows=[]
    def tr(stocks,cls):
        for x in stocks:
            rows.append(f'<tr class="{cls}"><td>{html.escape(x.get("ticker",""))}</td><td>{html.escape(x.get("name",""))}</td><td>{fmt(x.get("close"))}</td><td>{fmt(x.get("ah"))}</td><td>{fmt(x.get("pct"),"%")}</td><td>{html.escape(x.get("status",""))}</td><td>{html.escape(x.get("observed_at","") or "N/A")}</td></tr>')
    tr(report.get("gainers",[]),"gain");tr(report.get("losers",[]),"loss");tr(report.get("neutral",[]),"neutral")
    body="".join(rows) or '<tr><td colspan="7">No verified after-hours observations for this report.</td></tr>'
    list1="".join(f'<tr><td>{html.escape(x.get("ticker",""))}</td><td>{html.escape(x.get("name",""))}</td><td>{html.escape(x.get("exchange","") or "")}</td><td>{html.escape(x.get("country","") or "")}</td><td>{fmt(x.get("market_cap_usd"))}</td><td>{fmt(x.get("quarter_revenue"))}</td><td>{fmt(x.get("revenue_yoy_pct"),"%")}</td><td>{fmt(x.get("actual_eps"))}</td><td>{fmt(x.get("consensus_eps"))}</td><td>{fmt(x.get("eps_beat_pct"),"%")}</td><td>{html.escape(x.get("earnings_date","") or "")}</td><td>{html.escape(x.get("check_date","") or "")}</td></tr>' for x in report.get("list1",[])) or '<tr><td colspan="12">No verified qualifying companies.</td></tr>'
    return f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{html.escape(report['region_label'])} screener</title><style>body{{font:15px system-ui;max-width:1200px;margin:2rem auto;padding:0 1rem;color:#17212b}}table{{border-collapse:collapse;width:100%}}th,td{{padding:.65rem;border-bottom:1px solid #ddd;text-align:left}}th{{background:#f4f6f8}}.gain{{color:#16753a;background:#edf8f0}}.loss{{color:#b42318;background:#fff0ef}}.neutral{{color:#555}}small{{color:#666}}</style><h1>{html.escape(report['region_label'])}</h1><p>Updated: {html.escape(report['updated_at'])} | Qualified universe: {report['qualified_count']} | Gainers ≥5%: {len(report.get('gainers',[]))} | Losers ≤-5%: {len(report.get('losers',[]))}</p><p><small>Sources: optional FMP/Polygon paid endpoints; Yahoo Finance free fallback where available. Research only.</small></p><h2>List 1 — Verified qualifying companies (neutral marked *)</h2><table><thead><tr><th>Ticker</th><th>Company</th><th>Exchange</th><th>Country</th><th>Market cap USD</th><th>Quarter revenue</th><th>Revenue YoY</th><th>Actual EPS</th><th>Consensus EPS</th><th>EPS beat</th><th>Announcement date</th><th>Checked</th></tr></thead><tbody>{list1}</tbody></table><h2>Lists 2 and 3 — After-hours moves</h2><table><thead><tr><th>Ticker</th><th>Company</th><th>Regular close</th><th>After-hours</th><th>Change</th><th>Data status</th><th>Observed at</th></tr></thead><tbody>{body}</tbody></table><h2>Data limitations</h2><ul>{''.join('<li>'+html.escape(x)+'</li>' for x in report.get('limitations',[]))}</ul></html>"""

def fmt(v,suffix=""):
    return "N/A" if v is None else f"{v:,.2f}{suffix}"

def dashboard():
    files=sorted((ROOT/"reports").glob("*/*.json"),reverse=True) if (ROOT/"reports").exists() else []
    latest={}
    history=[]
    for p in files:
        try:
            r=json.loads(p.read_text());region=r.get("region")
            history.append((p,r))
            if region not in latest or r.get("updated_at","")>latest[region][1].get("updated_at",""):latest[region]=(p,r)
        except Exception:continue
    sections=[]
    for region,label in [("us","United States"),("europe","Europe"),("asia","Asia")]:
        if region in latest:
            p,r=latest[region];rel=p.with_suffix(".html").relative_to(ROOT).as_posix()
            sections.append(f'<section><h2>{label}</h2><p>Updated: {html.escape(r.get("updated_at","N/A"))}</p><p>Qualifying: {r.get("qualified_count",0)} | Gainers ≥5%: {len(r.get("gainers",[]))} | Losers ≤-5%: {len(r.get("losers",[]))}</p><p><a href="{html.escape(rel)}">Open latest regional report</a></p><p>{len(r.get("limitations",[]))} data limitation(s) recorded.</p></section>')
        else:sections.append(f'<section><h2>{label}</h2><p>No report has been generated yet. Configure provider API keys and wait for the next local market window.</p></section>')
    links=[]
    for p,r in history[:180]:
        rel=p.with_suffix(".html").relative_to(ROOT).as_posix();label=f'{r.get("updated_at","")} — {r.get("region_label",r.get("region",""))} / {r.get("mode","")}'
        links.append(f'<li><a href="{html.escape(rel)}">{html.escape(label)}</a></li>')
    out=f"""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>Global Stock Screener</title><style>body{{font:16px system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#182230}}section{{padding:1rem;border:1px solid #ddd;border-radius:12px;margin:1rem 0}}a{{color:#2457a7}}small{{color:#667}}</style><h1>Automated Global Stock Screener</h1><p>Regional research dashboard. Latest snapshots and historical reports are preserved in this repository. Timestamps are local to the market region.</p>{''.join(sections)}<h2>Historical reports</h2><ul>{''.join(links) or '<li>No reports generated yet.</li>'}</ul><p><small>Sources: optional FMP/Polygon paid endpoints and Yahoo Finance free fallback. Market data availability and limitations are recorded in each report. Research only; no trading recommendations.</small></p></html>"""
    p=ROOT/"docs/index.html";p.parent.mkdir(parents=True,exist_ok=True);p.write_text(out,encoding="utf-8")

def run(region,mode):
    spec=CFG[region];tz=ZoneInfo(spec["timezone"]);now=dt.datetime.now(tz);day=now.date().isoformat()
    report={"region":region,"region_label":spec["label"],"updated_at":now.isoformat(),"market_date":day,"mode":mode,"sources":["Financial Modeling Prep (optional)","Yahoo Finance free fallback","Polygon/Massive (optional)"],"limitations":[],"qualified_count":0,"list1":[],"gainers":[],"losers":[],"neutral":[]}
    if not FMP:report["limitations"].append("FMP_API_KEY missing; using Yahoo Finance free fallback where data is available.")
    if not POLY_KEY:report["limitations"].append("POLYGON_API_KEY missing; after-hours observations unavailable.")
    # Fundamental refresh is performed on premarket/all; after-hours mode reuses last verified universe.
    universe_path=ROOT/"data/universe"/(region+".json")
    if mode in ("all","premarket"):
        eligible,excluded=fundamental_screen(region,spec)
        safe_write(universe_path,{"updated_at":now.isoformat(),"companies":eligible,"excluded_unverified_or_failed":excluded})
        state_path=ROOT/"data/state"/(region+".json");changes_path=ROOT/"data/state"/(region+"-changes.jsonl");old={}
        if state_path.exists():
            try:old={x["id"]:x for x in json.loads(state_path.read_text()).get("companies",[])}
            except Exception:old={}
        new={x["id"]:x for x in eligible}
        changes={"entered":[new[k] for k in new.keys()-old.keys()],"left":[old[k] for k in old.keys()-new.keys()],"updated_at":now.isoformat()}
        state_path.parent.mkdir(parents=True,exist_ok=True)
        with changes_path.open("a") as f:f.write(json.dumps(changes,ensure_ascii=False)+"\n")
        safe_write(state_path.with_suffix(".json"),{"companies":eligible,"last_changes":changes})
    else:
        eligible=json.loads(universe_path.read_text()).get("companies",[]) if universe_path.exists() else []
        if not eligible:report["limitations"].append("No previously verified List 1 universe available.")
    report["qualified_count"]=len(eligible)
    for co in eligible:
        item=co.copy();item.update({"check_date":day,"marked_neutral":True})
        if mode in ("all","afterhours") and POLY_KEY:
            ah=after_hours(co["ticker"],region,spec,day);item.update(ah)
        elif mode in ("all","afterhours"):
            item.update(yahoo_after_hours(co["ticker"],spec,day))
        else:item.update({"close":None,"ah":None,"pct":None,"observed_at":None,"status":"After-hours not checked in this run"})
        pct=item.get("pct")
        if pct is not None and pct>=5:report["gainers"].append(item)
        elif pct is not None and pct<=-5:report["losers"].append(item)
        else:item["ticker"]=item["ticker"]+"*";report["neutral"].append(item)
        report["list1"].append(item)
    report["list1"].sort(key=lambda x:(x.get("pct") is None or abs(x.get("pct") or 0)<5,-(x.get("pct") or 0)))
    report["gainers"].sort(key=lambda x:x["pct"],reverse=True)
    report["losers"].sort(key=lambda x:x["pct"])
    report["limitations"].extend(LIMITS)
    if now.weekday()>=5:report["limitations"].append("Local market weekend; no new regular-session close expected.")
    if not report["gainers"] and not report["losers"]:report["limitations"].append("No verified ±5% extended-hours moves available.")
    base=ROOT/"reports"/day;base.mkdir(parents=True,exist_ok=True)
    safe_write(base/f"{region}-{mode}.json",report)
    (base/f"{region}-{mode}.html").write_text(render_report(report),encoding="utf-8")
    safe_write(ROOT/"data/universe"/(region+".json"),{"updated_at":now.isoformat(),"companies":eligible})
    return report

def auto_mode(region):
    spec=CFG[region];tz=ZoneInfo(spec["timezone"]);now=dt.datetime.now(tz)
    opening=dt.datetime.combine(now.date(),dt.time.fromisoformat(spec["open"]),tz)
    closing=dt.datetime.combine(now.date(),dt.time.fromisoformat(spec["close"]),tz)
    if abs((now-(opening-dt.timedelta(hours=2))).total_seconds())<=16*60:return "premarket"
    afterhours=dt.datetime.combine(now.date(),dt.time.fromisoformat(spec.get("afterhours_check","18:00")),tz)
    if abs((now-afterhours).total_seconds())<=16*60:return "afterhours"
    return None

def main():
    p=argparse.ArgumentParser();p.add_argument("--mode",choices=["auto","all","premarket","afterhours"],default="auto");p.add_argument("--region",choices=["all","us","europe","asia"],default="all");a=p.parse_args()
    regions=list(CFG) if a.region=="all" else [a.region]
    results=[]
    for r in regions:
        mode=auto_mode(r) if a.mode=="auto" else a.mode
        if mode is None:continue
        if mode=="auto":continue
        try:results.append(run(r,mode))
        except Exception as e:
            LIMITS.append(f"{r}: {type(e).__name__}: {e}")
            print(f"ERROR {r}: {e}",file=sys.stderr)
    dashboard()
    print(json.dumps({"completed":len(results),"limitations":LIMITS},indent=2))
if __name__=="__main__":main()
