import json
from pathlib import Path
from rym_api import film, share
from rym_api.agents import load_agents

AGENTS, HOUSE = load_agents(Path(__file__).resolve().parents[1] / 'agents')
CAST = dict(manager='status-requester', meeting=['ownership-assigner','escalator','product-owner'], technicians=['senior-on-notice','l1-oracle'], domain='it')

def parse(n, lines, **extra):
    return film.parse_scene(json.dumps(dict(lines=lines, **extra)), n, film.scene_cast(CAST,n,AGENTS), CAST, 'Can I have a raise?')

def test_opening_once_and_employee_can_respond():
    r = parse(1,[dict(speaker='you',text='Can I have a raise?'),dict(speaker='you',text='I would like a raise.'),dict(speaker='status-requester',text='Certainly.'),dict(speaker='you',text='When?')])
    assert [l['text'] for l in r['lines']] == ['Certainly.','When?']

def test_customer_is_separate_and_survives_signed_history():
    r = parse(2,[dict(speaker='customer',text='Please stop.'),dict(speaker='you',text='I will tell my manager.')])
    assert [l['speaker'] for l in r['lines']] == ['customer','you']
    sig = share.sign_scene(b'key','q',CAST,2,r)
    assert share.verify_scene(b'key','q',CAST,2,r,sig)
    earlier = [parse(1,[dict(speaker='status-requester',text='Certainly.')]),r]
    assert 'Customer: Please stop.' in film._story(film.clean_previous(earlier,CAST,3),{})
    assert parse(1,[dict(speaker='customer',text='Hello')]) is None

def test_character_aliases_are_not_job_titles():
    r = parse(2,[dict(speaker='status-requester',text='Ownership Assigner, please ask the Senior on Notice.')])
    assert r['lines'][0]['text'] == 'Operations Manager, please ask the Senior Engineer.'

def test_comedy_plan_persists_and_rejects_unknown_values():
    p=film.clean_plan(dict(truth='x',comedy_style='wit',user_stance='literalist'))
    assert 'Comedy style: wit' in film._plan_text(p,2)
    assert 'literalist' in film._plan_text(p,5)
    p=film.clean_plan(dict(truth='x',comedy_style='unknown',user_stance=['x']))
    assert 'comedy_style' not in p and 'user_stance' not in p

def test_visual_allowlist():
    for kind in ('paper_stack','clock_jump','lights_out','not-a-real-effect'):
        r=parse(4,[dict(speaker='you',text='Look.')],visual=kind)
        assert r['visual'] == (None if kind.startswith('not') else kind)

def test_prompt_opening_and_guest_roles():
    s,_=film.build_prompt(HOUSE,1,film.scene_cast(CAST,1,AGENTS),'q',[],{})
    assert 'Start with the manager responding' in s and 'comedy_style' in s
    s,_=film.build_prompt(HOUSE,2,film.scene_cast(CAST,2,AGENTS),'q',[],{})
    assert 'external customer, optional guest' in s
