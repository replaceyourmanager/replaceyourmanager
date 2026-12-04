"""Offline regression tests for the roast writer; no Flask or external provider required."""
import json
from pathlib import Path
from collections import Counter
from rym_api import film
from rym_api.agents import load_agents, PROFILE_FIELDS

AGENTS, HOUSE = load_agents(Path(__file__).resolve().parents[1] / 'agents')


def test_all_character_profiles_are_complete():
    assert len(AGENTS) == 37
    for agent in AGENTS.values():
        assert agent.schema_version == 2
        assert set(dict(agent.profile)) == set(dict(PROFILE_FIELDS))
        assert agent.persona and agent.persona in agent.sheet()


def test_satirical_thesis_and_causal_plan_survive():
    plan = film.clean_plan(dict(satirical_thesis='Visibility beats delivery', target='incentives',
                               central_contradiction='Autonomy requires approval', original_request='MCP',
                               ending_strategy='return to the request', escalation=['a','b','c','d'],
                               beats=[1,2,3,4], final_line='Still waiting.'))
    text = film._plan_text(plan, 5)
    assert 'Visibility beats delivery' in text and 'This scene\'s step: d' in text
    assert 'Still waiting.' in text and len(plan['beats']) == 2


def test_malformed_plan_arrays_do_not_crash():
    assert film.clean_plan({'truth':'x','beats':42,'mechanisms':[{}], 'escalation':False})['truth'] == 'x'


def test_context_keeps_stage_directions_and_actions():
    cast = dict(manager='ownership-assigner', meeting=['escalator'], technicians=['senior-on-notice'])
    raw = [{'lines':[{'speaker':'ownership-assigner','text':'Approved','action':'closes the folder','beat':True}]}]*2
    raw.append({'lines':[{'speaker':'ownership-assigner','text':'Attached'}], 'minutes':{'title':'Record','decisions':['Delay'], 'action_items':[{'owner':'you','item':'Review'}]}})
    story = film._story(film.clean_previous(raw, cast, 4), {})
    assert 'closes the folder' in story and '[silence]' in story and 'Action item: you: Review' in story


def test_roast_prompt_does_not_prime_with_audience_lines():
    boss=AGENTS['ownership-assigner']
    system,user=film.build_prompt(HOUSE, 1, [boss], 'MCP admin', [], {}, favourites=['EXACT OLD JOKE'])
    assert 'EXACT OLD JOKE' not in system and 'satirical_thesis' in system and 'MCP admin' in user
    assert 'Hard dialogue cap: 8' in system


def test_missing_ending_cannot_invent_a_rollback():
    result={'lines':[{'speaker':'ownership-assigner','text':'Still waiting.'}]}
    fallback={'ending':{'type':'rollback','banner':'BACK TO 2019','tagline':'Old process'}, 'slide':'Generic slide'}
    out=film.fill_gaps(result,fallback)
    assert not out.get('ending') and not out.get('slide')


def test_dialogue_cap_includes_final_line():
    lines=[{'speaker':'a','text':str(i),'beat':True} for i in range(8)]
    out=film.trim_lines(lines,3)
    assert [x['text'] for x in out]==['0','1','7']
    assert max(Counter(x['speaker'] for x in out).values())<=film.LINES_PER_SPEAKER
    assert sum(bool(x.get('beat')) for x in out)<=1


def test_ending_accepts_story_specific_tagline():
    assert film._clean_ending({'type':'rebrand','banner':'AI READY','tagline':'MCP still pending'})['tagline']=='MCP still pending'
