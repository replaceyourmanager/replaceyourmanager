import json
import random
from pathlib import Path
from rym_api import film, share
from rym_api.agents import load_agents
from rym_api.guard import scrub

AGENTS, HOUSE = load_agents(Path(__file__).resolve().parents[1] / 'agents')
CAST = dict(manager='product-owner', meeting=['escalator','kpi-alchemist','status-requester'], technicians=['senior-on-notice','l1-oracle'], domain='it')


def parse(n, **kwargs):
    return film.parse_scene(json.dumps({'lines':[{'speaker':'product-owner','text':'Closed.'}], **kwargs}), n, film.scene_cast(CAST,n,AGENTS), CAST)


def test_all_twelve_patterns_and_signed_plan():
    assert len(film.NARRATIVE_PATTERNS) == 12
    for key in film.NARRATIVE_PATTERNS:
        p = film.clean_plan({'pattern':key,'scene_sets':['office','coffee_machine','office','office']})
        assert p['pattern'] == key and key in film._plan_text(p,5)
        sig = share.sign_blob(b'x','plan',['q',CAST,p])
        assert share.verify_blob(b'x','plan',['q',CAST,p],sig)
        assert not share.verify_blob(b'x','plan',['q',CAST,{**p,'pattern':'changed'}],sig)


def test_flexible_sets_and_dialogue():
    for n in range(1,6):
        assert film.set_allowed('office',n,'it')
        assert not film.set_allowed('server_room',n,'retail')
    result = parse(3,set='office',lines=[{'speaker':'you','text':'Is it done?'},{'speaker':'senior-on-notice','text':'No.'}])
    assert result['set']=='office' and result['minutes'] is None
    assert len(result['lines']) == 2
    assert film.slugline(5,'office').startswith('INT.')


def test_optional_metadata_and_quiet_ending():
    r = parse(5,set='coffee_machine',visual=None,ending=None)
    backup = film.fallback_scene(5,CAST,AGENTS,'q',random.Random(1))
    r = film.fill_gaps(r,backup)
    assert all(r[k] is None for k in ('minutes','postmortem','ending','visual','slide'))


def test_minutes_can_occur_outside_scene_three():
    r = parse(2,set='inbox',minutes={'title':'Approval','decisions':['Delay'],'action_items':[]})
    assert r['minutes']['title']=='Approval'
    earlier = [parse(1,set='office'),r]
    assert 'MINUTES: Approval' in film._story(film.clean_previous(earlier,CAST,3),{})


def test_artifact_cleaning_signing_and_legacy_format():
    for kind in film.ARTIFACT_TYPES:
        raw = {'type':kind,'title':'Success','issuer':'HR','sections':[{'label':'Outcome','text':'No change.'},{'label':'Status','text':'Closed.'},None]}
        r = parse(5,postmortem=raw)
        assert len(r['postmortem']['sections']) == 2
        r = scrub(r,random.Random(1))
        sig = share.sign_scene(b'x','q',CAST,5,r)
        assert share.verify_scene(b'x','q',CAST,5,r,sig)
        r['postmortem']['sections'][0]['text']='Changed.'
        assert not share.verify_scene(b'x','q',CAST,5,r,sig)
    assert parse(5,postmortem={'title':'Legacy','root_cause':'A question'})['postmortem']['root_cause']=='A question'


def test_backup_works_for_every_domain():
    for domain in film.WORKPLACES:
        rng = random.Random(4)
        cast = film.pick_cast(AGENTS,None,rng,domain)
        for n in range(1,6):
            sc=film.fallback_scene(n,cast,AGENTS,'q',rng)
            assert sc['lines'] and film.set_allowed(sc['set'],n,domain)


def test_no_fixed_email_or_video_call_numbers_in_live_prompt():
    system,_ = film.build_prompt(HOUSE,1,film.scene_cast(CAST,1,AGENTS),'q',[],{})
    assert '4,812' not in system and '14 TILES' not in system
