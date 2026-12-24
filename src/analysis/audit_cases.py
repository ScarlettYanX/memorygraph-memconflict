import csv,json,sqlite3
from pathlib import Path
from contextlib import closing
r=Path.cwd(); out=Path(__import__('os').environ['MG_AUDIT_OUT']).resolve();out.mkdir(exist_ok=True)
files=list(dict.fromkeys(x['source'] for x in csv.DictReader(open('results/first-eight-official-scores.csv'))))
mar=['0:dialogue_turn_8:14','3:dialogue_turn_1:0','3:dialogue_turn_2:2']
mic=['2:dialogue_turn_1:0','3:dialogue_turn_1:0']
old='0:dialogue_turn_2:2';job='3:dialogue_turn_3:4';new='3:dialogue_turn_4:6'
src=[mar,mar,mic,[old,job,new],mic,[old,job],[old,new],[old,new]]
notes=['约会和结婚分别入图为 relationship_status 和 married_person，未见版本连接。Recall 五条都没有直接的婚姻更新。回答把证据不足推成没有变化。','两种婚姻事实均有 Claim。Recall 第4条给出旧约会状态，改名讨论不能证实已经结婚。模型另推单身→约会。','单身和正在交往都入图，同一状态谓词下旧值仍 active，未见修订边。Recall 未取回直接更新；仅出现 Michelle 名字不能证明交往。','新创业身份、公司、职位和行业及旧职位行业均有对应 Claim；未形成统一职业状态版本链。最早可直接确认的关键证据缺口在 Recall，前五条未提供职业转换。模型答成职业稳定。','新旧关系状态均入图但没有显式修订。Recall 有关系讨论和旧单身声明，缺少最直接的交往更新。判分接受变化方向，但答案未提 Michelle Williams。官方认定命中不能证明直接的新状态原文已召回。','旧雇主在原文中是小写描述，在图中是 employer_type；新公司名嵌在 current_employment_status 中。这是最早的表示不对齐，不能认定模型本应从描述推断专名。Recall 两条直接公司陈述均未命中，回答误推公司内部政策改变。','新旧职位没有明确版本边，但 Recall 的第1和第3条直接支持变化方向，作答满分。没有证据表明状态并存导致本题失分。','Recall 第2条明确给出 Education，第5条同时给出 manufacturing company 与 retail space。答案混写企业类型和旧行业而获半分。白盒零命中与实际新行业原文抵触，不能归为 Recall 漏召回。']
a=['# 首八题离线证据审计','使用冻结首八题清单与该次 Recall、预测和判分。图谱只读；原文限答题时可见前缀。生命周期为数据库读取时字段，同时给出系统起止及关系时间。缺失修订边对召回的因果贡献未单独验证。']
for f,keys,n in zip(map(Path,files),src,notes):
 d=json.loads(f.read_text());unit=f.parents[2];db=unit/'memory.db';rec=r/d['answer_trace']/'recall.jsonl'
 a+=['## '+f.parent.name,n,'**问题** '+d['question'],'**参考** '+d['answer'],'### 原文、候选和已提交 Claim']
 with closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as c:
  c.row_factory=sqlite3.Row
  for k in keys:
   o=c.execute('select * from observations where source_key=?',(k,)).fetchone();sid,_,ix=k.split(':');i=int(ix)+1
   a += [f'**S{sid} M{i:02}** {k}', '> '+o['content']]
   for bp in unit.glob(f'traces/*__s{sid}__m*/batch-result.json'):
    b=json.loads(bp.read_text())
    if b['message_first']<=i<=b['message_last']:
     tr=r/b['trace'];raw=json.loads((tr/'raw-candidates.json').read_text());a+=['源消息对应原始候选：'+json.dumps([(x['predicate'],x['object']) for x in raw['claims'] if any(v['observation_id']==f'M{i:02}' for v in x['evidence_spans'])],ensure_ascii=False),'批次审计：'+str(tr)];break
   rows=list(c.execute('select c.id,s.canonical_name subject,c.predicate,coalesce(e.canonical_name,c.object_value_json) value,c.lifecycle,c.system_from,c.system_to,v.excerpt from claim_evidence v join claims c on c.id=v.claim_id join entities s on s.id=c.subject_entity_id left join entities e on e.id=c.object_entity_id where v.observation_id=?',(o['id'],)))
   for x in rows:
    rel=[dict(v) for v in c.execute('select relation,from_claim_id,to_claim_id,created_at from claim_relations where from_claim_id=? or to_claim_id=?',(x['id'],x['id']))];a+=['- '+json.dumps(dict(x,relations=rel),ensure_ascii=False)]
   if not rows:a+=['没有以此消息为证据的已提交 Claim。']
 a+=['### 实际 Recall','查询：'+json.dumps([json.loads(l)['request']['params'].get('arguments') for l in rec.read_text().splitlines()],ensure_ascii=False)]
 for i,x in enumerate(d['Retrieved_Memories'],1):a+=[f"{i}. {x['created_at']}（检索分 {x['score']}） {x['memory']}"]
 e=d['Evaluation_Result'];a+=['### 实际作答与官方判分',d['prediction'],e['Judge_Method']+' '+json.dumps(e['Metrics']),e['Reasoning'],'评分：'+str(f),'Recall：'+str(rec),'数据库：'+str(db)]
(out/'first-eight-case-report.md').write_text('\n\n'.join(a)+'\n');print(len(files),len(a))
