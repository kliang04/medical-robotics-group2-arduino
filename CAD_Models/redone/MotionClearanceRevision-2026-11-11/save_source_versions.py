"""Save the validated edits to their existing Fusion source documents."""
import adsk.core
import adsk.fusion
import json
from pathlib import Path
import traceback

try:
    out=Path(__file__).resolve().parent
    report=json.loads((out/"source_revision_report.json").read_text(encoding="utf-8"))
    assert "top_plate" in report and "redone_bar" in report
    app=adsk.core.Application.get()
    saved=[]
    for kind,description in (
        ("top_plate","Correct stand sockets to 10 mm total depth and preserve both slider relief passages"),
        ("redone_bar","Match both rail openings as centred 8.5 x 8.5 mm rectangles for 8 mm rails")):
        doc=next(d for d in app.documents if d.dataFile and d.dataFile.id==report[kind]["document_id"])
        doc.activate()
        design=adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))
        assert all(f.healthState==adsk.fusion.FeatureHealthStates.HealthyFeatureHealthState
                   for f in design.rootComponent.features)
        if doc.isModified:
            assert doc.save(description)
        saved.append({"kind":kind,"name":doc.name,"datafile_id":doc.dataFile.id,
                      "version":doc.dataFile.versionNumber,"modified":doc.isModified,
                      "complete":doc.dataFile.isComplete})
    (out/"saved_source_versions.json").write_text(json.dumps(saved,indent=2),encoding="utf-8")
    next(d for d in app.documents if d.name=="Assembled Robot Redone").activate()
    print("SOURCE VERSION SAVE RESULTS",saved)
except Exception:
    print(traceback.format_exc())
