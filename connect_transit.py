"""Run from the Transit project root with Power BI closed. Requires Python 3.9+."""
import csv, json, re, shutil, tempfile
from pathlib import Path

root = Path.cwd()
dest = root / "TransitCSV"
report = Path("Transit.pbix.Report")
model = Path("Transit.pbix.SemanticModel")
if dest.exists():
    raise SystemExit("TransitCSV already exists. Move it aside before building another copy.")
ref = json.loads((report/"definition.pbir").read_text(encoding="utf-8-sig"))
if (report/ref["datasetReference"]["byPath"]["path"]).resolve() != model.resolve():
    raise SystemExit("Unexpected semantic model reference.")
specs = {
    "Shipments": ("data/processed/cleaned_orders.csv", "order_id order_purchase_timestamp seller_state customer_state is_late total_order_value delayed_order_value", ""),
    "Models": ("output/phase5/metrics.csv", "model recall precision roc_auc caught", "Algorithm Recall Precision AUC Caught"),
    "Scoring": ("output/phase6/august_orders.csv", "priority route late_flag total_order_value risk_score adjusted unusual", "Priority Lane Delayed Amount Original Adjusted Anomaly"),
    "Sellers": ("output/phase7/seller_watchlist.csv", "alias orders late late_rate late_brl", "Seller Volume Delayed Rate Exposure"),
    "Plan": ("output/phase7/action_plan.csv", "owner action measure source", "Team Action Indicator Source")
}
types = {'Shipments': '{{"Year", type text}, {"Month", type text}, {"Origin", type text}, {"Destination", type text}, {"Lane", type text}, {"Volume", Int64.Type}, {"Delayed", Int64.Type}, {"Sales", type number}, {"Exposure", type number}}', 'Scoring': '{{"Priority", type text}, {"Lane", type text}, {"Delayed", Int64.Type}, {"Amount", type number}, {"Original", type number}, {"Adjusted", type number}, {"Anomaly", Int64.Type}}', 'Models': '{{"Algorithm", type text}, {"Recall", type number}, {"Precision", type number}, {"AUC", type number}, {"Caught", Int64.Type}}', 'Sellers': '{{"Seller", type text}, {"Volume", Int64.Type}, {"Delayed", Int64.Type}, {"Rate", type number}, {"Exposure", type number}}', 'Plan': '{{"Team", type text}, {"Action", type text}, {"Indicator", type text}, {"Source", type text}}'}

def quote(s):
    return '"' + s.replace('#(', '#(#)(').replace('"','""') + '"'

def query(name):
    file, fields, labels = specs[name]
    path = root/file
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        missing = set(fields.split()) - set(reader.fieldnames or [])
        if name == "Models":
            missing |= {"phase"} - set(reader.fieldnames or [])
        if missing or not any(name != "Models" or row["phase"] == "test" for row in reader):
            raise ValueError(f"{file}: missing {missing} or no usable rows")
    steps = [f'Raw = Csv.Document(File.Contents({quote(str(path))}), [Delimiter=",", Encoding=65001, QuoteStyle=QuoteStyle.Csv])',
             'Headers = Table.PromoteHeaders(Raw, [PromoteAllScalars=true])']
    if name == "Shipments":
        steps += [
            'Typed = Table.TransformColumnTypes(Headers, {{"is_late", Int64.Type}, {"total_order_value", type number}, {"delayed_order_value", type number}}, "en-US")',
            'Places = Table.RenameColumns(Typed, {{"seller_state","Origin"},{"customer_state","Destination"}})',
            'Months = Table.AddColumn(Places,"Month",each Text.Start([order_purchase_timestamp],7),type text)',
            'Years = Table.AddColumn(Months,"Year",each Text.Start([Month],4),type text)',
            'Lanes = Table.AddColumn(Years,"Lane",each [Origin] & " → " & [Destination],type text)',
            'Valid = Table.SelectRows(Lanes, each not List.ContainsAny({[Month],[Origin],[Destination]}, {null,""}))',
            'Data = Table.Group(Valid, {"Year","Month","Origin","Destination","Lane"}, {{"Volume", each Table.RowCount(_), Int64.Type},{"Delayed", each List.Sum([is_late]), Int64.Type},{"Sales", each Number.Round(List.Sum([total_order_value]),2), type number},{"Exposure", each Number.Round(List.Sum([delayed_order_value]),2), type number}})'
        ]
    else:
        src = {"Models":'Table.SelectRows(Headers, each [phase] = "test")',"Sellers":"Table.FirstN(Headers,10)"}.get(name,"Headers")
        cols = "{" + ",".join(map(quote,fields.split())) + "}"
        pairs = "{" + ",".join("{"+quote(a)+","+quote(b)+"}" for a,b in zip(fields.split(),labels.split())) + "}"
        steps += [f"Selected = Table.SelectColumns({src}, {cols})",f"Data = Table.RenameColumns(Selected, {pairs})"]
    steps.append('Result = Table.TransformColumnTypes(Data, '+types[name]+', "en-US")')
    final = 'Result'
    if name == 'Scoring':
        final = 'Table.TransformColumns(Result, {{"Original", each Number.Round(_,9), type number},{"Adjusted", each Number.Round(_,9), type number}})'
    return "let\n    " + ",\n    ".join(steps) + "\nin\n    " + final

def patch(path, expr):
    text = path.read_text(encoding="utf-8-sig")
    parts = list(re.finditer(r'(?m)^([ \t]*)partition .+?=\s*m[ \t]*$', text))
    if len(parts) != 1:
        raise ValueError(f"Expected one M partition in {path.name}")
    start = parts[0].end()
    match = re.search(r'(?m)^([ \t]+)source\s*=[ \t]*(.*)$',text[start:])
    if not match:
        raise ValueError(f"Missing partition source in {path.name}")
    indent, inline = match.groups()
    end = start + match.end()
    old = [inline]
    while end < len(text):
        stop = text.find("\n",end+1)
        line = text[end+1:stop if stop >= 0 else len(text)]
        if line.strip() and (not line.startswith(indent) or not line[len(indent):].startswith((" ","\t"))):
            break
        old.append(line)
        end += len(line)+1
    source = "\n".join(old).strip()
    if "Binary.Decompress" not in source or not source.rstrip("` \n\t").endswith(")"):
        raise ValueError(f"Unexpected embedded query in {path.name}. No project created.")
    prefix = indent + ("\t" if "\t" in indent else "    ")
    replacement = indent+"source =\n"+"\n".join(prefix+line for line in expr.splitlines())
    path.write_text(text[:start+match.start()]+replacement+"\n"+text[end:],encoding="utf-8")

with tempfile.TemporaryDirectory(dir=root) as tmp:
    out = Path(tmp)/"TransitCSV"
    for folder in (report,model):
        shutil.copytree(folder,out/folder,ignore=shutil.ignore_patterns(".pbi",".platform"))
    tables = out/model/"definition/tables"
    for name in specs:
        patch(tables/(name+".tmdl"),query(name))
        print("Connected",name)
    measures = sum(len(re.findall(r"(?m)^\s*measure\s",p.read_text(encoding="utf-8-sig"))) for p in tables.glob("*.tmdl"))
    if measures != 18 or len(list((out/report).rglob("visual.json"))) != 52:
        raise ValueError("Unexpected report structure. No project created.")
    (out/"TransitCSV.pbip").write_text(json.dumps({"version":"1.0","artifacts":[{"report":{"path":str(report)}}],"settings":{"enableAutoRecovery":True}}),encoding="utf-8")
    out.rename(dest)
print("Open",dest/"TransitCSV.pbip","and select Home > Refresh.")
