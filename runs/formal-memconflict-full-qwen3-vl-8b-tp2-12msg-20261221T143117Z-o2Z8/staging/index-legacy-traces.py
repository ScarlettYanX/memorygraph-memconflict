import csv
import json
import os
import re
from pathlib import Path

root = Path.cwd()
rows = []
for stage in sorted((root/"traces/wire").glob("*/*")):
    if not stage.is_dir():
        continue
    kind = {"answer":"dsh-answer", "judge":"official-llm-judge"}.get(stage.name)
    if not kind:
        continue
    archive = []
    for folder in sorted(stage.iterdir()):
        match = re.fullmatch(r"(\d{8})-(\d{6})-([0-9a-f]{32})",folder.name)
        if match:
            archive.append((folder,*match.groups()))
    for n,(folder,day,hms,internal_id) in enumerate(archive,1):
        alias = root/"traces"/"by-case"/stage.parent.name/f"{kind}__archived-request-{n:04d}__{day}T{hms}Z"
        alias.parent.mkdir(parents=True,exist_ok=True)
        if not alias.is_symlink():
            alias.symlink_to(os.path.relpath(folder,alias.parent), target_is_directory=True)
        summary = folder/"summary.json"
        status = json.loads(summary.read_text()).get("http_status") if summary.exists() else None
        rows.append([stage.parent.name,kind,day+"T"+hms+"Z",status,str(alias),str(folder),internal_id])
out = root/"traces/trace-name-index.csv"
with out.open("w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["case","stage","timestamp_utc","http_status","readable_path","original_path","random_uuid"])
    writer.writerows(rows)
