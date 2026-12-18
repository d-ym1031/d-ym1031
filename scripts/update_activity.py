"""Refresh the profile from GitHub's contribution calendar. No external packages."""
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen
import json
import os
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
QUERY = """
query Calendar($login: String!, $start: DateTime!, $end: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $start, to: $end) {
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
  }
}
"""

def month_keys(today):
    end = today.year * 12 + today.month - 1
    return [f'{m // 12:04}-{m % 12 + 1:02}' for m in range(end - 11, end + 1)]

def aggregate(result, today):
    if result.get('errors'):
        raise RuntimeError('GitHub rejected the calendar query. Keeping existing graphics.')
    keys = month_keys(today)
    calendar = result['data']['user']['contributionsCollection']['contributionCalendar']
    months, seen = dict.fromkeys(keys, 0), set()
    for week in calendar['weeks']:
        for day in week['contributionDays']:
            key = day['date'][:7]
            d = date.fromisoformat(day['date'])
            if key not in months or d > today:
                continue
            n = day['contributionCount']
            if d in seen or type(n) is not int or n < 0:
                raise ValueError('Invalid calendar day')
            months[key] += n
            seen.add(d)
    first = date.fromisoformat(keys[0] + '-01')
    if len(seen) != (today - first).days + 1:
        raise ValueError('Incomplete calendar. Keeping existing graphics.')
    return months

def request_calendar():
    now = datetime.now(timezone.utc)
    start = month_keys(now)[0] + '-01T00:00:00Z'
    variables = {'start': start, 'end': now.strftime('%Y-%m-%dT%H:%M:%SZ'),
                 'login': os.environ['GITHUB_REPOSITORY_OWNER']}
    payload = json.dumps({'query': QUERY, 'variables': variables}).encode()
    req = Request('https://api.github.com/graphql', data=payload, headers={
        'Authorization': 'Bearer ' + os.environ['GITHUB_TOKEN'],
        'Content-Type': 'application/json', 'User-Agent': 'profile-calendar'})
    with urlopen(req, timeout=25) as response:
        return aggregate(json.load(response), now.date())

def numbers(value, x, y, size, color, align='end'):
    # Outlined DM Mono glyphs stored in each SVG. No font download at run time.
    s = str(value)
    width = len(s) * size * 0.6
    x -= width if align == 'end' else width / 2
    chars = ''.join(f'<use xlink:href="#m{ord(c)}" x="{i*600}"/>' for i,c in enumerate(s))
    return (f'<g transform="translate({x:.2f} {y}) scale({size/1000} -{size/1000})" '
            f'fill="{color}" aria-label="{s}">{chars}</g>')

def chart(months, theme):
    ink, dim, cyan, neutral = {
        'dark': ('#ebf1f1','#92a0a3','#8adce3','#20282b'),
        'light': ('#12191b','#506064','#067986','#dce5e6')
    }[theme]
    keys = list(months)
    period = (keys[0] + '–' + keys[-1]).replace('-', '.')
    items = [numbers(period,808,76,25,dim),
             numbers(f'{sum(months.values()):,}',808,155,39,ink)]
    # Equal width columns, linear heights. Inactive area shows the monthly scale.
    steps = 7
    ceiling = max(steps, max(months.values()))
    for i, (month,n) in enumerate(months.items()):
        x = 32 + 65.5*i
        center = x+27.75
        items.append(numbers(month[-2:],center,353,24,dim,'middle'))
        units = n*steps/ceiling
        for j in range(steps):
            y = 307 - j*15
            items.append(f'<rect x="{x}" y="{y}" width="55.5" height="11" fill="{neutral}"/>')
            frac = min(1,max(0,units-j))
            if frac:
                h = round(11*frac,3)
                items.append(f'<rect x="{x}" y="{y+11-h}" width="55.5" height="{h}" fill="{cyan}"/>')
        if n:
            items.append(numbers(n,center,197,min(23,82/len(str(n))),cyan,'middle'))
    return ''.join(items)

def description(months):
    keys = list(months)
    values = ', '.join(f'{m} ({n})' for m,n in months.items() if n)
    suffix = ' · ' + values if values else ''
    return f'GitHub · {keys[0]} to {keys[-1]} · {sum(months.values())} contributions' + suffix

def update(months, root=ROOT):
    desc = description(months)
    files = {}
    for theme in ('light','dark'):
        path = root / 'assets' / f'github-{theme}.svg'
        before, marker, rest = path.read_text(encoding='utf8').partition('<!--activity-->')
        if not marker or '<!--/activity-->' not in rest:
            raise ValueError('Expected chart markers')
        tail = rest.split('<!--/activity-->',1)[1]
        svg = before + marker + chart(months, theme) + '<!--/activity-->' + tail
        svg = re.sub(r'<title>[^<]*</title>',f'<title>{desc}</title>',svg,count=1)
        svg = re.sub(r'aria-label="[^"]*"',f'aria-label="{desc}"',svg,count=1)
        ET.fromstring(svg)
        files[path] = svg
    readme = root / 'README.md'
    files[readme], changed = re.subn(r'(src="assets/github-light.svg" width="100%" alt=")[^"]*"',
                                     lambda m: m[1]+desc+'"',readme.read_text(encoding='utf8'))
    if changed != 1:
        raise ValueError('README image is missing')
    for path, data in files.items():
        if data != path.read_text(encoding='utf8'):
            path.write_text(data,encoding='utf8')

if __name__ == '__main__':
    update(request_calendar())
