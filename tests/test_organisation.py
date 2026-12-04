import json
import random
from pathlib import Path
from rym_api.agents import load_agents
from rym_api import film

AGENTS, HOUSE = load_agents(Path(__file__).resolve().parents[1] / 'agents')

def test_all_characters_have_mandate():
    assert len(AGENTS) == 37
    for agent in AGENTS.values():
        assert agent.job_title and agent.authority and agent.authority_limits
        assert agent.job_title in agent.sheet()
        assert agent.public()['job_title'] == agent.job_title

def test_salary_routed_even_with_wrong_preferred_character():
    for seed in range(20):
        cast = film.pick_cast(AGENTS, 'volunteerer', random.Random(seed), 'it', 'Can I have a salary increase?')
        assert cast['manager'] in ('status-requester', 'offline-taker')
        assert 'volunteerer' in cast['meeting']
        assert 'hr-partner' in cast['technicians']
        assert film.validate_cast(cast, AGENTS) == cast

def test_unknown_request_preserves_preference():
    cast = film.pick_cast(AGENTS, 'volunteerer', random.Random(1), 'it', 'Everything is working perfectly.')
    assert cast['manager'] == 'volunteerer'

def test_numbered_scene_reference_repaired():
    assert film.repair_meta_dialogue("That's the number I asked for in the first scene.") == "That's the number I asked for earlier."
    assert film.repair_meta_dialogue('My work was finished in scene one.') == 'My work was finished earlier.'
    assert film.repair_meta_dialogue('The incident response script failed.') == 'The incident response script failed.'

def test_final_scene_has_no_minutes_or_banner():
    cast = film.pick_cast(AGENTS, 'status-requester', random.Random(1), 'it', 'salary increase')
    raw = {'lines':[{'speaker':'you','text':'I asked for this in scene one.'}], 'minutes':{'title':'Debrief','decisions':['Closed']}, 'ending':{'type':'reorg','banner':'REORG'}, 'postmortem':{'type':'executive_email','title':'Success','issuer':'HR','sections':[{'label':'Outcome','text':'Closed.'},{'label':'Cost','text':'None.'}]}}
    result = film.parse_scene(json.dumps(raw),5,film.scene_cast(cast,5,AGENTS),cast)
    assert result['lines'][0]['text'] == 'I asked for this earlier.'
    assert result['minutes'] is None and result['ending'] is None
    assert result['postmortem']['title'] == 'Success'

def test_domain_routing_stays_in_workplace():
    for domain in ('it','corporate','public','healthcare','education','retail'):
        for q in ('salary increase','customer complaint','admin access','project deadline','unknown'):
            cast = film.pick_cast(AGENTS,None,random.Random(2),domain,q)
            assert all(AGENTS[s].works_in(domain) for s in film.film_cast_slugs(cast))
