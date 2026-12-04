import json
import random
from pathlib import Path
from rym_api import film
from rym_api.agents import load_agents

ROOT = Path(__file__).resolve().parents[1]
AGENTS, HOUSE = load_agents(ROOT / 'agents')


def test_smaller_new_cast_and_legacy_compatibility():
    for domain in film.WORKPLACES:
        for seed in range(10):
            cast = film.pick_cast(AGENTS, None, random.Random(seed), domain, 'salary increase')
            assert len(cast['meeting']) == 1
            assert film.validate_cast(cast, AGENTS) == cast
            for n in range(1, 6):
                assert film.fallback_scene(n, cast, AGENTS, 'q', random.Random(seed))['lines']
    legacy = dict(manager='status-requester', meeting=['ownership-assigner','escalator','product-owner'], technicians=['senior-on-notice','l1-oracle'], domain='it')
    assert film.validate_cast(legacy, AGENTS) == legacy


def test_focus_preserves_setup_payoff_and_order():
    lines = [dict(speaker=s, text=str(i)) for i,s in enumerate(['a','b','c','d','e','b','a','f'])]
    out = film.focus_speakers(lines, 4)
    assert len({x['speaker'] for x in out}) <= 4
    assert out[0] == lines[0] and out[-1] == lines[-1]
    assert [int(x['text']) for x in out] == sorted(int(x['text']) for x in out)
    assert film.focus_speakers(lines[:3], 4) == lines[:3]


def test_scene_caps_and_full_legacy_history():
    cast = dict(manager='status-requester', meeting=['ownership-assigner','escalator','product-owner'], technicians=['senior-on-notice','l1-oracle'], domain='it')
    lines = [dict(speaker=s,text=str(i)) for i,s in enumerate(['you','status-requester','ownership-assigner','escalator','product-owner','senior-on-notice','you','status-requester'])]
    out = film.parse_scene(json.dumps({'lines':lines}), 2, film.scene_cast(cast,2,AGENTS), cast)
    assert len(out['lines']) <= 6 and len({x['speaker'] for x in out['lines']}) <= 4
    assert out['lines'][0]['text'] == '0' and out['lines'][-1]['text'] == '7'
    assert len(film.clean_previous([{'lines':lines}],cast,2)[0]['lines']) == 8
    assert film.SCENE_LINES[1] == 8


def test_direction_prompt_and_visual_changes():
    cast = film.pick_cast(AGENTS,None,random.Random(1),'it','salary increase')
    system,_ = film.build_prompt(HOUSE,2,film.scene_cast(cast,2,AGENTS),'q',[],{})
    assert 'one central comic premise' in system and 'Hard dialogue cap: 6' in system
    page = (ROOT/'site/index.html').read_text()
    assert "slug === 'status-requester' ? '#8198B5'" in page
    assert 'drop-shadow(0 0 1px #fff)' in page
    assert "const order = ['you', cast.manager" in page
