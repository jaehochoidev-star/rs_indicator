"""Generate a standalone static dashboard from a completed, validated run."""
import argparse
import csv
from datetime import datetime
from html import escape
import json
import math
from pathlib import Path
import shutil
from zoneinfo import ZoneInfo

REPO = "https://github.com/jaehochoidev-star/rs_indicator"


def render(source: Path, destination: Path, *, allow_empty=False):
    runs = sorted(source.glob("run-????-??-??.json"))
    if not runs and not allow_empty:
        raise ValueError("No completed run metadata found; preserving the existing dashboard.")
    meta = json.loads(runs[-1].read_text(encoding="utf-8")) if runs else None
    rows = []
    turnover_rows = []
    if meta:
        if meta.get("status") != "success":
            raise ValueError("Only a successful run can be published.")
        stamp = meta["as_of"]
        datetime.strptime(stamp, "%Y-%m-%d")
        top_file = source / f"top{meta['settings']['top']}-{stamp}.csv"
        with top_file.open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        if len(rows) != meta["statistics"]["displayed"]:
            raise ValueError("CSV row count does not match run metadata.")
        if any(row.get("passes") != "True" for row in rows):
            raise ValueError("TOP20 contains a row that failed the screen.")
        # Read and validate all source data before changing the publication folder.
        if not (source / f"ranked-{stamp}.csv").is_file():
            raise ValueError("Full ranking CSV is missing.")
    if meta and 'turnover_displayed' in meta:
        with (source / f"turnover40-{stamp}.csv").open(encoding="utf-8-sig", newline="") as handle:
            turnover_rows = list(csv.DictReader(handle))
        if len(turnover_rows) != meta['turnover_displayed'] or len(turnover_rows) > 40:
            raise ValueError("Turnover row count does not match metadata.")
        amounts = [float(row['turnover_today']) for row in turnover_rows]
        if any(not math.isfinite(v) or v < 0 for v in amounts) or amounts != sorted(amounts, reverse=True):
            raise ValueError("Invalid turnover ranking.")
    activity_tables = {}
    if meta and 'activity' in meta:
        for prefix, key in (('limit-up', 'limit_up'), ('volume10m', 'volume10m')):
            with (source / f'{prefix}-{stamp}.csv').open(encoding='utf-8-sig', newline='') as handle:
                activity_rows = list(csv.DictReader(handle))
            if len(activity_rows) != meta['activity'][key]:
                raise ValueError('Activity row count does not match metadata.')
            for row in activity_rows:
                for field in ('volume', 'turnover_today', 'close', 'base_price', 'upper_limit', 'change_pct'):
                    value = float(row[field])
                    if not math.isfinite(value) or (field != 'change_pct' and value < 0):
                        raise ValueError('Invalid market activity value.')
                if prefix == 'volume10m' and float(row['volume']) < 10_000_000:
                    raise ValueError('Volume threshold not met.')
                if prefix == 'limit-up' and (row['limit_up'] != 'True' or float(row['close']) != float(row['upper_limit'])):
                    raise ValueError('Limit-up classification not met.')
            activity_tables[prefix] = activity_rows
    settings = meta["settings"] if meta else {
        "weights": [10, 30, 40, 20], "avg_turnover_min": 5e9,
        "turnover_min": 1e10, "rs20_min": 90, "rs5_min": 90, "top": 40,
    }
    stats = meta["statistics"] if meta else {}
    auth_warnings = int(meta.get("provider_auth_warnings", 0)) if meta else 0
    auth_notice = (f'<p role="status" class="muted">⚠ KRX 인증 경고 {auth_warnings}건. '
                   '응답은 기존 데이터 검사를 통과했지만 인증 세션은 별도 확인이 필요합니다.</p>'
                   if auth_warnings else '')
    def e(value): return escape(str(value), quote=True)
    as_of = meta["as_of"] if meta else "첫 수집 대기"
    generated = (datetime.fromisoformat(meta["generated_at"]).astimezone(ZoneInfo("Asia/Seoul"))
                 .strftime("%Y-%m-%d %H:%M KST")) if meta else "첫 수집이 끝나면 자동으로 표시됩니다"
    body = []
    for number, row in enumerate(rows, 1):
        score = float(row["RS_Score"])
        if not 0 <= score <= 100:
            raise ValueError("Invalid RS Score")
        cells = "".join(f'<td class="num">{float(row[key]):.1f}</td>' for key in ("RS1", "RS5", "RS20", "RS60"))
        body.append(f'''<tr data-market="{e(row['market'])}"{' hidden' if number > 20 else ''}><td class="rank">{number:02}</td>
<td><span class="sector">{e(row.get('sector') or '미분류')}</span> <b>{e(row['name'])}</b><span class="ticker">{e(row['ticker'])}</span></td>
<td><span class="market">{e(row['market'])}</span></td>
<td class="score"><strong>{score:.1f}</strong><span class="bar"><i style="width:{score:.1f}%"></i></span></td>
{cells}<td class="num">{float(row['turnover_20d_avg'])/1e8:,.1f}</td><td class="num">{float(row['turnover_today'])/1e8:,.1f}</td></tr>''')
    empty = "조건을 모두 충족한 종목이 없습니다." if meta else "첫 시장 데이터를 수집하고 있습니다. 완료되면 순위가 표시됩니다."
    table = "".join(body) or f'<tr><td colspan="10" class="empty">{empty}</td></tr>'
    downloads = '<span class="muted">CSV는 첫 수집 후 제공됩니다</span>'
    if meta:
        downloads = f'<a class="button" href="top{settings["top"]}-{as_of}.csv" download>TOP {settings["top"]} CSV ↓</a><a href="ranked-{as_of}.csv" download>전체 순위 CSV ↓</a>'
    turnover_sessions = meta.get('turnover_sessions', []) if meta else []
    if turnover_sessions:
        if len(turnover_sessions) != 5 or sorted(set(turnover_sessions)) != turnover_sessions or turnover_sessions[-1] != as_of:
            raise ValueError("Invalid turnover session dates.")
        for session in turnover_sessions:
            datetime.strptime(session, '%Y-%m-%d')
    turnover_headers = ''.join(f'<th class="num">{e(day[5:].replace("-", "/"))}{" · 기준일" if day == as_of else ""}</th>' for day in turnover_sessions)
    turnover_headers = turnover_headers + '<th class="num">전일 대비</th>' if turnover_sessions else '<th class="num">당일 거래대금 · 억원</th>'
    turnover_body = []
    for number, row in enumerate(turnover_rows, 1):
        history_cells = ''
        if turnover_sessions:
            amounts = []
            for day in turnover_sessions:
                value = row[f'turnover_{day}']
                amount = float(value) if value else None
                if amount is not None and (not math.isfinite(amount) or amount < 0):
                    raise ValueError('Invalid turnover history amount.')
                amounts.append(amount)
                label = f'{amount/1e8:,.1f}' if amount is not None else '—'
                history_cells += f'<td class="num">{label}</td>'
            if amounts[-1] != float(row['turnover_today']):
                raise ValueError('Turnover history does not match current session.')
            previous, current = amounts[-2:]
            change = (current / previous - 1) * 100 if previous is not None and previous > 0 else None
            label = f'{change:+.1f}%' if change is not None else '—'
            color = '#f39b9b' if change is not None and change > 0 else '#91bdf0' if change is not None and change < 0 else 'var(--muted)'
            history_cells += f'<td class="num" style="color:{color}">{label}</td>'
        else:
            history_cells = f'<td class="num">{float(row["turnover_today"])/1e8:,.1f}</td>'
        turnover_body.append(f"""<tr data-market="{e(row['market'])}"><td class="rank">{number:02}</td>
<td><span class="sector">{e(row.get('sector') or '미분류')}</span> <b>{e(row['name'])}</b><span class="ticker">{e(row['ticker'])}</span></td>
<td><span class="market">{e(row['market'])}</span></td>{history_cells}</tr>""")
    turnover_table = ''.join(turnover_body) or '<tr><td colspan="9" class="empty">거래대금 순위 수집 대기 중입니다.</td></tr>'
    turnover_download = f'<a href="turnover40-{as_of}.csv" download>거래대금 TOP 40 CSV ↓</a>' if turnover_rows else ''
    activity_panels = []
    for prefix, title, description in (
        ('limit-up', '상한가 마감 종목', '종가가 일반 가격제한폭(30%) 상한가에 도달한 종목 · 호가단위 반영 · 거래대금순. 장중 도달 후 하락한 종목과 신규상장 첫날은 제외합니다.'),
        ('volume10m', '거래량 1,000만 주 이상', '당일 거래량 10,000,000주 이상인 모든 종목 · 거래량순. RS 조건을 적용하지 않습니다.'),
    ):
        activity_rows = activity_tables.get(prefix, [])
        rendered = []
        for number, row in enumerate(activity_rows, 1):
            rendered.append(f"""<tr data-market="{e(row['market'])}"><td class="rank">{number:02}</td>
<td><span class="sector">{e(row.get('sector') or '미분류')}</span> <b>{e(row['name'])}</b><span class="ticker">{e(row['ticker'])}</span></td>
<td><span class="market">{e(row['market'])}</span></td><td class="num">{float(row['change_pct']):+.2f}%</td><td class="num">{float(row['volume']):,.0f}</td><td class="num">{float(row['turnover_today'])/1e8:,.1f}</td></tr>""")
        pending = prefix not in activity_tables
        empty_label = '첫 수집 대기 중입니다.' if pending else '해당 기준일에 조건을 충족한 종목이 없습니다.'
        content = ''.join(rendered) or f'<tr><td colspan="6" class="empty">{empty_label}</td></tr>'
        download = '' if pending else f'<a href="{prefix}-{as_of}.csv" download>목록 CSV ↓</a>'
        activity_panels.append(f"""<section id="{prefix}" class="panel jump-target" tabindex="-1" style="margin-top:28px" aria-label="{title}">
<div class="toolbar"><h2>{title} <span class="muted">({len(activity_rows)}개)</span></h2><select id="{prefix}-market" aria-label="{title} 시장 선택"><option value="">전체 시장</option><option>KOSPI</option><option>KOSDAQ</option></select><input id="{prefix}-search" type="search" placeholder="종목명 · 코드 · 업종 검색" aria-label="{title} 검색"></div>
<p class="muted" style="padding:0 24px;font-size:13px">{e(as_of)} 기준 · {description}</p>
<div class="table-wrap"><table><thead><tr><th>#</th><th>업종 · 종목</th><th>시장</th><th class="num">등락률</th><th class="num">거래량 · 주</th><th class="num">거래대금 · 억원</th></tr></thead><tbody id="{prefix}-rows">{content}</tbody></table><p id="{prefix}-no-match" class="empty hidden">검색 조건에 맞는 종목이 없습니다.</p></div><div class="downloads">{download}</div></section>""")
    activity_html = ''.join(activity_panels)
    weights = settings['weights']
    total = sum(weights)
    formula = " + ".join(f"RS{n} × {w/total:.0%}" for n, w in zip((1,5,20,60), weights))
    html = f'''<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="description" content="KOSPI와 KOSDAQ의 상대강도 순위와 거래대금 조건을 매 거래일 확인합니다.">
<title>KRX RS Monitor · 상대강도 TOP {settings['top']}</title>
<style>
:root{{color-scheme:dark;--ink:#d9e2e8;--muted:#a5b4bf;--line:#35434e;--green:#79cbb2;--bg:#192127}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.65 system-ui,-apple-system,"Malgun Gothic",sans-serif}}a{{color:var(--green);text-decoration:none}}a:hover{{text-decoration:underline}}header{{background:#172129;color:var(--ink);padding:24px max(24px,calc((100vw - 1220px)/2))}}.brand{{font-size:14px;letter-spacing:.15em;font-weight:750}}.brand span{{color:#72d6b7}}header p{{margin:4px 0 0;color:#bfd0d6;font-size:12px}}main{{max-width:1270px;margin:auto;padding:44px 24px 36px}}.eyebrow{{color:var(--green);font-weight:700;font-size:12px;letter-spacing:.12em}}h1{{font-size:clamp(30px,4vw,46px);line-height:1.2;letter-spacing:-.04em;margin:10px 0 16px}}.lede{{color:var(--muted);margin:0}}.hero{{display:flex;gap:20px;justify-content:space-between;align-items:center;margin-bottom:30px}}.date-box{{text-align:right;min-width:230px;font-size:12px;color:var(--muted)}}.date-box strong{{display:block;color:var(--ink);font-size:23px}}.pill{{display:inline-block;border:1px solid #3f6258;color:var(--green);background:#293e38;border-radius:20px;padding:4px 11px;margin-bottom:8px;font-size:11px;font-weight:650}}.stats{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:28px 0}}.stat{{padding:20px 24px;border:1px solid var(--line);border-radius:12px;background:#222d35}}.stat span{{color:var(--muted);font-size:12px}}.stat b{{display:block;font-size:28px;line-height:1.5}}.stat small{{font-size:11px;color:var(--muted)}}.panel{{background:#222d35;border:1px solid var(--line);border-radius:14px;overflow:hidden}}.toolbar{{display:flex;align-items:center;gap:14px;flex-wrap:wrap;padding:20px 24px;border-bottom:1px solid var(--line)}}h2{{font-size:18px;margin:0 auto 0 0}}input,select{{border:1px solid #465560;border-radius:7px;padding:9px 12px;font:inherit;background:#222d35;color:var(--ink);max-width:100%}}.table-wrap{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;white-space:nowrap;font-size:13px}}thead{{background:#29353e;color:var(--muted);font-size:11px}}th{{font-weight:600;text-align:left}}td,th{{padding:15px 13px;border-bottom:1px solid #34414a}}th:first-child,td:first-child{{padding-left:24px}}tbody tr:hover{{background:#2b3a41}}.num{{text-align:right;font-variant-numeric:tabular-nums}}.ticker{{display:block;font-size:11px;color:var(--muted);letter-spacing:.06em}}.rank{{color:#95a6ad;font-variant-numeric:tabular-nums}}.market{{font-size:10px;border:1px solid #35434e;border-radius:4px;padding:3px 6px}}.sector{{display:inline-block;font-size:11px;color:#b4d4c5;background:#2c4039;border:1px solid #415c50;border-radius:4px;padding:2px 6px;margin-right:7px;vertical-align:middle}}.score{{color:var(--green);min-width:100px}}.bar{{display:block;height:3px;background:#3b4f48;margin-top:5px}}.bar i{{display:block;height:100%;background:#68bba0}}.empty{{text-align:center;white-space:normal;padding:65px 20px;color:var(--muted)}}.downloads{{padding:16px 24px;display:flex;gap:24px;align-items:center;font-size:12px}}.button{{border:1px solid #456057;border-radius:6px;padding:7px 12px}}.notes{{display:grid;grid-template-columns:1fr 1fr;gap:34px;margin-top:30px;font-size:13px;color:var(--muted)}}.notes h3{{font-size:14px;color:var(--ink);margin:0 0 10px}}.notes p{{margin:8px 0}}.formula{{background:#293b35;color:#b4d4c5;padding:12px 15px;border-radius:8px;font-variant-numeric:tabular-nums}}footer{{border-top:1px solid var(--line);margin-top:30px;padding-top:20px;font-size:11px;color:var(--muted);display:flex;justify-content:space-between;gap:15px}}.muted{{color:var(--muted)}}#freshness{{font-size:12px;color:#dfbd79;margin-top:8px}}.hidden,[hidden]{{display:none!important}}.show-more{{font:inherit;border:1px solid #456057;background:#293e38;color:var(--green);border-radius:7px;padding:9px 18px;cursor:pointer}}.table-controls{{display:flex;justify-content:center;align-items:center;gap:15px;padding:16px;font-size:12px;color:var(--muted)}}@media(max-width:740px){{main{{padding:26px 16px}}.hero{{display:block}}.date-box{{text-align:left;margin-top:22px}}.stats{{grid-template-columns:repeat(2,1fr);gap:10px}}.stat{{padding:14px 16px}}.notes{{grid-template-columns:1fr;gap:20px}}.toolbar{{padding:16px}}.toolbar h2{{width:100%}}input{{width:100%}}footer{{display:block}}}}
.quick-nav{{position:sticky;top:0;z-index:20;background:#192127;border-bottom:1px solid var(--line);padding:10px 16px;box-shadow:0 3px 10px #d9e2e808}}
.quick-nav-inner{{max-width:1222px;margin:auto;display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:8px}}
.quick-nav a{{display:flex;align-items:center;justify-content:center;min-height:44px;padding:8px 4px;border:1px solid #456057;border-radius:8px;background:#222d35;font-size:14px;font-weight:700;text-align:center;line-height:1.4}}
.quick-nav a:hover,.quick-nav a:focus-visible{{background:#293e38;color:#b7e3d5;text-decoration:none;outline:2px solid #79cbb2;outline-offset:1px}}
.jump-target{{scroll-margin-top:90px}}.jump-target:target{{border-color:#79cbb2}}
@media(prefers-reduced-motion:no-preference){{html{{scroll-behavior:smooth}}}}
@media(max-width:400px){{.quick-nav{{padding:8px}}.quick-nav-inner{{gap:5px}}.quick-nav a{{font-size:12px}}}}
input::placeholder{{color:#a5b4bf;opacity:1}}
::selection{{background:#426657;color:#edf5ef}}
</style></head><body>
<header><div class="brand">KRX <span>RS</span> MONITOR</div><p>KOREA EQUITY · RELATIVE STRENGTH</p></header>
<nav class="quick-nav" aria-label="종목 목록 바로가기"><div class="quick-nav-inner"><a href="#relative-strength">상대강도</a><a href="#daily-turnover">당일 거래대금</a><a href="#limit-up">상한가</a><a href="#volume10m">거래량</a></div></nav>
<main><section class="hero"><div><div class="eyebrow">DAILY MARKET SCREEN</div><h1>시장을 앞서는 종목들.</h1><p class="lede">KOSPI + KOSDAQ 통합 상대강도 · 거래대금 조건을 통과한 TOP {settings['top']}</p></div>
<div class="date-box"><span class="pill">평일 20:00 KST 수집 시작</span><div>데이터 기준일</div><strong>{e(as_of)}</strong><div>갱신 {e(generated)}</div><div id="freshness" data-date="{e(meta['as_of'] if meta else '')}"></div></div></section>
{auth_notice}
<section class="stats" aria-label="수집 요약"><div class="stat"><span>전체 종목</span><b>{format(stats['universe'], ',') if 'universe' in stats else '—'}</b><small>KOSPI + KOSDAQ</small></div><div class="stat"><span>계산 대상</span><b>{format(stats['eligible'], ',') if 'eligible' in stats else '—'}</b><small>61거래일 유효 수정종가</small></div><div class="stat"><span>조건 충족</span><b>{format(stats['matched'], ',') if 'matched' in stats else '—'}</b><small>거래대금 · RS 필터 통과</small></div><div class="stat"><span>표시 종목</span><b>{format(stats['displayed'], ',') if 'displayed' in stats else '—'}</b><small>최대 {settings['top']}개 · 처음 20개 표시</small></div></section>
<section id="relative-strength" class="panel jump-target" tabindex="-1"><div class="toolbar"><h2>상대강도 순위</h2><label><span class="hidden">시장</span><select id="market" aria-label="시장 선택"><option value="">전체 시장</option><option>KOSPI</option><option>KOSDAQ</option></select></label><input id="search" type="search" placeholder="종목명 · 코드 · 업종 검색" aria-label="종목 검색"></div>
<div class="table-wrap"><table><thead><tr><th>#</th><th>업종 · 종목</th><th>시장</th><th>RS Score</th><th class="num">RS1</th><th class="num">RS5</th><th class="num">RS20</th><th class="num">RS60</th><th class="num">20일 평균 · 억원</th><th class="num">당일 · 억원</th></tr></thead><tbody id="ranked-rows">{table}</tbody></table><p id="no-match" class="empty hidden">검색 조건에 맞는 종목이 없습니다.</p></div><div class="table-controls"><span id="row-count">{min(20,len(rows))} / {len(rows)}개 표시</span><button type="button" id="show-more" class="show-more" aria-expanded="false" aria-controls="ranked-rows"{' hidden' if len(rows) <= 20 else ''}>{len(rows)}개 보기</button></div><div class="downloads">{downloads}</div></section>
<section id="daily-turnover" class="panel jump-target" tabindex="-1" style="margin-top:28px" aria-label="당일 거래대금 상위 종목"><div class="toolbar"><h2>당일 거래대금 TOP 40</h2><select id="turnover-market" aria-label="거래대금 시장 선택"><option value="">전체 시장</option><option>KOSPI</option><option>KOSDAQ</option></select><input id="turnover-search" type="search" placeholder="종목명 · 코드 · 업종 검색" aria-label="거래대금 종목 검색"></div>
<p class="muted" style="padding:0 24px;font-size:13px">{e(as_of)} 기준 · KOSPI + KOSDAQ 전체 종목의 당일 거래대금 순위입니다. RS 조건을 적용하지 않으며 신규 상장 종목도 포함합니다. 금액 단위: 억원. 최근 5거래일은 왼쪽부터 과거 → 기준일 순서입니다. 전일 대비는 거래대금 증감률이며 주가 등락률이 아닙니다. 자료가 없거나 전일 거래대금이 0원이어서 증감률을 계산할 수 없으면 —로 표시합니다.</p>
<div class="table-wrap"><table><thead><tr><th>#</th><th>업종 · 종목</th><th>시장</th>{turnover_headers}</tr></thead><tbody id="turnover-rows">{turnover_table}</tbody></table><p id="turnover-no-match" class="empty hidden">검색 조건에 맞는 종목이 없습니다.</p></div><div class="downloads">{turnover_download}</div></section>
{activity_html}
<section class="notes"><div><h3>어떤 종목이 표시되나요?</h3><p>20일 평균 거래대금 ≥ {settings['avg_turnover_min']/1e8:g}억원 · 당일 ≥ {settings['turnover_min']/1e8:g}억원<br>RS20 ≥ {settings['rs20_min']:g} · RS5 ≥ {settings['rs5_min']:g}</p><p>종목명 앞의 업종은 해당 기준일의 KRX 분류이며, 확인되지 않은 업종은 미분류로 표시합니다. 전체 유효 종목의 수익률 백분위를 계산한 뒤 필터를 적용합니다. 평균 거래대금에는 기준일이 포함됩니다. 동점은 평균 순위로 계산합니다.</p></div><div><h3>RS Score 계산</h3><div class="formula">{formula}</div><p>RS1·5·20·60은 각 기간 수정종가 수익률의 백분위입니다. 신규 상장 등 61거래일 데이터가 부족한 종목은 제외합니다. 휴장일에는 직전 결과를 유지하며 수집 실패 시 기존 페이지를 보존합니다.</p></div></section>
<footer><span>데이터: pykrx (KRX / Naver) · 학습용 스크리너 · 투자 권유가 아닙니다.</span><a href="{REPO}/actions">수집·배포 상태 ↗</a></footer></main>
<script>
const search=document.querySelector('#search'), market=document.querySelector('#market'), rows=[...document.querySelectorAll('#ranked-rows tr[data-market]')];
let expanded=false;const more=document.querySelector('#show-more'),counter=document.querySelector('#row-count');
function filter(){{const matches=rows.filter(r=>(!market.value||r.dataset.market===market.value)&&r.textContent.toLowerCase().includes(search.value.trim().toLowerCase()));rows.forEach(r=>r.hidden=true);const visible=expanded?matches:matches.slice(0,20);visible.forEach(r=>r.hidden=false);counter.textContent=`${{visible.length}} / ${{matches.length}}개 표시`;more.hidden=matches.length<=20;more.textContent=expanded?'20개만 보기':`${{matches.length}}개 보기`;more.setAttribute('aria-expanded',String(expanded));document.querySelector('#no-match').classList.toggle('hidden',!rows.length||matches.length>0);}}
more.addEventListener('click',()=>{{expanded=!expanded;filter();}});
search.addEventListener('input',()=>{{expanded=false;filter();}});market.addEventListener('change',()=>{{expanded=false;filter();}});filter();
const turnoverSearch=document.querySelector('#turnover-search'),turnoverMarket=document.querySelector('#turnover-market'),turnoverRows=[...document.querySelectorAll('#turnover-rows tr[data-market]')];
function filterTurnover(){{let count=0;turnoverRows.forEach(r=>{{const show=(!turnoverMarket.value||r.dataset.market===turnoverMarket.value)&&r.textContent.toLowerCase().includes(turnoverSearch.value.trim().toLowerCase());r.hidden=!show;if(show)count++;}});document.querySelector('#turnover-no-match').classList.toggle('hidden',!turnoverRows.length||count>0);}}
turnoverSearch.addEventListener('input',filterTurnover);turnoverMarket.addEventListener('change',filterTurnover);
for(const prefix of ['limit-up','volume10m']){{
const input=document.getElementById(prefix+'-search'),select=document.getElementById(prefix+'-market'),items=[...document.querySelectorAll('#'+prefix+'-rows tr[data-market]')];
function update(){{let count=0;items.forEach(r=>{{const show=(!select.value||r.dataset.market===select.value)&&r.textContent.toLowerCase().includes(input.value.trim().toLowerCase());r.hidden=!show;if(show)count++;}});document.getElementById(prefix+'-no-match').classList.toggle('hidden',!items.length||count>0);}}
input.addEventListener('input',update);select.addEventListener('change',update);
}}
const freshness=document.querySelector('#freshness');if(freshness.dataset.date){{const days=(Date.now()-Date.parse(freshness.dataset.date+'T15:30:00+09:00'))/86400000;if(days>4)freshness.textContent='최근 거래일 또는 수집·배포 상태를 확인하세요.';}}
</script></body></html>'''
    destination.mkdir(parents=True, exist_ok=True)
    if meta:
        for prefix in (f"top{settings['top']}", "ranked"):
            shutil.copyfile(source / f"{prefix}-{as_of}.csv", destination / f"{prefix}-{as_of}.csv")
        if 'turnover_displayed' in meta:
            shutil.copyfile(source / f"turnover40-{as_of}.csv", destination / f"turnover40-{as_of}.csv")
        for prefix in activity_tables:
            shutil.copyfile(source / f'{prefix}-{as_of}.csv', destination / f'{prefix}-{as_of}.csv')
        # Publish only metadata produced by our application, never cache or credentials.
        (destination / "latest.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    (destination / ".nojekyll").touch()
    temporary = destination / "index.html.tmp"
    temporary.write_text(html, encoding="utf-8")
    temporary.replace(destination / "index.html")
    return meta


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=Path("output"))
    parser.add_argument("--destination", type=Path, default=Path("docs"))
    parser.add_argument("--allow-empty", action="store_true")
    args = parser.parse_args()
    render(args.source, args.destination, allow_empty=args.allow_empty)


if __name__ == "__main__":
    main()
