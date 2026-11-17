"""Read live assembly and source geometry. No cloud save or geometry changes."""
import adsk.core
import adsk.fusion
import json
import datetime
from pathlib import Path
import traceback

OUT = Path(__file__).resolve().parent


def pt(p):
    return [round(10*v, 7) for v in (p.x,p.y,p.z)]


def bb(obj):
    b=obj.boundingBox
    return {"min_mm":pt(b.minPoint),"max_mm":pt(b.maxPoint)}


def datafile(df):
    if not df:
        return None
    return {k:getattr(df,k,None) for k in ("name","id","versionNumber")}


def bodydata(body):
    r={"name":body.name,"bbox":bb(body),"volume_mm3":body.volume*1000,
       "solid":body.isSolid,"faces":[]}
    for i,f in enumerate(body.faces):
        fd={"index":i,"type":f.geometry.objectType,"area_mm2":f.area*100,
            "bbox":bb(f),"loops":[]}
        plane=adsk.core.Plane.cast(f.geometry)
        if plane:
            fd["origin_mm"]=pt(plane.origin)
            fd["normal"]=[plane.normal.x,plane.normal.y,plane.normal.z]
            fd["reversed"]=f.isParamReversed
        for loop in f.loops:
            edges=[]
            for e in loop.edges:
                ed={"type":e.geometry.objectType,"length_mm":e.length*10,
                    "start_mm":pt(e.startVertex.geometry) if e.startVertex else None,
                    "end_mm":pt(e.endVertex.geometry) if e.endVertex else None}
                circle=adsk.core.Circle3D.cast(e.geometry)
                if circle:
                    ed["center_mm"]=pt(circle.center)
                    ed["radius_mm"]=circle.radius*10
                edges.append(ed)
            fd["loops"].append({"outer":loop.isOuter,"edges":edges})
        r["faces"].append(fd)
    return r


def design_data(d, detailed=True):
    root=d.rootComponent
    result={"root":root.name,"timeline_count":d.timeline.count,
      "bodies":[bodydata(b) for b in root.bRepBodies],"parameters":[],"sketches":[],
      "features":[]}
    for p in d.allParameters:
        pd={"name":p.name,"expression":p.expression,"unit":p.unit}
        try: pd["value"]=p.value
        except: pass
        result["parameters"].append(pd)
    for feat in root.features:
        fd={"name":feat.name,"type":feat.objectType,"health":int(feat.healthState),
            "timeline_index":feat.timelineObject.index}
        try:fd["error"]=feat.errorOrWarningMessage
        except:pass
        result["features"].append(fd)
    for sk in root.sketches:
        sd={"name":sk.name,"profiles":[]}
        for i,p in enumerate(sk.profiles):
            ap=p.areaProperties()
            sd["profiles"].append({"index":i,"area_mm2":ap.area*100,
                "centroid_mm":pt(ap.centroid),"bbox":bb(p),
                "loop_count":p.profileLoops.count})
        result["sketches"].append(sd)
    return result


def main():
    app=adsk.core.Application.get()
    ass=adsk.fusion.Design.cast(app.activeProduct)
    assert app.activeDocument.name == "Assembled Robot Redone"
    OUT.mkdir(parents=True,exist_ok=True)
    report={"captured_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "active_document":app.activeDocument.name,"documents":[],"occurrences":[],"joints":[]}
    target_names=("Top Plate Redone","Redone Bar","Guide Rail")
    for i,doc in enumerate(app.documents):
        dd={"index":i,"name":doc.name,"datafile":datafile(doc.dataFile),
            "is_saved":doc.isSaved,"is_modified":doc.isModified}
        if any(n in doc.name for n in target_names):
            des=adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))
            dd["design"]=design_data(des)
            backup=OUT/("before_doc_%02d_%s.f3d"%(i,doc.name.replace(":","_")))
            if not backup.exists():
                dd["backup_exported"]=des.exportManager.execute(des.exportManager.createFusionArchiveExportOptions(str(backup)))
            dd["backup"]=str(backup)
        report["documents"].append(dd)
    for occ in ass.rootComponent.occurrences:
        od={"name":occ.name,"component":occ.component.name,"referenced":occ.isReferencedComponent,
            "transform_cm":occ.transform2.asArray(),"world_bbox":bb(occ)}
        if any(n in occ.component.name for n in target_names):
            od["local_bodies"]=[bodydata(b) for b in occ.component.bRepBodies]
            od["world_bodies"]=[{"name":b.name,"bbox":bb(b)} for b in occ.bRepBodies]
            try:od["reference_datafile"]=datafile(occ.documentReference.dataFile)
            except:pass
        report["occurrences"].append(od)
    for joint in ass.rootComponent.joints:
        jd={"name":joint.name,"motion":joint.jointMotion.objectType}
        for prop in ("occurrenceOne","occurrenceTwo"):
            try:jd[prop]=getattr(joint,prop).name
            except:pass
        try:jd["slideValue_cm"]=joint.jointMotion.slideValue
        except:pass
        report["joints"].append(jd)
    (OUT/"live_assembly_inspection.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("LIVE ASSEMBLY INSPECTION COMPLETE",OUT)


try:
    main()
except Exception:
    print(traceback.format_exc())
