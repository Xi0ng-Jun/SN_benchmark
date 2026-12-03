from harness_builder.gateway import Gateway, Usage


def test_last_slot_shared_by_developer_and_solver():
    g = Gateway(upstream_url='http://localhost', upstream_key='unused')
    a, b = [g.issue(n, 'dev', 'm') for n in ('developer', 'solver')]
    g.set_pool_caps('dev', {'requests': 1})
    c1, ok = g._admit(a, {'model':'m'}, 'POST'); assert ok is None
    c2, refused = g._admit(b, {'model':'m'}, 'POST'); assert refused[3] == 'budget'
    g._account(c2, Usage(), 'budget', {}); g._account(c1, Usage(requests=1), None, {})
    _, refused = g._admit(b, {'model':'m'}, 'POST'); assert refused[3] == 'budget'
