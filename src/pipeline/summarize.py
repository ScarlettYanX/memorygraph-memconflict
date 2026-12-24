import csv
import json

def write_report(root, personas, expected):
    scored = sum(x["questions"] for x in personas)
    md = root/"reports/overview.md"
    md.write_text(f"# Evaluation\n\nScored questions: {scored} / {expected}\n")
    with (root/"reports/personas.csv").open("w",newline="") as file:
        writer=csv.DictWriter(file,fieldnames=["persona","status","questions","batches","messages","claims","empty","error"],extrasaction="ignore")
        writer.writeheader()
        writer.writerows(personas)
