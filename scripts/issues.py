"""Labels new and edited questions, and closes inactive ones.

On an opened or edited issue the first line of the Configuration section
must name the selected package and its version.  A valid issue gets the
labels <package> and <package>-<major>.<minor>.  An invalid one gets the
label needs-configuration and one comment asking the author to edit it.

Daily: an open issue whose latest comment is a maintainer's and is more
than 14 days old is closed.
"""

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API         = 'https://api.github.com/repos/' + os.environ['REPO']
TOKEN       = os.environ['GITHUB_TOKEN']
EVENT       = os.environ.get('EVENT', '')
ISSUE       = os.environ.get('ISSUE', '')
MAINTAINERS = set(os.environ.get('MAINTAINERS', '').split(','))
PACKAGES    = ('spm1d', 'rft1d', 'power1d', 'registration1d')
NEEDS       = 'needs-configuration'
INACTIVE    = timedelta(days=14)
ASK         = ('Your Configuration section is not valid. Please click ··· at the top right of your post above, '
               'choose Edit, paste the output of get_config() into the Configuration section, and save.')
CLOSE       = 'Closed automatically after 14 days of inactivity.'
OURS        = re.compile(r'(%s)(-\d+\.\d+)?' % '|'.join(PACKAGES))


def call(path, method='GET', body=None):
    url = path if path.startswith('http') else API + path
    req = urllib.request.Request(url, method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={'Authorization': f'Bearer {TOKEN}',
                                          'Accept': 'application/vnd.github+json',
                                          'X-GitHub-Api-Version': '2022-11-28'})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def pages(path):
    out, page = [], 1
    while True:
        sep  = '&' if '?' in path else '?'
        part = call(f'{path}{sep}per_page=100&page={page}')
        out += part
        if len(part) < 100:
            return out
        page += 1


def section(body, name):
    m = re.search(r'^###\s+' + re.escape(name) + r'\s*$(.*?)(?=^###\s|\Z)', body, re.M | re.S)
    return m.group(1).strip() if m else None


def labels_for(body):
    package = section(body, 'Package')
    config  = section(body, 'Configuration')
    if package not in PACKAGES or config is None:
        return None
    lines = [l.strip() for l in config.splitlines() if l.strip() and not l.strip().startswith('```')]
    m = re.fullmatch(r'(\S+)\s+(\d+)\.(\d+)(\.\S+)?', lines[0]) if lines else None
    if not m or m.group(1) != package:
        return None
    return {package, f'{package}-{m.group(2)}.{m.group(3)}'}


def ensure_label(name):
    try:
        call('/labels/' + urllib.parse.quote(name))
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        call('/labels', 'POST', {'name': name, 'color': 'd93f0b' if name == NEEDS else '0e8a16'})


def check(number):
    issue = call(f'/issues/{number}')
    if issue['user']['login'] in MAINTAINERS or 'pull_request' in issue:
        return
    body    = issue['body'] or ''
    current = {l['name'] for l in issue['labels']}
    wanted  = labels_for(body)
    if wanted is None:
        if NEEDS not in current:
            ensure_label(NEEDS)
            call(f'/issues/{number}/labels', 'POST', {'labels': [NEEDS]})
            call(f'/issues/{number}/comments', 'POST', {'body': ASK})
        return
    for name in current:
        if name == NEEDS or (OURS.fullmatch(name) and name not in wanted):
            call(f'/issues/{number}/labels/' + urllib.parse.quote(name), 'DELETE')
    add = sorted(wanted - current)
    for name in add:
        ensure_label(name)
    if add:
        call(f'/issues/{number}/labels', 'POST', {'labels': add})


def close_inactive():
    now = datetime.now(timezone.utc)
    for issue in pages('/issues?state=open'):
        if 'pull_request' in issue or not issue['comments']:
            continue
        last = pages(f'/issues/{issue["number"]}/comments')[-1]
        when = datetime.fromisoformat(last['created_at'].replace('Z', '+00:00'))
        if last['user']['login'] in MAINTAINERS and now - when > INACTIVE:
            call(f'/issues/{issue["number"]}/comments', 'POST', {'body': CLOSE})
            call(f'/issues/{issue["number"]}', 'PATCH', {'state': 'closed', 'state_reason': 'not_planned'})


if EVENT == 'issues':
    check(ISSUE)
else:
    close_inactive()
