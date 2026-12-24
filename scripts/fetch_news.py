#!/usr/bin/env python3
"""
HLB그룹 주간 뉴스 수집 스크립트
Google News RSS → news.json 저장
GitHub Actions에서 20분마다 자동 실행

※ Google 뉴스는 오래된 기사를 새로 색인하면서 게재일을 '오늘'로 바꿔 내보내는 경우가 있다
  (예: 약업닷컴 2025년 기사가 2026.12에 '14시간 전'으로 노출).
  그래서 기사 원문 주소를 찾아 원문의 실제 게재일을 확인하고, 7일보다 오래된 기사는 뺀다.
  확인 결과는 news.json 의 "dates" 항목에 저장해 같은 기사를 다시 확인하지 않는다(대시보드는 "news" 항목만 읽음).
"""

import json
import os
import re
import sys
import time
import urllib.request
import urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime

# ── 검색어 목록 ─────────────────────────────────────────────────
QUERIES = [
    'HLB 신약', 'HLB 임상', 'HLB 계약', 'HLB FDA', 'HLB 허가',
    'HLB생명과학', 'HLB제약', 'HLB테라퓨틱스',
    'HLB바이오스텝', 'HLB이노베이션', 'HLB파나진', 'HLB제넥스', 'HLB펩',
    'HLB이엔지', 'HLB오션테크', '신화어드밴스', '프레시코',
    'HLB바이오코드', '지에프퍼멘틱', '코아바이오', 'HLB네트웍스',
    '현대요트', 'HLB솔루션', 'HLB에너지', 'HLB셀', '티니코',
    'HLB생활건강', 'HLB라이프케어', 'HLB에프엔비',
    '헤일로유니버스', '오리지널아카이브'
]

# ── 필터 키워드 (주식/분석/비사업) ─────────────────────────────
FILTER_KW = [
    # 주식/투자 관련
    '주가', '추가매수', '장내매수', '자사주', '목표주가', '투자의견',
    '상장폐지', '공매도', '보통주', '우선주', '지분취득', '주식취득',
    '상한가', '하한가', '매수세', '매도세', '시가총액',
    '투자분석', '시황레이더', '주달', 'VI 발동', '투자심리',
    '거래량 확대', '수급', '기관매수', '외인매수', '공시', '보고서',
    # 날씨/비사업 관련
    '열대야', '폭염', '한파', '태풍', '호우', '폭설', '강풍',
    '주의보', '경보', '기상청', '날씨', '강수', '지진',
    # 부고·지분 변동
    '부고', '부친상', '모친상', '장인상', '빙부상', '별세', '지분율', '전환사채',
]

def is_filtered_article(title):
    return any(kw in title for kw in FILTER_KW)

def is_query_relevant(title, query):
    """쿼리 키워드가 기사 제목에 하나라도 포함되어 있는지 확인
    → Google News가 무관한 기사를 반환할 때 걸러냄"""
    words = re.findall(r'[가-힣A-Za-z]{2,}', query)
    for w in words:
        if w in title:
            return True
    return False

def clean_title(title):
    """HTML 엔티티 및 태그 제거"""
    title = re.sub(r'<[^>]+>', '', title)
    title = title.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>') \
                 .replace('&quot;', '"').replace('&#39;', "'").replace('&apos;', "'")
    return title.strip()

def parse_pubdate(s):
    """RSS pubDate 파싱 → datetime (UTC)"""
    try:
        return parsedate_to_datetime(s).astimezone(timezone.utc)
    except Exception:
        try:
            return datetime.fromisoformat(s.replace('Z', '+00:00'))
        except Exception:
            return None

def title_words(title):
    """한글/영문 2자 이상 단어 추출 (중복 판단용)"""
    return re.findall(r'[가-힣A-Za-z0-9]{2,}', title)

def is_duplicate(new_title, kept):
    """기존 기사들과 핵심 단어 3개 이상 겹치면 중복 (4→3으로 강화)"""
    words = set(title_words(new_title))
    for k in kept:
        shared = words & set(title_words(k['title']))
        if len(shared) >= 3:
            return True
    return False

def fetch_google_rss(query, max_items=5):
    """Google News RSS 수집"""
    url = ('https://news.google.com/rss/search?q=' +
           urllib.parse.quote(query) + '&hl=ko&gl=KR&ceid=KR:ko')
    try:
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (compatible; HLB-News-Bot/1.0)'
        })
        with urllib.request.urlopen(req, timeout=15) as resp:
            xml_text = resp.read().decode('utf-8', errors='replace')
        root = ET.fromstring(xml_text)
        channel = root.find('channel')
        if channel is None:
            return []
        items = []
        for item in list(channel.findall('item'))[:max_items]:
            title_el  = item.find('title')
            link_el   = item.find('link')
            pubdate_el= item.find('pubDate')
            source_el = item.find('source')
            if title_el is None:
                continue
            title   = clean_title(title_el.text or '')
            link    = (link_el.text or '').strip() if link_el is not None else ''
            pubdate = parse_pubdate(pubdate_el.text or '') if pubdate_el is not None else None
            source  = (source_el.text or '').strip() if source_el is not None else ''
            if not title:
                continue
            items.append({
                'title':   title,
                'link':    link,
                'source':  source,
                'pubDate': pubdate,
                'query':   query
            })
        return items
    except Exception as e:
        print(f'  RSS 오류 [{query}]: {e}', file=sys.stderr)
        return []


# ── 원문 게재일 확인 (Google 뉴스 재색인으로 날짜가 바뀐 옛 기사 걸러내기) ──
UA_BROWSER = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                            '(KHTML, like Gecko) Chrome/124.0 Safari/537.36'}
CACHE_PATH = 'news.json'          # 확인 결과는 news.json 안 "dates" 에 보관 (워크플로 수정 불필요)
MAX_CHECKS_PER_RUN = 30          # 한 번 실행에 새로 확인할 최대 기사 수
DATE_PATTERNS = [
    r'<meta[^>]+property=["\']article:published_time["\'][^>]+content=["\']([^"\']+)',
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']article:published_time',
    r'<meta[^>]+name=["\'](?:pubdate|publishdate|date|article:published_time)["\'][^>]+content=["\']([^"\']+)',
    r'"datePublished"\s*:\s*"([^"]+)"',
    r'<time[^>]+datetime=["\']([^"\']+)',
    # 국내 언론사 본문 표기: 「입력 2025-05-13 16:20」「등록 2026-12-18 오전 8:19」「기사입력 : 2026-12-18」 등
    r'(?:기사입력시간|기사입력|입력|등록|승인|게재|작성일?)\s*[:：]?\s*(20\d\d[-./]\s?\d{1,2}[-./]\s?\d{1,2}(?:\s+\d{1,2}:\d{2})?)',
]

def load_cache():
    try:
        with open(CACHE_PATH, encoding='utf-8') as f:
            return json.load(f).get('dates', {}) or {}
    except Exception:
        return {}

def prune_cache(cache):
    # 30일 지난 확인 결과는 정리
    cutoff = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    return {k: v for k, v in cache.items() if v.get('checkedAt', '') >= cutoff}

def article_id(link):
    m = re.search(r'/articles/([^?/]+)', link or '')
    return m.group(1) if m else None

def decode_google_link(link):
    """Google 뉴스 링크 → 언론사 원문 주소"""
    aid = article_id(link)
    if not aid:
        return None
    req = urllib.request.Request('https://news.google.com/articles/' + aid, headers=UA_BROWSER)
    with urllib.request.urlopen(req, timeout=15) as r:
        if 'google.com/sorry' in r.geturl():
            raise RuntimeError('google blocked')
        page = r.read().decode('utf-8', 'ignore')
    sg = re.search(r'data-n-a-sg="([^"]+)"', page)
    ts = re.search(r'data-n-a-ts="([^"]+)"', page)
    if not (sg and ts):
        return None
    inner = ('["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
             '"X","X",1,[1,1,1],1,1,null,0,0,null,0],"%s",%s,"%s"]' % (aid, ts.group(1), sg.group(1)))
    body = 'f.req=' + urllib.parse.quote(json.dumps([[['Fbv4je', inner]]]))
    req = urllib.request.Request('https://news.google.com/_/DotsSplashUi/data/batchexecute',
                                 data=body.encode(),
                                 headers={**UA_BROWSER, 'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8'})
    with urllib.request.urlopen(req, timeout=15) as r:
        txt = r.read().decode('utf-8', 'ignore')
    url = json.loads(json.loads(txt.split('\n\n')[1])[0][2])[1]
    return url if isinstance(url, str) and url.startswith('http') else None

def parse_any_date(s):
    s = (s or '').strip()
    m = re.match(r'(20\d\d)[-./](\d{1,2})[-./](\d{1,2})(?:[T ](\d{1,2}):(\d{2})(?::(\d{2}))?)?\s*([+-]\d{2}:?\d{2}|Z)?', s)
    if not m:
        return None
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hh, mi, ss = int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0)
    tz = m.group(7)
    if tz in (None, ''):
        tzinfo = timezone(timedelta(hours=9))          # 국내 언론사는 시간대 표기가 없으면 한국시간
    elif tz == 'Z':
        tzinfo = timezone.utc
    else:
        sign = 1 if tz[0] == '+' else -1
        tzinfo = timezone(sign * timedelta(hours=int(tz[1:3]), minutes=int(tz[-2:])))
    try:
        return datetime(y, mo, d, hh, mi, ss, tzinfo=tzinfo).astimezone(timezone.utc)
    except ValueError:
        return None

def publisher_date(url):
    """언론사 원문 페이지에서 게재일 추출"""
    req = urllib.request.Request(url, headers=UA_BROWSER)
    with urllib.request.urlopen(req, timeout=15) as r:
        raw = r.read(600000)
    page = raw.decode('utf-8', 'ignore')
    if page.count('\ufffd') > 50:                      # EUC-KR 사이트
        page = raw.decode('euc-kr', 'ignore')
    for p in DATE_PATTERNS:
        m = re.search(p, page, re.I)
        if m:
            dt = parse_any_date(m.group(1))
            if dt:
                return dt
    return None

def verify_dates(items, cache):
    """각 기사의 원문 게재일 확인. 반환: 원문 기준 7일보다 오래된 기사를 뺀 목록"""
    checks, blocked = 0, False
    # 화면 맨 위에 오는 최신 날짜 기사부터 확인 (옛 기사가 '오늘'로 붙어 맨 위에 뜨는 문제라서)
    for n in sorted(items, key=lambda x: x['pubDate'], reverse=True):
        key = article_id(n['link']) or n['link']
        c = cache.get(key)
        if c is None and not blocked and checks < MAX_CHECKS_PER_RUN:
            checks += 1
            c = {'checkedAt': datetime.now(timezone.utc).isoformat(), 'title': n['title']}
            try:
                url = decode_google_link(n['link'])
                if url:
                    c['url'] = url
                    dt = publisher_date(url)
                    if dt:
                        c['published'] = dt.isoformat()
            except Exception as e:
                if 'blocked' in str(e) or '429' in str(e):
                    blocked = True          # Google이 막으면 이번 실행은 확인 중단(다음 실행에 재시도)
                    print(f'  원문 확인 중단: {e}', file=sys.stderr)
                    continue
                print(f'  원문 확인 실패 [{n["title"][:30]}]: {e}', file=sys.stderr)
            cache[key] = c
            time.sleep(2)
        if c:
            n['url'] = c.get('url', '')
            if c.get('published'):
                n['published'] = datetime.fromisoformat(c['published'])
    print(f'  원문 확인 {checks}건 신규' + (' (Google 차단으로 일부 보류)' if blocked else ''))
    return items

def main():
    print('HLB 뉴스 수집 시작...')
    all_news = []
    seen_titles = set()

    for query in QUERIES:
        items = fetch_google_rss(query)
        kept_cnt = 0
        for item in items:
            t = item['title']
            if t in seen_titles:
                continue
            # 쿼리 키워드가 제목에 없으면 무관한 기사로 제외
            if not is_query_relevant(t, query):
                print(f'  [{query}] 무관 기사 제외: {t[:40]}')
                continue
            seen_titles.add(t)
            all_news.append(item)
            kept_cnt += 1
        print(f'  [{query}] {len(items)}건 수집 / {kept_cnt}건 채택')

    print(f'수집 총 {len(all_news)}건')

    # ── 주식/분석/날씨 기사 필터 ──
    all_news = [n for n in all_news if not is_filtered_article(n['title'])]
    print(f'필터 후 {len(all_news)}건')

    # ── 7일 이내 기사만 ──
    week_ago = datetime.now(timezone.utc) - timedelta(days=7)
    all_news = [n for n in all_news if n['pubDate'] and n['pubDate'] >= week_ago]
    print(f'7일 필터 후 {len(all_news)}건')

    # ── 원문 게재일 확인: Google이 날짜를 새로 붙인 옛 기사 제외 ──
    cache = load_cache()
    all_news = verify_dates(all_news, cache)
    stale = [n for n in all_news if n.get('published') and n['published'] < week_ago]
    for n in stale:
        print(f'  옛 기사 제외(원문 {n["published"]:%Y-%m-%d}): {n["title"][:40]}')
    all_news = [n for n in all_news if not (n.get('published') and n['published'] < week_ago)]
    for n in all_news:                       # 원문 게재일을 알면 그 날짜로 표시·정렬
        if n.get('published'):
            n['pubDate'] = n['published']
    print(f'원문 날짜 확인 후 {len(all_news)}건')

    # ── 최신순 정렬 ──
    all_news.sort(key=lambda x: x['pubDate'] or datetime.min.replace(tzinfo=timezone.utc), reverse=True)

    # ── 스마트 중복 제거 (임계값 3으로 강화) ──
    kept = []
    for n in all_news:
        if not is_duplicate(n['title'], kept):
            kept.append(n)
    print(f'중복 제거 후 {len(kept)}건')

    # ── 최대 20건 ──
    kept = kept[:20]

    # ── JSON 직렬화 ──
    fetched_at = datetime.now(timezone.utc).isoformat()
    result = {
        'news': [
            {
                'title':   n['title'],
                'link':    n['link'],
                'source':  n['source'],
                'pubDate': n['pubDate'].isoformat() if n['pubDate'] else '',
                'published': n['published'].isoformat() if n.get('published') else '',
                'url':     n.get('url', ''),
                'query':   n['query']
            }
            for n in kept
        ],
        'fetchedAt': fetched_at,
        'count': len(kept),
        'dates': prune_cache(cache)          # 원문 게재일 확인 결과(다음 실행·주간 보고 메일이 재사용)
    }

    # 저장소 루트 기준으로 news.json 저장
    out_path = 'news.json'
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f'저장 완료: {out_path} ({len(kept)}건, {fetched_at})')

if __name__ == '__main__':
    main()
