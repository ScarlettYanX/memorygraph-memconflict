import json
from pathlib import Path
import pytest
from failure_policy import route
from datetime_parser import normalize_candidates
from span_relocator import hydrate
from query_expansion import expand
F=Path(__file__).parent/'fixtures'
@pytest.mark.parametrize('name,expected',[('Provider timestamp must include timezone','skip'),('illegal predicate','skip'),('invalid boolean','skip'),('undeclared entity','skip'),('not_verbatim','skip'),('max_output_tokens','split'),('context length','split'),('HTTP 503','retry'),('timed out','retry')])
def test_route(name,expected):
    assert route(name)==expected
def test_huaxin():
    v=json.loads((F/'3c2e-s8.json').read_text())
    _,d,a,_,_=hydrate(dict(output_text=json.dumps(v['candidates'])),v['bundle'])
    assert any(s.get('entity_handle_only') and s['status']=='not_verbatim' for s in a)
    assert 'current_employer_industry' in {c['predicate'] for c in d['claims']}
    assert 'current_employer' not in {c['predicate'] for c in d['claims']}
    assert any(s['local_id']=='clm_2' and s['status']=='not_verbatim' for s in a)
def test_undeclared_subject_and_object():
    v=json.loads((F/'9841-s6.json').read_text())
    original=v['candidates']['claims'][0]
    v['candidates']['claims'].append(dict(original,local_id='extra',subject_local_id='ent_1',object=dict(kind='entity',value='some activity')))
    _,d,_,_,missing=hydrate(dict(output_text=json.dumps(v['candidates'])),v['bundle'])
    assert len(missing)==6 and [c['object'] for c in d['claims']]==[dict(kind='string',value='some activity')]
@pytest.mark.parametrize('stamp,precision',[('2018','year'),('2022-02','month'),('2022-02-04','day'),('2022-02-04T01:00','timestamp')])
def test_precision(stamp,precision):
    d,a=normalize_candidates(dict(claims=[dict(local_id='c',object=dict(kind='string',value='v'),valid_from=stamp)]))
    assert a[0]['original']==stamp and a[0]['precision']==precision and d['claims'][0]['valid_from'].endswith('+00:00')
def test_question_only():
    assert expand('marital status?', [('marital','married single')])=='married single'
@pytest.mark.parametrize('error,calls,leaves',[('invalid boolean',1,1),('HTTP 503',3,1),('max_output_tokens',7,4)])
def test_runner_terminates_and_resumes(tmp_path,monkeypatch,error,calls,leaves):
    import importlib,sys
    run=tmp_path/'run';(run/'config').mkdir(parents=True)
    project=F.parents[1];cfg=json.loads((project/'configs/base_qwen3vl8b.yaml').read_text());cfg['experiment']='cpu'
    (run/'config/profile.json').write_text(json.dumps(cfg))
    (run/'config.snapshot.yaml').write_text('{"prompt":{}}')
    monkeypatch.chdir(run);sys.modules.pop('runner',None)
    runner=importlib.import_module('runner')
    attempted=[]
    def fail(*args):
        attempted.append(len(args[5]))
        raise runner.BatchProblem(error)
    monkeypatch.setattr(runner,'apply_batch',fail)
    monkeypatch.setattr(runner.time,'sleep',lambda s:None)
    params=(tmp_path/'absent.db','b','p',{'Session_ID':1},0,list(range(12)),run)
    result=runner.build(*params)
    assert len(attempted)==calls and len(result)==leaves
    assert all(x['status']=='skipped_error' for x in result)
    assert runner.build(*params)==result and len(attempted)==calls
