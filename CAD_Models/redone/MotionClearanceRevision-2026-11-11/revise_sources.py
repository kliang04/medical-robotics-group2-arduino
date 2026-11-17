"""Correct the actual top plate and bar referenced by Assembled Robot Redone.

Edits and local exports only. Cloud version saves and assembly reference updates
are a separate finalization step after geometric validation.
"""
import adsk.core
import adsk.fusion
import datetime
import json
from pathlib import Path
import traceback

OUT=Path(__file__).resolve().parent
TOP_ID="urn:adsk.wipprod:dm.lineage:fh1vc21mR2C_eukryfIA_A"
BAR_ID="urn:adsk.wipprod:dm.lineage:z6sq_nAITEeSJool_tr9fA"
HEALTHY=adsk.fusion.FeatureHealthStates.HealthyFeatureHealthState


def pt(p):
    return [round(v*10,7) for v in (p.x,p.y,p.z)]


def box(b):
    return {"min_mm":pt(b.boundingBox.minPoint),"max_mm":pt(b.boundingBox.maxPoint)}


def source_design(doc):
    return adsk.fusion.Design.cast(doc.products.itemByProductType("DesignProductType"))


def polygon_sketch(root,plane,name,points_mm):
    sk=root.sketches.add(plane)
    sk.name=name
    sk.isComputeDeferred=True
    pts=[sk.modelToSketchSpace(adsk.core.Point3D.create(*(v/10 for v in p))) for p in points_mm]
    assert all(abs(p.z)<1e-6 for p in pts), "Points are not on the chosen sketch plane"
    for a,b in zip(pts,pts[1:]+pts[:1]):
        line=sk.sketchCurves.sketchLines.addByTwoPoints(a,b)
        line.isFixed=True
    sk.isComputeDeferred=False
    assert sk.profiles.count==1
    return sk


def extrude_y(root,sk,length_mm,operation,name):
    zero=sk.sketchToModelSpace(adsk.core.Point3D.create(0,0,0))
    one=sk.sketchToModelSpace(adsk.core.Point3D.create(0,0,1))
    direction=one.y-zero.y
    assert abs(abs(direction)-1)<1e-6
    length=length_mm if direction>0 else -length_mm
    f=root.features.extrudeFeatures.addSimple(sk.profiles.item(0),
        adsk.core.ValueInput.createByReal(length/10),operation)
    f.name=name
    assert f.healthState==HEALTHY, f.errorOrWarningMessage
    sk.isVisible=False
    return f


def exports(des,stem):
    native=OUT/(stem+".f3d")
    mesh=OUT/(stem+".stl")
    ex=des.exportManager
    assert ex.execute(ex.createFusionArchiveExportOptions(str(native)))
    opts=ex.createSTLExportOptions(des.rootComponent,str(mesh))
    opts.isBinaryFormat=True
    opts.sendToPrintUtility=False
    opts.unitType=adsk.fusion.DistanceUnits.MillimeterDistanceUnits
    opts.meshRefinement=adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
    assert ex.execute(opts)
    return {"f3d":str(native),"stl":str(mesh)}


def revise_top(app,doc):
    doc.activate()
    des=source_design(doc)
    root=des.rootComponent
    assert root.bRepBodies.count==1
    assert des.userParameters.itemByName("stand_socket_depth") is None, "Already revised"
    body=root.bRepBodies.item(0)
    assert abs(body.volume*1000-73858.03555578158)<0.1
    manager=adsk.fusion.TemporaryBRepManager.get()
    before=manager.copy(body)
    rims=adsk.core.ObjectCollection.create()
    for profile in root.sketches.item(0).profiles:
        ap=profile.areaProperties()
        if abs(ap.area*100-475)<0.001 and profile.profileLoops.count==2:
            rims.add(profile)
    assert rims.count==4
    old_volume=body.volume*1000
    app.executeTextCommand('PTransaction.Start "Correct top plate socket depth and slider reliefs"')
    try:
        des.userParameters.add("stand_socket_depth",adsk.core.ValueInput.createByString("10 mm"),
            "mm","Total socket depth from mouth to original recess roof")
        des.userParameters.add("stand_socket_extension",
            adsk.core.ValueInput.createByString("stand_socket_depth - 0.5 mm"),"mm",
            "Downward extension; original recess is 0.5 mm")
        ext=root.features.extrudeFeatures.addSimple(rims,
            adsk.core.ValueInput.createByString("-stand_socket_extension"),
            adsk.fusion.FeatureOperations.JoinFeatureOperation)
        ext.name="Stand sockets - 10 mm total depth"
        cuts=[]
        for name,x0,x1 in (("Left",-67,-50),("Right",50,66)):
            sk=polygon_sketch(root,root.xYConstructionPlane,name+" slider relief - continue below plate",
                [(x0,67.5,0),(x1,67.5,0),(x1,85,0),(x0,85,0)])
            cut=root.features.extrudeFeatures.addSimple(sk.profiles.item(0),
                adsk.core.ValueInput.createByString("-stand_socket_extension"),
                adsk.fusion.FeatureOperations.CutFeatureOperation)
            cut.name=name+" slider passage - open full socket depth"
            sk.isVisible=False
            cuts.append(cut)
        assert des.computeAll()
        assert all(f.healthState==HEALTHY for f in [ext]+cuts)
        assert root.bRepBodies.count==1
        result=root.bRepBodies.item(0)
        assert result.isSolid
        lower=[f for f in result.faces if abs(f.boundingBox.minPoint.z+0.95)<1e-6
               and abs(f.boundingBox.maxPoint.z+0.95)<1e-6]
        areas=sorted(f.area*100 for f in lower)
        assert len(areas)==4 and all(abs(a-b)<0.001 for a,b in zip(areas,[431.25,431.25,475,475])),areas
        added=manager.copy(result)
        assert manager.booleanOperation(added,before,adsk.fusion.BooleanTypes.DifferenceBooleanType)
        assert abs(added.volume*1000-17218.75)<0.1
        bounds=box(added)
        assert abs(bounds["min_mm"][2]+9.5)<1e-5 and abs(bounds["max_mm"][2])<1e-5
        assert abs(result.volume*1000-old_volume-17218.75)<0.1
        app.executeTextCommand("PTransaction.Commit")
    except Exception:
        app.executeTextCommand("PTransaction.Abort")
        raise
    report={"document_id":doc.dataFile.id,"total_socket_depth_mm":10,"extension_mm":9.5,
        "reliefs_mm":[{"x":[-67,-50],"y":[67.5,85]},{"x":[50,66],"y":[67.5,85]}],
        "lower_end_areas_mm2":areas,"added_volume_mm3":added.volume*1000,
        "before_volume_mm3":old_volume,"after_volume_mm3":result.volume*1000,
        "added_material_bbox":bounds,"result_bbox":box(result),"solid":result.isSolid}
    report.update(exports(des,"Top_Plate_Redone_10mm_Depth_Slider_Reliefs"))
    print("TOP PLATE CORRECTED: total depth 10 mm; two slider passages retained.")
    return report


def revise_bar(app,doc):
    doc.activate()
    des=source_design(doc)
    root=des.rootComponent
    assert root.bRepBodies.count==2
    assert not any(f.name.startswith("Rail fit -") for f in root.features), "Already revised"
    body=next(b for b in root.bRepBodies if b.name=="Y bar (motor)")
    clamp=next(b for b in root.bRepBodies if b.name=="Belt clamp block")
    old_volume=body.volume*1000
    clamp_state=(clamp.volume,box(clamp),clamp.faces.count)
    assert abs(old_volume-50220.34458259477)<0.1
    operations=[]
    app.executeTextCommand('PTransaction.Start "Match rectangular rail openings to assembled rail axes"')
    try:
        for side,y0,length,old_poly,xc in (
            ("Left",0,30,[(3,2),(11.5,2),(11.5,10.5),(7.25,14.75),(3,10.5)],7.5),
            ("Right",5,20,[(184,2),(194.5,2),(194.5,10.5),(189.25,15.75),(184,10.5)],189.5)):
            plane=root.xZConstructionPlane
            if y0:
                normal_y=plane.geometry.normal.y
                assert abs(abs(normal_y)-1)<1e-6
                pi=root.constructionPlanes.createInput()
                assert pi.setByOffset(plane,adsk.core.ValueInput.createByReal(y0/10/normal_y))
                plane=root.constructionPlanes.add(pi)
                plane.name=side+" rail bearing entry plane"
                plane.isLightBulbOn=False
            fill=polygon_sketch(root,plane,side+" rail - original pentagon fill",
                [(x,y0,z) for x,z in old_poly])
            f=extrude_y(root,fill,length,adsk.fusion.FeatureOperations.JoinFeatureOperation,
                "Rail fit - "+side+" fill old roof and excess opening")
            assert root.bRepBodies.count==2
            rect=polygon_sketch(root,plane,side+" rail - centred 8.5 mm rectangle",
                [(xc-4.25,y0,1.75),(xc+4.25,y0,1.75),
                 (xc+4.25,y0,10.25),(xc-4.25,y0,10.25)])
            c=extrude_y(root,rect,length,adsk.fusion.FeatureOperations.CutFeatureOperation,
                "Rail fit - "+side+" 8.5 x 8.5 mm rectangular sliding fit")
            assert root.bRepBodies.count==2
            operations.extend([f,c])
        assert des.computeAll()
        assert all(f.healthState==HEALTHY for f in operations)
        body=next(b for b in root.bRepBodies if b.name=="Y bar (motor)")
        clamp=next(b for b in root.bRepBodies if b.name=="Belt clamp block")
        assert body.isSolid and clamp.isSolid
        assert clamp_state==(clamp.volume,box(clamp),clamp.faces.count), "Separate belt clamp changed"
        assert abs(body.volume*1000-old_volume-1433.125)<0.2
        assert box(body)=={"min_mm":[0,0,0],"max_mm":[208.25,30,16.75]},box(body)
        app.executeTextCommand("PTransaction.Commit")
    except Exception:
        app.executeTextCommand("PTransaction.Abort")
        raise
    report={"document_id":doc.dataFile.id,"opening_width_mm":8.5,"opening_height_mm":8.5,
        "rail_section_mm":[8,8],"nominal_clearance_per_side_mm":0.25,
        "rail_axes_in_bar_mm":[[7.5,6],[189.5,6]],"left_through_y_mm":[0,30],
        "right_through_y_mm":[5,25],"before_main_volume_mm3":old_volume,
        "after_main_volume_mm3":body.volume*1000,"belt_clamp_unchanged":True,
        "body_count":root.bRepBodies.count,"result_bbox":box(body),"physical_fit_tested":False}
    report.update(exports(des,"Redone_Bar_Matched_Rectangular_Rail_Openings"))
    print("REDONE BAR CORRECTED: two centred 8.5 x 8.5 mm rectangles; belt clamp unchanged.")
    return report


def main():
    app=adsk.core.Application.get()
    assert app.activeDocument.name=="Assembled Robot Redone"
    assembly_doc=app.activeDocument
    assembly=source_design(assembly_doc)
    top_occ=next(o for o in assembly.rootComponent.occurrences if o.name=="Top Plate Redone:1")
    bar_occ=next(o for o in assembly.rootComponent.occurrences if o.name=="Redone Bar:1")
    top_doc=top_occ.documentReference.referencedDocument
    bar_doc=bar_occ.documentReference.referencedDocument
    assert top_doc.dataFile.id==TOP_ID and bar_doc.dataFile.id==BAR_ID
    assert not top_doc.isModified and not bar_doc.isModified, "Preserve existing unsaved user work"
    assert (OUT/"before_doc_08_Top Plate Redone.f3d").exists()
    assert (OUT/"before_doc_10_Redone Bar.f3d").exists()
    report={"modified_utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "assembly_id":assembly_doc.dataFile.id,"cloud_saved":False}
    report["top_plate"]=revise_top(app,top_doc)
    (OUT/"source_revision_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    report["redone_bar"]=revise_bar(app,bar_doc)
    (OUT/"source_revision_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    assembly_doc.activate()
    print("SOURCE REVISIONS COMPLETE; local exports saved. Ready to update assembly references.")


if not globals().get("SKIP_MAIN",False):
    try:
        main()
    except Exception:
        print(traceback.format_exc())
