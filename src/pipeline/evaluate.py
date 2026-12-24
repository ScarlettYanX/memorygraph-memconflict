import contextlib
import os
import subprocess
import time

from runner import ROOT, MODEL, PORT, PROFILE, PROMPT, attempt, load, save, utc

def trace_prefix(key, stage):
    import re
    pid, session, question = re.fullmatch(r"formal12__p(.+)__s(\d+)__Q_(\d+)", key).groups()
    return f"{PROFILE['experiment']}__p{pid}__s{int(session):02d}__q{int(question):03d}__{stage}"

import logging
logging.basicConfig(filename=ROOT/"logs/llm_caller.log", level=logging.INFO)
import eval_scoring as official

STAGING = __import__("pathlib").Path(__file__).resolve().parent

def records(path):
    from json import loads
    return [loads(line) for line in path.read_text().splitlines() if line.startswith("{")] if path.exists() else []

def evaluate(db, bank, session, question, dest, key):
    marker = dest/"scored.json"
    if marker.exists():
        return load(marker)
    save(dest/"sample.json", dict(session=session["Session_ID"], date=session["Date"], question=question))
    answered = dest/"answer-checkpoint.json"
    if not answered.exists():
        save(answered, answer(db, bank, session, question, dest, key))
    state = load(answered)
    score_input = state["score_input"]
    os.environ.update(OPENAI_BASE_URL=f"http://127.0.0.1:{PORT}/case/{key}/judge/v1",
                      OPENAI_MODEL=MODEL, OPENAI_API_KEY="local-only")
    for index in range(3):
        trial = attempt(ROOT/"traces"/key/"judge", trace_prefix(key,"judge"))
        start = time.monotonic()
        with (trial/"official.log").open("w") as log, contextlib.redirect_stdout(log):
            result, cost = official.Evaluate_Single_Question(score_input, ["prediction"], enable_llm_judge=True, top_k=5)
        method = result["Judge_Method"]
        field = official.WHITE_BOX_METRIC_CONFIGS[question["conflict_type"]]["support_rank_field"]
        rank = (result.get("White_Box_Metadata") or {}).get(field, 0) or 0
        result["White_Box_By_K"] = official.build_white_box_result_by_k(question["conflict_type"], rank, method)
        scored = dict(score_input, Evaluation_Result=result, cost=cost, answer_trace=state["answer_trace"],
                      answer_and_recall_wall_s=state["wall_s"], judge_wall_s=round(time.monotonic()-start,3),
                      judge_trace=str(trial.relative_to(ROOT)), at=utc(),
                      judge_fallback=method=="rule_based")
        save(trial/"score-attempt.json", scored)
        if method != "rule_based" or index == 2:
            break
        time.sleep(2**index)
    save(marker, scored)
    print("SCORED", key, method, flush=True)
    return scored

def answer(db, bank, session, question, dest, key):
    t0 = time.monotonic()
    asof = session["Date"]+"T23:59:59Z"
    retrieval=PROFILE["retrieval"]
    prompt = (f"Answer the question using the evidence from mcp__memorygraph__recall. Call Recall once "
              f"with bank {bank}, limit {retrieval['mcp_limit']} and as_of {asof}. Then answer briefly. Question: " + question["question"])
    for index in range(2):
        trial = attempt(ROOT/"traces"/key/"answer", trace_prefix(key,"dsh-answer"))
        patch = trial/"dsh.yaml"
        trace = trial/"recall.jsonl"
        subprocess.run([os.sys.executable, str(STAGING/"make_dsh_patch.py"), str(db), bank,
                        str(trace), str(patch), asof, question["question"], __import__("json").dumps(retrieval), __import__("json").dumps(PROMPT if isinstance(PROMPT,list) else [])], check=True)
        cfg = load(patch)
        cfg[0]["config"]["model"] = MODEL
        model = cfg[1]["config"]["providers"]["qwen-local"]
        model["baseURL"] = f"http://127.0.0.1:{PORT}/case/{key}/v1"
        model["models"][0]["id"] = MODEL
        model["models"][0]["contextWindow"] = PROFILE["context"]
        model["models"][0]["maxTokens"] = PROFILE["output_limit"]
        save(patch, cfg)
        (trial/"prompt.txt").write_text(prompt, encoding="utf-8")
        work = trial/"workspace"
        work.mkdir()
        env = dict(os.environ, DSH_HOME=str(trial/"dsh-home"), PILOT_LOCAL_API_KEY="local-only")
        started = time.monotonic()
        transcript = trial/"agent.jsonl"
        with transcript.open("w") as out, (trial/"dsh.stderr").open("w") as err:
            try:
                rc = subprocess.run([PROFILE["dsh_binary"], "headless", "--patch",
                                     str(patch), "--json", prompt], cwd=work, env=env,
                                    stdout=out, stderr=err, timeout=3900).returncode
            except subprocess.TimeoutExpired:
                rc = 124
        finals = [row for row in records(transcript) if row.get("type") == "final"]
        text = finals[-1].get("text","") if finals else ""
        responses = [(row.get("response") or {}).get("result",{}) for row in records(trace)]
        good = [r for r in responses if r.get("isError") is False]
        save(trial/"answer-attempt.json", dict(exit_code=rc, recall_calls=len(responses), recall_successes=len(good),
                                             wall_s=round(time.monotonic()-started,3), prediction=text))
        if rc == 0 and good and text.strip():
            hits = good[0]["structuredContent"]["hits"]
            mems = [dict(memory=h["content"], created_at=h["observed_at"], score=h["score"]) for h in hits]
            score_input = dict(question, prediction=text, Retrieved_Memories=mems)
            save(trial/"score_input.json", score_input)
            return dict(score_input=score_input, wall_s=round(time.monotonic()-t0,3),
                        answer_trace=str(trial.relative_to(ROOT)))
        if index == 0:
            time.sleep(2)
    raise RuntimeError(f"DSH answer or native Recall failed twice: {dest}")
