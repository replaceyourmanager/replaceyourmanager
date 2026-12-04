from pathlib import Path
import json
from rym_api import film
from rym_api.agents import load_agents
ROOT = Path(__file__).resolve().parents[1]
AGENTS,HOUSE=load_agents(ROOT/'agents')
RULES=(ROOT/'agents'/'_comedy_rules.md').read_text()

def test_individual_creative_personas():
    assert len({a.persona for a in AGENTS.values()}) == 37
    for a in AGENTS.values():
        assert len(a.persona.split()) >= 45
        assert a.persona.strip() in a.sheet()
        assert 'Job:' in a.sheet()
        assert 'Under pressure:' not in a.sheet()
        assert a.persona.strip() in a.system_prompt(HOUSE)

def test_film_does_not_inherit_single_reply_format():
    a=AGENTS['status-requester']
    s,_=film.build_prompt(HOUSE,1,[a],'Can I have a salary increase?',[],{},comedy_rules=RULES)
    assert 'Funny first' in s and 'organisation is dysfunctional' in s
    assert 'Never actually solve the problem' not in s
    assert 'Preferred artifact type:' not in s
    assert 'provisional' in s

def test_short_exchange_survives_parser_and_history():
    cast=dict(manager='status-requester',meeting=['ownership-assigner','escalator','product-owner'],technicians=['senior-on-notice','l1-oracle'],domain='it')
    lines=[{'speaker':'status-requester' if i%2==0 else 'you','text':f'Line {i}'} for i in range(8)]
    r=film.parse_scene(json.dumps({'lines':lines}),1,film.scene_cast(cast,1,AGENTS),cast,'q')
    assert [l['text'] for l in r['lines']]==[l['text'] for l in lines]
    assert len(film.clean_previous([r],cast,2)[0]['lines'])==8

def test_ui_dialogue_stays_outside_stage_and_captions_are_optional():
    s=(ROOT/'site'/'index.html').read_text()
    assert s.index('id="dialogue-zone"') < s.index('id="stage"')
    assert 'id="captions"' in s and '.dialogue-active:not(.show-subtitles) .subtitle' in s
