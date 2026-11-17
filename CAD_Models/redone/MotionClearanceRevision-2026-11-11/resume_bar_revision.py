"""Resume the bar revision after its first transaction was rolled back."""
from pathlib import Path
import json
import traceback
import adsk.core

try:
    folder=Path(__file__).resolve().parent
    helper=folder/"revise_sources.py"
    ns={"__file__":str(helper),"SKIP_MAIN":True}
    exec(compile(helper.read_text(encoding="utf-8"),str(helper),"exec"),ns)
    app=adsk.core.Application.get()
    doc=next(d for d in app.documents if d.dataFile and d.dataFile.id==ns["BAR_ID"])
    report=json.loads((folder/"source_revision_report.json").read_text(encoding="utf-8"))
    assert report["top_plate"]["total_socket_depth_mm"]==10
    report["redone_bar"]=ns["revise_bar"](app,doc)
    (folder/"source_revision_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    next(d for d in app.documents if d.name=="Assembled Robot Redone").activate()
    print("SOURCE REVISIONS COMPLETE; local exports saved. Ready to update assembly references.")
except Exception:
    print(traceback.format_exc())
