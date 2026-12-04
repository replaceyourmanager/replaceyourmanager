import random
from rym_api.public_launch import Notices, BudgetCircuit, error_kind, choose_format
from rym_api.share import FilmStore

def test_notices_no_consecutive_repeat():
    notices = Notices(random.Random(1))
    previous = None
    for _ in range(100):
        n = notices.budget()
        assert n['error'] != previous and '1 FTE' in n['detail']
        previous = n['error']

def test_circuit_and_classification():
    now = [0]
    c = BudgetCircuit(10, lambda: now[0])
    assert not c.blocked()
    c.trip(); assert c.blocked()
    now[0] = 10; assert not c.blocked()
    assert error_kind(RuntimeError('LiteLLM HTTP 400: Budget has been exceeded')) == 'budget'
    assert error_kind(RuntimeError('LiteLLM HTTP 429: rate limit')) == 'rate_limit'
    assert error_kind(RuntimeError('connection refused')) == 'unavailable'

def test_auto_and_manual():
    assert choose_format('auto','Hi') == 'quick'
    assert choose_format('auto','word '*20) == 'sketch'
    assert choose_format('sitcom','Hi') == 'sitcom'

def test_report_details(tmp_path):
    store = FilmStore(tmp_path/'films.db')
    fid = store.save('q',{},[])
    assert store.report(fid,'privacy','test') == 1
    assert store.report_details(fid) == [('privacy','test')]
    store.delete(fid)
    assert store.report_details(fid) == []
