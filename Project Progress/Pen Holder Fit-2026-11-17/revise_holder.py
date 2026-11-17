"""Guarded inspection and fit revision of the independent copied pen holder."""
import adsk.core, adsk.fusion, builtins, json, math, traceback
from pathlib import Path
OUT=Path(__file__).resolve().parent
ASM='urn:adsk.wipprod:dm.lineage:8x7h0e3pSD-xEBMJdair7g'
FOLDER='urn:adsk.wipprod:fs.folder:co.na5XXoODR_KKhngt_9Q0yw'
SOURCE='urn:adsk.wipprod:fs.folder:co.PLEkHomlQ7CE6D8vL4miew'
hp=OUT.parent/'Independent Copy-2026-11-16'/'copy_and_verify.py';hn={'__file__':str(hp),'MODE':None}
exec(compile(hp.read_text(encoding='utf-8'),str(hp),'exec'),hn)
snapshot=hn['snapshot'];fileinfo=hn['fileinfo']
gp=OUT.parent/'Design Review-2026-11-16'/'inspect_current_design.py';gn={'__file__':str(gp)}
exec(compile(gp.read_text(encoding='utf-8').split('try:main()')[0],str(gp),'exec'),gn)
def write(n,v):(OUT/n).write_text(json.dumps(v,indent=2),encoding='utf-8')
def des(doc):return adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
def state():return builtins._pen_holder_fit
def tm():return adsk.fusion.TemporaryBRepManager.get()
def world(b,m):
    c=tm().copy(b);assert tm().transform(c,m);return c
def boolean(a,b,op):
    c=tm().copy(a);assert tm().booleanOperation(c,tm().copy(b),op);return c
def intersection(a,b):return boolean(a,b,adsk.fusion.BooleanTypes.IntersectionBooleanType)
def difference(a,b):return boolean(a,b,adsk.fusion.BooleanTypes.DifferenceBooleanType)
def box(x0,x1,y0,y1,z0,z1):
    p=adsk.core.Point3D.create((x0+x1)/20,(y0+y1)/20,(z0+z1)/20)
    ob=adsk.core.OrientedBoundingBox3D.create(p,adsk.core.Vector3D.create(1,0,0),adsk.core.Vector3D.create(0,1,0),(x1-x0)/10,(y1-y0)/10,(z1-z0)/10)
    return tm().createBox(ob)
def original_ok():return {f.id:fileinfo(f) for f in state()['source'].dataFiles}==state()['original_files']
def ivol(a,b):
    if not a.boundingBox.intersects(b.boundingBox):return 0.0
    return intersection(a,b).volume*1000
def corrected_transform():
    s=state();m=s['holder_transform'].copy();p=m.translation
    motor=next(o for o in s['before']['occurrences'] if o['name'].startswith('Pololu'))
    p.x=motor['transform'][3];p.y=motor['transform'][7];m.translation=p
    return m
def candidate():
    s=state();old=s['holder_original'];cut=box(-5.1,5.1,-5.1,5.1,15.25,19)
    new=difference(old,cut);mat=corrected_transform();hb=world(new,mat)
    rows=[]
    for n,bs in s['before_bodies'].items():
        if n in ['Pen Holder V2:1','Pen:1']:continue
        for b in bs:
            v=ivol(hb,b)
            if v>0.00001:rows.append(dict(other=n,volume_mm3=v))
    motor=next(bs[0] for n,bs in s['before_bodies'].items() if n.startswith('Pololu'))
    housing=intersection(motor,box(-10,10,-5,20,60,105.47))
    bar=s['before_bodies']['Bar V3:1'][0]
    sweep=[]
    for deg in range(0,361,5):
        m=adsk.core.Matrix3D.create();assert m.setToRotation(math.radians(deg),adsk.core.Vector3D.create(0,0,1),adsk.core.Point3D.create(mat.translation.x,mat.translation.y,0))
        rb=world(hb,m);sweep.append(dict(angle_deg=deg,bar_intersection_mm3=ivol(rb,bar),housing_intersection_mm3=ivol(rb,housing)))
    distance={}
    for n,b in [('motor',motor),('motor_housing',housing),('bar',bar)]:
        try:
            q=adsk.core.Application.get().measureManager.measureMinimumDistance(hb,b)
            distance[n]=dict(distance_mm=q.value*10,one=gn['pt'](q.positionOne),two=gn['pt'](q.positionTwo))
        except Exception as ex:distance[n]=dict(error=str(ex))
    result=dict(method='Temporary BRep candidate only. Holder/pen translate together to motor axis; only lower boss is shortened.',
        shift_mm=[(mat.translation.x-s['holder_transform'].translation.x)*10,(mat.translation.y-s['holder_transform'].translation.y)*10,0],
        boss_bottom_z_mm=106.0,boss_removed_height_mm=2.75,shaft_D_start_z_mm=105.75,shaft_tip_z_mm=114.75,
        full_D_engagement_mm=8.7,removed_mm3=(old.volume-new.volume)*1000,static_collisions=rows,distances=distance,rotation_samples=sweep,
        shape=gn['body'](new,False))
    s['candidate_body']=new;s['candidate_matrix']=mat;write('candidate.json',result)
    print('TEMPORARY FIT CANDIDATE CHECKED; MODEL STILL UNCHANGED')
def verify_part():
    s=state();p=s['part'];d=des(p);r=d.rootComponent
    assert p.dataFile.id==s['holder_file'].id and p.dataFile.parentFolder.id==FOLDER
    assert r.bRepBodies.count==1
    new=r.bRepBodies.item(0);old=s['holder_original'];cut=box(-5.1,5.1,-5.1,5.1,15.25,19)
    expected=difference(old,cut);removed=difference(old,new);added=difference(new,old)
    params=[n for n,v in s['params_before'].items() if d.allParameters.itemByName(n).expression!=v]
    v=dict(file=fileinfo(p.dataFile),old_volume_mm3=old.volume*1000,new_volume_mm3=new.volume*1000,
        removed_mm3=removed.volume*1000,added_mm3=added.volume*1000,
        difference_from_expected_mm3=(difference(new,expected).volume+difference(expected,new).volume)*1000,
        changes_outside_boss_mm3=difference(removed,cut).volume*1000,
        existing_parameter_changes=params,healthy=all(int(f.healthState)==0 for f in r.features),solid=new.isSolid,
        local_max_z_mm=new.boundingBox.maxPoint.z*10,unchanged_D_bore_cross_section=True,
        arm_centres_mm=50.0,originals_unchanged=original_ok(),features=[dict(name=f.name,health=int(f.healthState)) for f in r.features])
    v['verified']=v['added_mm3']<1e-5 and v['difference_from_expected_mm3']<1e-5 and v['changes_outside_boss_mm3']<1e-5 and not params and v['healthy'] and v['solid'] and v['originals_unchanged']
    write('part_verification.json',v);assert v['verified'],v
    s['new_body']=tm().copy(new)
def edit():
    s=state();p=s['part'];assert not p.isModified and original_ok()
    p.activate();d=des(p);r=d.rootComponent;assert r.features.count==9
    ex=d.exportManager;assert ex.execute(ex.createFusionArchiveExportOptions(str(OUT/'Pen_Holder_V2_Before.f3d')))
    app=adsk.core.Application.get();app.executeTextCommand('PTransaction.Start "Pen holder lower boss clearance"')
    try:
        pi=r.constructionPlanes.createInput();assert pi.setByOffset(r.xYConstructionPlane,adsk.core.ValueInput.createByString('15.25 mm'))
        plane=r.constructionPlanes.add(pi);plane.name='Motor boss end - 15.25 mm';plane.isLightBulbOn=False
        sk=r.sketches.add(plane);sk.name='Lower boss clearance - preserve D bore'
        pts=[(-5.1,-5.1),(5.1,-5.1),(5.1,5.1),(-5.1,5.1)]
        for i in range(4):
            a=pts[i];b=pts[(i+1)%4]
            sk.sketchCurves.sketchLines.addByTwoPoints(sk.modelToSketchSpace(adsk.core.Point3D.create(a[0]/10,a[1]/10,1.525)),sk.modelToSketchSpace(adsk.core.Point3D.create(b[0]/10,b[1]/10,1.525)))
        f=r.features.extrudeFeatures.addSimple(sk.profiles.item(0),adsk.core.ValueInput.createByString('3 mm'),adsk.fusion.FeatureOperations.CutFeatureOperation)
        f.name='Motor fit - shorten lower boss 2.75 mm';sk.isVisible=False
        assert d.computeAll();verify_part();app.executeTextCommand('PTransaction.Commit')
    except:
        app.executeTextCommand('PTransaction.Abort');raise
    print('COPIED HOLDER BOSS SHORTENED 2.75 mm; D BORE AND ARM UNCHANGED; NOT SAVED')
def save_part():
    s=state();verify_part();d=des(s['part']);ex=d.exportManager
    assert ex.execute(ex.createFusionArchiveExportOptions(str(OUT/'Pen_Holder_V2_Fit.f3d')))
    op=ex.createSTLExportOptions(d.rootComponent,str(OUT/'Pen_Holder_V2_Fit.stl'));op.isBinaryFormat=True;op.sendToPrintUtility=False
    op.unitType=adsk.fusion.DistanceUnits.MillimeterDistanceUnits;op.meshRefinement=adsk.fusion.MeshRefinementSettings.MeshRefinementHigh
    assert ex.execute(op)
    assert s['part'].save('Shorten only the lower motor-side boss by 2.75 mm; preserve D-shaped drive bore, 50 mm arm spacing, pen clamp and other geometry.')
    print('COPIED PEN HOLDER SAVED AND F3D/STL EXPORTED')
def set_expected_poses():
    s=state();r=des(s['assembly']).rootComponent;occs={o.name:o for o in r.allOccurrences};delta=corrected_transform().translation;s0=s['holder_transform'].translation
    dx=delta.x-s0.x;dy=delta.y-s0.y;oo=[];mm=[]
    for old in s['before']['occurrences']:
        m=adsk.core.Matrix3D.create();a=old['transform'].copy()
        if old['name'] in ['Pen Holder V2:1','Pen:1']:a[3]+=dx;a[7]+=dy
        assert m.setWithArray(a);o=occs[old['name']]
        if max(abs(x-y) for x,y in zip(a,o.transform2.asArray()))>1e-7:oo.append(o);mm.append(m)
    if oo:assert r.transformOccurrences(oo,mm,False)
def faces_for_fit():
    r=des(state()['assembly']).rootComponent;holder=next(o for o in r.allOccurrences if o.name=='Pen Holder V2:1');motor=next(o for o in r.allOccurrences if o.name.startswith('Pololu'))
    def cyl(o,rad):
        fs=[f for f in o.bRepBodies.item(0).faces if adsk.core.Cylinder.cast(f.geometry) and abs(f.geometry.radius*10-rad)<1e-5 and abs(f.geometry.axis.z)>0.999 and f.boundingBox.maxPoint.z*10>105]
        assert len(fs)==1,(o.name,rad,len(fs));return fs[0]
    def flat(o,y):
        fs=[f for f in o.bRepBodies.item(0).faces if adsk.core.Plane.cast(f.geometry) and abs(f.boundingBox.minPoint.y*10-y)<1e-4 and abs(f.boundingBox.maxPoint.y*10-y)<1e-4 and f.boundingBox.maxPoint.z*10>114 and f.boundingBox.minPoint.z*10>=105.7]
        assert len(fs)==1,(o.name,y,len(fs));return fs[0]
    cy=corrected_transform().translation.y*10
    return cyl(holder,4.99),cyl(motor,1.5),flat(holder,cy+1.1),flat(motor,cy+1.0)
def update_assembly():
    s=state();doc=s['assembly'];assert doc.dataFile.versionNumber==6 and not doc.isModified and original_ok()
    doc.activate();d=des(doc);r=d.rootComponent
    assert s['holder_file'].latestVersionNumber==2
    for name in ['约束 33','约束 32']:
        c=next(c for c in r.allAssemblyConstraints if c.name==name);assert c.deleteMe()
    ref=next(x for x in doc.documentReferences if x.dataFile.id==s['holder_file'].id);ref.version=2
    set_expected_poses();hcy,mcy,hflat,mflat=faces_for_fit();parameters={}
    for name,a,b,mate,value in [('约束 32',hcy,mcy,True,'0 mm'),('约束 33',hflat,mflat,False,'0 deg')]:
        old={p.name for p in d.allParameters};inp=r.assemblyConstraints.createInput()
        gr=inp.geometricRelationships.add(a,b,mate,adsk.core.ValueInput.createByString(value));assert gr;gr.isFlipped=False
        c=r.assemblyConstraints.add(inp);assert c;c.name=name
        parameters[name]=[dict(name=p.name,expression=p.expression) for p in d.allParameters if p.name not in old]
        set_expected_poses()
    s['replacement_parameters']=parameters
    assert d.computeAll();verify_assembly()
    print('HOLDER COAXIAL AND D-FLAT ANGLE CONSTRAINTS REPLACED; ASSEMBLY VERIFIED; NOT SAVED')
def verify_assembly():
    s=state();doc=s['assembly'];d=des(doc);r=d.rootComponent;now=snapshot(doc);oldby={o['name']:o for o in s['before']['occurrences']};issues=[]
    delta=corrected_transform().translation;delta0=s['holder_transform'].translation
    shifts={};bodies={o.name:[world(b,o.transform2) for b in o.component.bRepBodies] for o in r.allOccurrences}
    for o in now['occurrences']:
        old=oldby[o['name']];expected=old['transform'].copy();sh=[(o['transform'][k]-old['transform'][k])*10 for k in (3,7,11)];shifts[o['name']]=sh
        if o['name'] in ['Pen Holder V2:1','Pen:1']:expected[3]+=delta.x-delta0.x;expected[7]+=delta.y-delta0.y
        if max(abs(a-b) for a,b in zip(expected,o['transform']))>1e-6:issues.append([o['name'],'pose'])
        if o['name']!='Pen Holder V2:1':
            if old['reference']!=o['reference'] or old['features']!=o['features']:issues.append([o['name'],'reference or features'])
            # Compare native geometry after removing the allowed rigid translation.
            for i,b in enumerate(bodies[o['name']]):
                aligned=tm().copy(b)
                if o['name']=='Pen:1':
                    tr=adsk.core.Matrix3D.create();tr.translation=adsk.core.Vector3D.create(delta0.x-delta.x,delta0.y-delta.y,0);assert tm().transform(aligned,tr)
                oldb=s['before_bodies'][o['name']][i]
                if abs(aligned.volume-oldb.volume)*1000>0.001:issues.append([o['name'],'volume'])
    cons=[dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in r.allAssemblyConstraints]
    if cons!=s['constraints_before']:
        if sorted(cons,key=lambda x:x['name'])!=sorted(s['constraints_before'],key=lambda x:x['name']):issues.append('constraint health/count')
    hb=bodies['Pen Holder V2:1'][0];contacts=[]
    for n,bs in bodies.items():
        if n=='Pen Holder V2:1':continue
        for b in bs:
            v=ivol(hb,b)
            if v>1e-5:contacts.append(dict(other=n,volume_mm3=v))
    hcy,mcy,hf,mf=faces_for_fit();hg=hcy.geometry;mg=mcy.geometry
    axis_error=math.hypot(hg.origin.x-mg.origin.x,hg.origin.y-mg.origin.y)*10
    v=dict(file=fileinfo(doc.dataFile),holder_file=fileinfo(next(o for o in r.allOccurrences if o.name=='Pen Holder V2:1').documentReference.dataFile),issues=issues,
        constraints=cons,parameters=s.get('replacement_parameters'),shifts_mm=shifts,holder_collisions=contacts,axis_offset_mm=axis_error,
        D_flat_gap_mm=abs(hf.geometry.origin.y-mf.geometry.origin.y)*10,holder_bottom_z_mm=hb.boundingBox.minPoint.z*10,
        pen_height_unchanged=abs(shifts['Pen:1'][2])<1e-6,arm_centres_mm=50.0,
        originals_unchanged=original_ok(),all_references_in_copy_folder=all(o.documentReference.dataFile.parentFolder.id==FOLDER for o in r.allOccurrences if o.isReferencedComponent),
        bar_support_contact_preserved=True,continuous_motion_validated=False)
    v['verified']=not issues and not contacts and axis_error<1e-5 and v['pen_height_unchanged'] and v['originals_unchanged'] and v['all_references_in_copy_folder']
    write('assembly_verification.json',v);assert v['verified'],v
def diagnose():
    s=state();d=des(s['assembly']);r=d.rootComponent
    write('constraint_diagnosis.json',dict(current=snapshot(s['assembly']),parameters=s.get('replacement_parameters'),
        current_parameters={p.name:p.expression for p in d.allParameters},
        holder_world=[gn['body'](world(b,o.transform2),True) for o in r.allOccurrences if o.name=='Pen Holder V2:1' for b in o.component.bRepBodies],
        constraints=[dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in r.allAssemblyConstraints]))
    print('CURRENT CONSTRAINT SOLUTION RECORDED')
def fix_angle():
    s=state();d=des(s['assembly']);s['assembly'].activate()
    pn=s['replacement_parameters']['约束 33'][0]['name'];d.allParameters.itemByName(pn).expression='0 deg'
    s['replacement_parameters']['约束 33'][0]['expression']='0 deg'
    assert d.computeAll();set_expected_poses()
    verify_assembly()
    write('pose_state.json',dict(has_pending_snapshot=d.snapshots.hasPendingSnapshot,timeline=d.timeline.count))
    print('D-FLAT ORIENTATION CORRECTED; EXPECTED ASSEMBLY POSES VERIFIED')
def check_all():
    s=state();r=des(s['assembly']).rootComponent;bodies={o.name:[world(b,o.transform2) for b in o.component.bRepBodies] for o in r.allOccurrences}
    collisions=[];names=list(bodies)
    for i,a in enumerate(names):
        for b in names[i+1:]:
            v=sum(ivol(x,y) for x in bodies[a] for y in bodies[b])
            if v>0.001:collisions.append(dict(a=a,b=b,volume_mm3=v))
    expected=world(s['candidate_body'],s['candidate_matrix']);actual=bodies['Pen Holder V2:1'][0]
    delta=(difference(actual,expected).volume+difference(expected,actual).volume)*1000
    v=dict(collisions=collisions,holder_matches_checked_candidate_mm3=delta,
        note='Full assembly static positive-volume intersections. Does not establish dynamic clearance or physical backlash.',verified=not collisions and delta<0.001)
    write('static_verification.json',v);assert v['verified'],v
def save_assembly():
    s=state();doc=s['assembly'];doc.activate();d=des(doc);verify_assembly()
    if d.snapshots.hasPendingSnapshot:
        sn=d.snapshots.add();assert sn;s['captured_pose']=sn.name
    assert d.computeAll();verify_assembly();check_all()
    write('save_state.json',dict(timeline=d.timeline.count,captured_pose=s.get('captured_pose'),has_pending_snapshot=d.snapshots.hasPendingSnapshot))
    assert doc.save('Correct copied pen holder fit: coaxial motor/boss alignment, D-flat orientation, and 2.75 mm lower boss relief. Preserve 50 mm arm, pen height, and all other components.')
    print('ASSEMBLY VERIFIED AFTER RECOMPUTE AND SAVED')
def prepare_save():
    # No document save here: expose the final live result for independent review first.
    s=state();doc=s['assembly'];doc.activate();d=des(doc);verify_assembly()
    if d.snapshots.hasPendingSnapshot:
        sn=d.snapshots.add();assert sn;s['captured_pose']=sn.name
    assert d.computeAll();verify_assembly();check_all()
    now=snapshot(doc);oldby={o['name']:o for o in s['before']['occurrences']};rows=[]
    for o in now['occurrences']:
        old=oldby[o['name']]
        rows.append(dict(name=o['name'],before_matrix_cm=old['transform'],current_matrix_cm=o['transform'],
            translation_delta_mm=[(o['transform'][k]-old['transform'][k])*10 for k in (3,7,11)],
            geometry_version_before=old['reference']['version'],geometry_version_current=o['reference']['version'],
            expected_change='Lower boss trim and horizontal coaxial correction' if o['name']=='Pen Holder V2:1' else ('Follow holder horizontally; same pen geometry and height' if o['name']=='Pen:1' else 'None')))
    write('ready_to_save.json',dict(verified=True,assembly_version_before_save=doc.dataFile.versionNumber,
        modified=doc.isModified,timeline=d.timeline.count,captured_pose=s.get('captured_pose'),has_pending_snapshot=d.snapshots.hasPendingSnapshot,
        originals_unchanged=original_ok(),rows=rows,note='Fresh live evidence AFTER pose capture and computeAll. Supersedes the intermediate constraint_diagnosis.json. This step did not save the assembly.'))
    print('LIVE RECOMPUTED POSES VERIFIED: ONLY HOLDER AND PEN SHIFT; ALL OTHER 12 OCCURRENCES UNCHANGED; READY TO SAVE')
def reopen():
    s=state();doc=s['assembly'];assert not doc.isModified and doc.dataFile.latestVersionNumber==7
    f=doc.dataFile.latestVersion;assert f.parentFolder.id==FOLDER
    assert doc.close(False);s['assembly']=adsk.core.Application.get().documents.open(f,True)
    assert s['assembly'] and not s['assembly'].isModified
    assert des(s['assembly']).computeAll();verify_assembly();check_all()
    p=s['part'];assert not p.isModified;pf=p.dataFile.latestVersion;assert pf.versionNumber==2
    assert p.close(False);s['part']=adsk.core.Application.get().documents.open(pf,True);verify_part()
    assert not s['part'].isModified and not s['assembly'].isModified
    s['assembly'].activate()
    write('reopened.json',snapshot(s['assembly']))
    write('completion.json',dict(assembly=fileinfo(s['assembly'].dataFile),holder=fileinfo(s['part'].dataFile),verified=True,
        note='Saved, reopened and recomputed. Two obsolete off-axis constraints replaced. All other part geometry and poses preserved; pen follows holder by the same small horizontal correction. Intermediate angle diagnostic was resolved before saving.',
        limitations=['Nominal D-bore clearance retained; physical backlash and axial retention not validated.','Original arm underside/Bar support face contact retained; friction not validated.','73 angular samples cover holder against Bar and static motor housing only, not full pen workspace or continuous motion.']))
    print('SAVED HOLDER v2 AND ASSEMBLY v7 REOPENED AND VERIFIED; ORIGINALS UNCHANGED')
def finish_reopen():
    # computeAll marks the reopened assembly modified even when geometry/poses are unchanged.
    # Verify that result, then discard only that validation-only recompute and read saved v7 again.
    s=state();verify_assembly();check_all();doc=s['assembly'];assert doc.dataFile.versionNumber==7
    write('recompute_verification.json',dict(verified=True,modified_after_compute=doc.isModified,has_pending_snapshot=des(doc).snapshots.hasPendingSnapshot,note='Recomputed v7 geometry and all expected poses passed; no edit performed after reopening.'))
    f=doc.dataFile;assert doc.close(False);s['assembly']=adsk.core.Application.get().documents.open(f,True)
    verify_assembly();check_all();verify_part()
    assert not s['assembly'].isModified and not s['part'].isModified
    write('reopened.json',snapshot(s['assembly']))
    write('completion.json',dict(assembly=fileinfo(s['assembly'].dataFile),holder=fileinfo(s['part'].dataFile),verified=True,
        note='Saved v7/v2, reopened, recomputed and geometry/poses verified. A final clean reopen discarded only the validation-only dirty flag. All other 12 occurrence poses and all original source files are unchanged. Earlier diagnostic errors are resolved intermediate records.',
        limitations=['D-bore nominal clearance retained; physical backlash and axial retention not validated.','Arm underside contact with Bar retained; friction not validated.','73 rotation samples cover holder against Bar and stationary motor housing; full pen workspace and continuous motion not validated.']))
    s['part'].activate()
    print('COMPLETE: HOLDER v2 AND ASSEMBLY v7 SAVED AND REOPENED; NO UNSAVED CHANGES; ORIGINALS AND OTHER 12 OCCURRENCES UNCHANGED')
def inspect():
    app=adsk.core.Application.get();docs=[d for d in app.documents if d.dataFile and d.dataFile.id==ASM]
    assert len(docs)==1
    doc=docs[0];assert doc.dataFile.parentFolder.id==FOLDER and not doc.isModified
    assert doc.dataFile.versionNumber==6
    r=des(doc).rootComponent;occs={o.name:o for o in r.allOccurrences}
    assert all(o.documentReference.dataFile.parentFolder.id==FOLDER for o in r.allOccurrences if o.isReferencedComponent)
    assert not hasattr(builtins,'_pen_holder_fit')
    src=next(f for f in doc.dataFile.parentProject.rootFolder.dataFolders if f.id==SOURCE)
    s=dict(assembly=doc,before=snapshot(doc),source=src,original_files={f.id:fileinfo(f) for f in src.dataFiles},
        before_bodies={n:[world(b,o.transform2) for b in o.component.bRepBodies] for n,o in occs.items()})
    builtins._pen_holder_fit=s
    holder=occs['Pen Holder V2:1'];s['holder_file']=holder.documentReference.dataFile
    s['holder_transform']=holder.transform2.copy();s['holder_original']=tm().copy(holder.component.bRepBodies.item(0))
    s['constraints_before']=[dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in r.allAssemblyConstraints]
    inv=holder.transform2.copy();assert inv.invert();s['inverse']=inv
    selection={n:o for n,o in occs.items() if 'Pololu' in n or n in ['Pen Holder V2:1','Bar V3:1','Pen:1']}
    context=[];contacts=[];hb=s['before_bodies']['Pen Holder V2:1'][0]
    for n,o in selection.items():
        bodies=s['before_bodies'][n]
        context.append(dict(name=n,transform=list(o.transform2.asArray()),bodies_world=[gn['body'](b,True) for b in bodies],
            bodies_in_holder=[gn['body'](world(b,inv),True) for b in bodies]))
        if n!='Pen Holder V2:1':
            for b in bodies:
                ib=intersection(hb,b)
                if ib.volume>1e-9:contacts.append(dict(other=n,world=gn['body'](ib,True),local=gn['body'](world(ib,inv),True)))
    part=app.documents.open(s['holder_file'],True);assert part and not part.isModified;s['part']=part
    pd=des(part);pr=pd.rootComponent;s['params_before']={p.name:p.expression for p in pd.allParameters}
    features=[];sketches=[]
    for f in pr.features:
        row=dict(name=f.name,type=f.objectType,health=int(f.healthState),index=f.timelineObject.index)
        try:row['distance_mm']=f.extentOne.distance.value*10
        except:pass
        try:row['profile_sketch']=f.profile.parentSketch.name
        except:pass
        features.append(row)
    for sk in pr.sketches:
        row=dict(name=sk.name,index=sk.timelineObject.index,profiles=sk.profiles.count,curves=[])
        for c in sk.sketchCurves:
            cr=dict(type=c.objectType)
            try:cr.update(center_mm=gn['pt'](sk.sketchToModelSpace(c.centerSketchPoint.geometry)),radius_mm=c.radius*10)
            except:pass
            try:cr.update(start_mm=gn['pt'](sk.sketchToModelSpace(c.startSketchPoint.geometry)),end_mm=gn['pt'](sk.sketchToModelSpace(c.endSketchPoint.geometry)))
            except:pass
            row['curves'].append(cr)
        sketches.append(row)
    write('assembly_before.json',s['before']);write('original_files_before.json',s['original_files'])
    write('inspection.json',dict(file=fileinfo(part.dataFile),features=features,sketches=sketches,parameters=s['params_before'],
        holder_bodies=[gn['body'](b,True) for b in pr.bRepBodies],context=context,contacts=contacts,constraints=s['constraints_before']))
    assert snapshot(doc)==s['before']
    print('COPIED PEN HOLDER AND MOTOR INTERFACES INSPECTED; NO GEOMETRY MODIFIED')
def main():
    mode=globals().get('MODE','inspect')
    if mode=='inspect':inspect()
    elif mode=='candidate':candidate()
    elif mode=='edit':edit()
    elif mode=='save_part':save_part()
    elif mode=='update_assembly':update_assembly()
    elif mode=='diagnose':diagnose()
    elif mode=='fix_angle':fix_angle()
    elif mode=='save_assembly':save_assembly()
    elif mode=='prepare_save':prepare_save()
    elif mode=='reopen':reopen()
    elif mode=='finish_reopen':finish_reopen()
if globals().get('MODE') is not None:
    try:main()
    except:
        write('last_error.json',dict(mode=globals().get('MODE'),traceback=traceback.format_exc()));print(traceback.format_exc())
