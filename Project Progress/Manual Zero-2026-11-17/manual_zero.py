"""Manual alignment references for the independent V3 Redone assembly only."""
import adsk.core, adsk.fusion, builtins, json, math, traceback
from pathlib import Path
OUT = Path(__file__).resolve().parent
BASE = OUT.parent
p = BASE/'Pen Holder Fit-2026-11-17'/'revise_holder.py'
h = {'__file__':str(p),'MODE':None}
exec(compile(p.read_text(encoding='utf-8'),str(p),'exec'),h)
ASM=h['ASM']; FOLDER=h['FOLDER']; SOURCE=h['SOURCE']
snapshot=h['snapshot']; fileinfo=h['fileinfo']; des=h['des']; gn=h['gn']; world=h['world']
def write(name,data): (OUT/name).write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
def state(): return builtins._manual_zero_v7
def source_files(app,folder):
    ids=set(json.loads((BASE/'Independent Copy-2026-11-16'/'parts_copied.json').read_text(encoding='utf-8')))
    ids.add('urn:adsk.wipprod:dm.lineage:lU3YmXd1RX2ctD6akf078g')
    ids.update(f.id for f in folder.dataFiles)
    result={}
    for fid in sorted(ids):
        f=app.data.findFileById(fid); assert f, fid
        result[fid]=fileinfo(f)
    return result
def constraints(r): return [dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in r.allAssemblyConstraints]
REF_NAME='Manual Zero Guide - REFERENCE ONLY'
def P(x,y,z=0):return adsk.core.Point3D.create(x/10,y/10,z/10)
def V(s):return adsk.core.ValueInput.createByString(s)
def verify(tag):
    s=state();doc=s['doc'];d=des(doc);r=d.rootComponent;now=snapshot(doc)
    old={o['name']:o for o in s['before']['occurrences']};new={o['name']:o for o in now['occurrences']}
    changes=[name for name,o in old.items() if new.get(name)!=o]
    con={c['name']:c for c in constraints(r)}
    changed_constraints=[c['name'] for c in s['constraints'] if con.get(c['name'])!=c]
    changed_params=[name for name,exp in s['parameters'].items() if d.allParameters.itemByName(name).expression!=exp]
    current_sources=source_files(adsk.core.Application.get(),s['source'])
    original_ok=current_sources==s['originals']
    ref=[o for o in r.allOccurrences if o.component.name==REF_NAME]
    assert len(ref)<=1
    v=dict(verified=not changes and not changed_constraints and not changed_params and original_ok,
        existing_occurrences=len(old),changed_existing_occurrences=changes,changed_existing_constraints=changed_constraints,
        changed_existing_parameters=changed_params,original_files_count=len(current_sources),originals_unchanged=original_ok,
        reference_occurrences=len(ref),reference_solids=sum(o.component.bRepBodies.count for o in ref),
        old_external_references_unchanged=all(x in now['references'] for x in s['before']['references']),
        file=fileinfo(doc.dataFile),timeline=d.timeline.count,modified=doc.isModified)
    assert v['reference_solids']==0 and v['old_external_references_unchanged']
    write(tag,v);assert v['verified'],v
    return v
def plane_sketch(c,z,name):
    i=c.constructionPlanes.createInput();assert i.setByOffset(c.xYConstructionPlane,V(str(z)+' mm'))
    pl=c.constructionPlanes.add(i);pl.name=name+' plane';pl.isLightBulbOn=False
    sk=c.sketches.add(pl);sk.name=name;sk.isVisible=True
    return sk
def line(sk,x1,y1,x2,y2):
    ln=sk.sketchCurves.sketchLines.addByTwoPoints(P(x1,y1),P(x2,y2))
    ln.isConstruction=True;ln.isFixed=True;return ln
def text(sk,value,x,y,w=100,h=8,size=3):
    ti=sk.sketchTexts.createInput3("'"+value+"'",V(str(size)+' mm'))
    assert ti.setAsMultiLine(P(x,y),P(x+w,y+h),adsk.core.HorizontalAlignments.LeftHorizontalAlignment,adsk.core.VerticalAlignments.TopVerticalAlignment,0)
    return sk.sketchTexts.add(ti)
def edit():
    s=state();doc=s['doc'];doc.activate();d=des(doc);r=d.rootComponent;app=adsk.core.Application.get()
    assert snapshot(doc)==s['before'] and not doc.isModified
    assert not any(o.component.name==REF_NAME for o in r.allOccurrences)
    assert not any(f.name==REF_NAME for f in doc.dataFile.parentFolder.dataFiles)
    s['original_open_before']={x.dataFile.id:snapshot(x) for x in app.documents if x.dataFile and x.dataFile.id in s['originals']}
    app.executeTextCommand('PTransaction.Start "Manual zero reference guide only"')
    try:
        occ=r.occurrences.addNewExternalComponent(REF_NAME,doc.dataFile.parentFolder,adsk.core.Matrix3D.create())
        assert occ; s['ref_occ']=occ;c=occ.component
        c.description='Reference sketches only. No manufactured bodies. Manual zero is the unchanged assembly v7 pose. Not an automatic home or a speed limit.'
        pd=c.parentDesign
        defs=[('ManualZeroFrontGap','63.5977747947 mm','mm','Left front post inner face to left Bar sleeve front face; use 63.60 mm for manual setting.'),
            ('ManualZeroRearGap','49.4022252053 mm','mm','Rear cross-check 49.40 mm.'),
            ('ManualTestTravel','5 mm','mm','Initial test position bound +/-5 mm relative to manual zero. Not controller-enforced.'),
            ('ManualTestAngle','5 deg','deg','Initial pen arm angle bound +/-5 degrees. Not controller-enforced.'),
            ('ManualZeroPivotX','0.3 mm','mm','Existing motor and pen centreline X; do not use base centre X=0.'),
            ('ManualZeroPivotY','6.7977747947 mm','mm','Unchanged v7 pivot Y. +s is world +Y; zero arm points -Y.')]
        for name,val,unit,comment in defs:assert pd.userParameters.add(name,V(val),unit,comment)
        sk=plane_sketch(c,140,'01 Manual zero - top alignment')
        text(sk,'MANUAL ZERO  |  s = 0 mm  |  theta = 0 deg',-92,111,215,9,4)
        text(sk,'INITIAL TEST ONLY:  s +/-5 mm   |   theta +/-5 deg',-93,-119,218,9,3.6)
        text(sk,'REFERENCE ONLY - NO SOLIDS / NO SWITCHES',-93,-128,220,7,2.7)
        # Dimension extensions refer to the left front/rear guide-post inner faces.
        for y in [-86.5,-22.9022252053,37.0977747947,86.5]:line(sk,-97,y,-115,y)
        for a,b in [(-86.5,-22.9022252053),(37.0977747947,86.5)]:
            line(sk,-111,a,-111,b)
            line(sk,-113,a-2,-109,a+2);line(sk,-113,b-2,-109,b+2)
        text(sk,'FRONT GAP',-159,-54,45,7,3)
        text(sk,'63.60 mm',-159,-62,45,7,4)
        text(sk,'REAR CHECK',-159,62,45,7,3)
        text(sk,'49.40 mm',-159,54,45,7,4)
        cy=6.7977747947
        line(sk,.3,cy+16,.3,cy-58)
        for x,y in [(.3,cy),(.3,cy-50)]:
            line(sk,x-2,y,x+2,y);line(sk,x,y-2,x,y+2)
        # The +/-5 degree rays show only the local test angular bound.
        for deg in [-5,5]:
            a=math.radians(deg);line(sk,.3,cy,.3+50*math.sin(a),cy-50*math.cos(a))
        text(sk,'PEN TOWARD FRONT (-Y)',10,cy-53,90,7,3)
        line(sk,12,cy-50,5.3,cy-50)
        text(sk,'ARM PARALLEL TO RAILS',10,cy-12,90,7,3)
        line(sk,12,cy-12,2.3,cy-12)
        for delta in [-5,0,5]:
            y=-22.9022252053+delta;line(sk,-108,y,-101,y)
        # Proposed ink index locations on non-sliding, non-contact top surfaces.
        hs=plane_sketch(c,121.3,'02 Pen holder ink index - theta zero')
        line(hs,.3,13.7977747947,.3,15.2977747947)
        bs=plane_sketch(c,109.3,'03 Bar ink index - theta zero')
        line(bs,.3,18.7977747947,.3,20.7977747947)
        occ.isGrounded=True
        s['reference_sketch_names']=[x.name for x in c.sketches]
        s['reference_parameters']=defs
        # Make the existing relevant components visible; this changes display only.
        for o in r.allOccurrences:
            if o.name in ['Guide Rail:1','Guide Rail:2','Bar V3:1','Pen Holder V2:1']:o.isLightBulbOn=True
        assert d.computeAll()
        v=verify('ready_to_save.json')
        assert v['reference_occurrences']==1 and all(int(f.healthState)==0 for f in c.features)
        # New external reference documents can be in-memory without a DataFile.
        # Only original documents that were already open before this edit need auditing here.
        for fid,old_snapshot in s['original_open_before'].items():
            matches=[]
            for odoc in app.documents:
                try:
                    if odoc.dataFile and odoc.dataFile.id==fid:matches.append(odoc)
                except RuntimeError:continue
            assert len(matches)==1 and snapshot(matches[0])==old_snapshot
        app.executeTextCommand('PTransaction.Commit')
    except:
        app.executeTextCommand('PTransaction.Abort');raise
    write('manual_zero_definition.json',dict(reference_pose='Saved assembly v7; all existing positions unchanged',
        zero=dict(front_left_gap_mm=63.5977747947,rear_left_gap_mm=49.4022252053,
            moving_face_world_y_mm=-22.9022252053,fixed_front_face_world_y_mm=-86.5,
            measurement_example_world_x_z_mm=[-97,96],pivot_xy_mm=[.3,cy],pen_xy_mm=[.3,cy-50],
            arm_direction='World -Y; holder long edges parallel to guide rails',
            pen_holder_ink_line_xyz_mm=[[.3,13.7977747947,121.25],[.3,15.2977747947,121.25]],
            bar_ink_line_xyz_mm=[[.3,18.7977747947,109.25],[.3,20.7977747947,109.25]]),
        test_domain=dict(s_mm=[-5,5],theta_deg=[-5,5],within_verified_domain=True,controller_enforced=False,speed_verified=False),
        note='Reference sketches indicate where to mark with a thin ink line. No physical engraving, material removal, switches or firmware changes.'))
    print('MANUAL ZERO REFERENCE CREATED: NO OLD GEOMETRY, POSES, CONSTRAINTS OR PART VERSIONS CHANGED; NOT YET SAVED')
    top_view()
def top_view():
    s=state();s['doc'].activate();app=adsk.core.Application.get();vp=app.activeViewport;cam=vp.camera
    cam.cameraType=adsk.core.CameraTypes.OrthographicCameraType
    cam.eye=P(-15,0,500);cam.target=P(-15,0,0);cam.upVector=adsk.core.Vector3D.create(0,1,0)
    cam.isSmoothTransition=False;cam.isFitView=True;vp.camera=cam;adsk.doEvents();vp.fit();adsk.doEvents()
    assert vp.saveAsImageFile(str(OUT/'manual_zero_top.png'),1600,1100)
    print('MANUAL ZERO TOP VIEW EXPORTED')
def recover_aborted():
    s=state();doc=s['doc'];now=snapshot(doc)
    for key in ['occurrences','references','timeline_count']:assert now[key]==s['before'][key],key
    assert source_files(adsk.core.Application.get(),s['source'])==s['originals']
    f=doc.dataFile;assert f.versionNumber==7
    assert doc.close(False);s['doc']=adsk.core.Application.get().documents.open(f,True)
    assert snapshot(s['doc'])==s['before']
    print('ABORTED REFERENCE-ONLY TRANSACTION DISCARDED; SAVED v7 BASELINE VERIFIED')
def reference_signature(occ):
    c=occ.component
    def rp(pt):return [round(v*10,7) for v in (pt.x,pt.y,pt.z)]
    sketches=[]
    for sk in c.sketches:
        curves=[dict(start_mm=rp(sk.sketchToModelSpace(ln.startSketchPoint.geometry)),
            end_mm=rp(sk.sketchToModelSpace(ln.endSketchPoint.geometry)),construction=ln.isConstruction,fixed=ln.isFixed)
            for ln in sk.sketchCurves.sketchLines]
        sketches.append(dict(name=sk.name,lines=curves,texts=[tx.text for tx in sk.sketchTexts],visible=sk.isVisible))
    return dict(name=c.name,description=c.description,bodies=c.bRepBodies.count,sketches=sketches,
        planes=[dict(name=p.name,origin_mm=rp(p.geometry.origin)) for p in c.constructionPlanes],
        parameters=[dict(name=p.name,value=round(p.value,10),unit=p.unit) for p in c.parentDesign.userParameters],
        grounded=occ.isGrounded,transform=[round(v,10) for v in occ.transform2.asArray()])
def save():
    s=state();doc=s['doc'];assert doc.dataFile.id==ASM and doc.dataFile.parentFolder.id==FOLDER
    d=des(doc);occ=next(o for o in d.rootComponent.allOccurrences if o.component.name==REF_NAME)
    for sk in occ.component.sketches:
        sk.arePointsShown=False;sk.areProfilesShown=False;sk.areConstraintsShown=False
    top_view()
    assert not any(v.name=='Manual zero - front gap 63.60 mm' for v in d.namedViews)
    assert d.namedViews.add(adsk.core.Application.get().activeViewport.camera,'Manual zero - front gap 63.60 mm')
    s['reference_signature']=reference_signature(occ);write('reference_signature_before_save.json',s['reference_signature'])
    verify('pre_save_verification.json');assert doc.isModified
    assert doc.save('Add reference-only manual zero guide: front left gap 63.60 mm, rear check 49.40 mm, pen arm forward parallel to rails; initial position test range +/-5 mm and +/-5 deg. No switches, solid geometry, existing poses, constraints, or control code changed.')
    print('COPIED ASSEMBLY MANUAL ZERO GUIDE SAVE REQUESTED')
def reopen():
    s=state();doc=s['doc'];assert not doc.isModified
    assert doc.dataFile.isComplete and all(ref.dataFile.isComplete for ref in doc.documentReferences)
    verify('saved_verification.json');f=doc.dataFile.latestVersion
    assert f.versionNumber==8 and f.parentFolder.id==FOLDER
    assert doc.close(False);s['doc']=adsk.core.Application.get().documents.open(f,True);assert s['doc']
    v=verify('reopened_verification.json');assert not s['doc'].isModified
    occ=next(o for o in des(s['doc']).rootComponent.allOccurrences if o.component.name==REF_NAME)
    assert occ.documentReference.dataFile.parentFolder.id==FOLDER and occ.documentReference.dataFile.versionNumber==1
    assert occ.component.bRepBodies.count==0 and occ.component.sketches.count==3
    sig=reference_signature(occ);write('reference_signature_reopened.json',sig)
    assert sig==s['reference_signature']
    assert des(s['doc']).namedViews.itemByName('Manual zero - front gap 63.60 mm')
    write('assembly_after.json',snapshot(s['doc']))
    write('completion.json',dict(verified=True,assembly=fileinfo(s['doc'].dataFile),reference=fileinfo(occ.documentReference.dataFile),
        existing_geometry_and_poses_unchanged=True,original_files_count=len(s['originals']),originals_unchanged=True,
        reference_only=True,no_switches=True,no_firmware_changes=True,test_travel_mm=[-5,5],test_angle_deg=[-5,5],actual_speed_unverified=True))
    print('COMPLETE: ASSEMBLY v8 AND REFERENCE GUIDE v1 SAVED AND REOPENED; ALL EXISTING PARTS AND 13 SOURCE FILES UNCHANGED')
def inspect():
    app=adsk.core.Application.get()
    docs=[d for d in app.documents if d.dataFile and d.dataFile.id==ASM]
    assert len(docs)==1
    doc=docs[0]; assert doc.dataFile.parentFolder.id==FOLDER and not doc.isModified
    assert doc.dataFile.versionNumber==7 and doc.dataFile.latestVersionNumber==7
    d=des(doc); r=d.rootComponent
    src=next(f for f in doc.dataFile.parentProject.rootFolder.dataFolders if f.id==SOURCE)
    before=snapshot(doc)
    previous=json.loads((BASE/'Workspace Review-2026-11-17'/'assembly_after.json').read_text(encoding='utf-8'))
    assert before['occurrences']==previous['occurrences']
    assert before['references']==previous['references']
    assert all(o.documentReference.dataFile.parentFolder.id==FOLDER for o in r.allOccurrences if o.isReferencedComponent)
    s=dict(doc=doc,before=before,source=src,originals=source_files(app,src),constraints=constraints(r),
        visibility={o.name:o.isLightBulbOn for o in r.allOccurrences},parameters={p.name:p.expression for p in d.allParameters})
    builtins._manual_zero_v7=s
    write('assembly_before.json',before);write('original_files_before.json',s['originals'])
    faces={}
    for o in r.allOccurrences:
        if o.name not in ['Top Plate V3:1','Bar V3:1','Guide Rail:1','Guide Rail:2','Pen Holder V2:1']:continue
        faces[o.name]=[gn['body'](world(b,o.transform2),True) for b in o.component.bRepBodies]
    write('inspection.json',dict(file=fileinfo(doc.dataFile),design_intent=int(d.designIntent),
        modeling_in_assembly=getattr(d,'isModelingInAssemblyEnabled',None),root_sketches=r.sketches.count,
        root_planes=r.constructionPlanes.count,constraints=s['constraints'],visibility=s['visibility'],geometry=faces))
    assert snapshot(doc)==before
    print('MANUAL ZERO INSPECTION: v7 VERIFIED; 13 SOURCE FILES SNAPSHOTTED; NO CAD CHANGES')
def main():
    mode=globals().get('MODE','inspect')
    if mode=='inspect':inspect()
    elif mode=='edit':edit()
    elif mode=='view':top_view()
    elif mode=='save':save()
    elif mode=='reopen':reopen()
    elif mode=='recover':recover_aborted()
if globals().get('MODE') is not None:
    try:main()
    except:
        write('last_error.json',dict(mode=globals().get('MODE'),traceback=traceback.format_exc()));print(traceback.format_exc())
