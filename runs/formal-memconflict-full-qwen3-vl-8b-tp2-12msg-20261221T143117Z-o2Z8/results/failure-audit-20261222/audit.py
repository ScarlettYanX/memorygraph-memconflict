import json,collections as C
from pathlib import Path
r=Path.cwd()
mon=json.loads(Path('logs/monitor.log').read_text().splitlines()[-1]); cut=mon['at']
def load(p):return json.loads(p.read_text())
def read(pat):
 for p in r.glob(pat):
  try:yield p,load(p)
  except FileNotFoundError:continue
def cause(e):
 for k,v in [('timezone','缺时区'),('isoformat','日期格式解析失败'),('invalid iso-8601','日期格式解析失败'),('max_output_tokens','输出截断'),('half-open','时间区间非法'),('predicate names','谓词名非法'),('boolean-valued','布尔值类型非法'),('number-valued','数值类型非法'),('example_id_leak','示例 ID 泄漏')]:
  if k in e.lower():return v
 return e
fails=C.Counter(); splits=C.Counter(); blocked=C.Counter(); status=C.Counter(); issues=C.Counter(); counts=C.Counter(); q=C.Counter(); quality=C.Counter(); zero=C.Counter(); details=[]
for p,x in read('units/*/traces/*/attempts/*/batch-attempt-result.json'):
 if x.get('ended','')<=cut and x['status']=='failed':
  k=cause(x.get('error') or x.get('native_error') or '未知');fails[k]+=1;details.append(dict(type='dream_failure',category=k,path=str(p),reason=x.get('error'),persona=x['persona'],session=x['session'],batch=x['key']))
for p,x in read('units/*/traces/*/split.json'):
 if x['at']<=cut:splits[cause(x['reason'])]+=1
for p,x in read('units/*/progress.json'):
 state='running' if x['status'] in ('dream','scoring') else x['status'];status[state]+=1
 if state=='blocked' and x['at']<=cut:
  k=cause(x['error']);blocked[k]+=1;details.append(dict(type='blocked',category=k,path=str(p),persona=x['persona'],questions=x['questions'],reason=x['error']))
status['not_started']=30-sum(status.values())
for p,x in read('units/*/traces/*/batch-result.json'):
 if x['ended']>cut:continue
 counts.update(batches=1,messages=x['count'],empty=int(x['empty_extraction']),raw_claims=x['generated_claims'] or 0)
 counts.update(x['metrics'])
 if x['generated_claims'] and not x['metrics']['committed']: counts['nonempty_zero_commit']+=1
 t=r/x['trace']
 a=load(t/'candidate-audit.json');counts.update(offset_rejects=a.get('offset_rejects',0),reference_rejects=a.get('reference_rejects',0))
 n=load(t/'native-dream-report.json')
 for pr in n['proposal_results']:
  v=pr['validation']
  if v['disposition']=='rejected':issues.update({i['code'] for i in v['issues']})
for p,x in read('units/*/questions/*/scored.json'):
 if x['at']>cut:continue
 e=x['Evaluation_Result'];q[e['Judge_Method']]+=1
 for k,v in e['Metrics'].items():
  if e.get('Applicable',{}).get(k,True) is False:continue
  quality[k]+=1
  if v==0:zero[k]+=1
  if 'answer_accuracy' in k and v<1:details.append(dict(type='answer_below_full',case=p.parent.name,path=str(p),metric=k,score=v,reason=e.get('Reasoning')))
data=dict(cutoff=cut,monitor=mon,persona_status=status,counts=counts,failures=fails,splits=splits,blocked=blocked,rejection_issues=issues,judge=q,metric_denominators=quality,metric_zeros=zero)
out=r/'results/failure-audit-20261222';out.mkdir(exist_ok=True)
(out/'summary.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
(out/'case-index.jsonl').write_text(''.join(json.dumps(d,ensure_ascii=False)+'\n' for d in details))
doc=['# MemConflict 全量评测失败分类',f'统计时点 {cut}。阶段计数彼此独立。失败按尝试计数，拆批按拆分记录计数，阻塞按 Persona 计数。','## 进度','|指标|数值|','|---|---:|']
doc.extend(f'|{k}|{v}|' for k,v in counts.items())
doc.extend(f'|Persona {k}|{v}|' for k,v in status.items())
doc+=['## 失败、拆批与阻塞','|原因|失败尝试|拆批|阻塞 Persona|','|---|---:|---:|---:|']
doc.extend(f'|{k}|{fails[k]}|{splits[k]}|{blocked[k]}|' for k in dict.fromkeys([*fails,*splits,*blocked]))
doc+=['## 成功批次中的候选拒绝','同一提案可同时命中多个原因。以下仅对最终成功落盘的批次统计，避免失败重试重复计数。','|原因代码|次数|','|---|---:|']
doc.extend(f'|{k}|{v}|' for k,v in issues.most_common())
doc+=['## 官方评分','评分方式：'+', '.join(f'{k}={v}' for k,v in q.items()),'|官方指标|零分|适用题数|','|---|---:|---:|']
doc.extend(f'|{k}|{zero[k]}|{v}|' for k,v in quality.items())
(out/'report.md').write_text('\n'.join(doc)+'\n')
print(json.dumps({k:v for k,v in data.items() if k!='monitor'},ensure_ascii=False))
