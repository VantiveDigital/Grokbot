"""Read-only workflow inventory rules. Never infer successful delivery."""
CORE = {
    'missed call text back': 'missed call text back',
    'inbound call': 'inbound call - create opportunity',
    'conversation ai': 'conversation ai - create opportunity',
    'contact form': 'ai studio contact form',
}
HELPERS = {'cooldown': 'missed call - 24h cooldown',
           'cancel reminder': 'missed call - cancel reminder'}
RETIRED = {'job completed = opp won', 'no review close',
           'trigger/review link clicked', 'review request, 3 tries, 7 days between each'}


def inventory(rows, profile='auto'):
    names = {}
    for row in rows:
        name = ' '.join((row.get('name') or '').casefold().split())
        names.setdefault(name.removeprefix('vantive - '), []).append(row.get('status'))
    rc1 = profile == 'rc1' or (profile == 'auto' and any(n in names for n in HELPERS.values()))
    expected = {**CORE, **HELPERS} if rc1 else dict(CORE)
    if not rc1 and 'published' in names.get('contact form', []):
        expected['contact form'] = 'contact form'
    state = {}
    for key, name in expected.items():
        matches = names.get(name, [])
        count = matches.count('published')
        state[key] = ('duplicate' if count > 1 else 'published' if count else
                      'draft' if matches else 'missing')
    conflicts = sorted(n for n, statuses in names.items() if rc1 and 'published' in statuses
                       and (n in RETIRED or n == 'contact form' or
                            n.startswith('archive - missed call text back')))
    return dict(profile='rc1' if rc1 else 'basic', standard=state, conflicts=conflicts)
