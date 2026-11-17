"""Authorized pinion phase and rack spacer changes, guarded to independent copies."""
import adsk.core,adsk.fusion,builtins,json,math,traceback
from pathlib import Path
OUT=Path(__file__).resolve().parent
setup=OUT/'inspect_setup.py'
h={'__file__':str(setup)}
exec(compile(setup.read_text(encoding='utf-8').split('try:main()')[0],str(setup),'exec'),h)
snapshot=h['snapshot'];fileinfo=h['fileinfo'];design=h['design'];bbox=h['bbox'];ASM=h['ASM'];FOLDER=h['FOLDER']
PHASE=-2.5688983203061424
SPACER='Rack Bar Spacer 4mm'
def write(n,v):(OUT/n).write_text(json.dumps(v,indent=2),encoding='utf-8')
def state():return builtins._rack_spacer_change
def originals_ok(s):return {f.id:fileinfo(f) for f in s['sourcefolder'].dataFiles}==s['original_files']
def boolean(a,b,op):
    tm=adsk.fusion.TemporaryBRepManager.get();cp=tm.copy(a)
    assert tm.booleanOperation(cp,tm.copy(b),op)
    return cp
def volume_difference(a,b):return boolean(a,b,adsk.fusion.BooleanTypes.DifferenceBooleanType).volume*1000
def world(body,matrix):
    tm=adsk.fusion.TemporaryBRepManager.get();b=tm.copy(body);assert tm.transform(b,matrix);return b
def restore_poses(lowered=False):
    s=state();d=design(s['assembly']);occs={o.name:o for o in d.rootComponent.allOccurrences};moving=[];matrices=[]
    for before in s['before']['occurrences']:
        o=occs[before['name']];expected=list(before['transform'])
        if lowered and before['name']=='Rack:1':expected[11]-=0.4
        if max(abs(x-y) for x,y in zip(o.transform2.asArray(),expected))<1e-6:continue
        m=adsk.core.Matrix3D.create();assert m.setWithArray(expected);moving.append(o);matrices.append(m)
    if moving:assert d.rootComponent.transformOccurrences(moving,matrices,False)
    result=[]
    for before in s['before']['occurrences']:
        expected=list(before['transform'])
        if lowered and before['name']=='Rack:1':expected[11]-=0.4
        error=max(abs(x-y) for x,y in zip(occs[before['name']].transform2.asArray(),expected))
        result.append(dict(name=before['name'],max_matrix_error=error))
    write('pose_check.json',dict(lowered=lowered,restored=[o.name for o in moving],checks=result))
    assert all(x['max_matrix_error']<1e-6 for x in result),result
def phase():
    s=state();doc=s['pinion_doc'];d=design(doc);r=d.rootComponent
    assert doc.dataFile.id==s['pinion_file'].id and doc.dataFile.parentFolder.id==FOLDER
    assert not doc.isModified and r.features.count==4
    assert originals_ok(s)
    doc.activate()
    cut=r.features.extrudeFeatures.itemByName('Extrude3');assert cut and int(cut.operation)==1
    assert cut.timelineObject.rollTo(True)
    try:
        assert r.bRepBodies.count==1
        coll=adsk.core.ObjectCollection.create();coll.add(r.bRepBodies.item(0))
        param=d.userParameters.add('RackMeshPhase',adsk.core.ValueInput.createByString(f'{PHASE:.12f} deg'),'deg','Outer teeth phase relative to the unchanged D-shaft bore.')
        assert param
        inp=r.features.moveFeatures.createInput2(coll)
        assert inp.defineAsRotate(r.zConstructionAxis,adsk.core.ValueInput.createByString('RackMeshPhase'))
        move=r.features.moveFeatures.add(inp);assert move
        move.name='Align teeth phase - preserve D bore'
        s['phase_feature']=move
    finally:d.timeline.moveToEnd()
    verify_pinion()
    print('PINION OUTER TEETH REPHASED; ORIGINAL D BORE PRESERVED; NOT SAVED YET')
def verify_pinion():
    s=state();doc=s['pinion_doc'];d=design(doc);r=d.rootComponent
    assert doc.dataFile.id==s['pinion_file'].id and doc.dataFile.parentFolder.id==FOLDER
    assert r.bRepBodies.count==1
    b=r.bRepBodies.item(0);old=s['pinion_original_body'];tm=adsk.fusion.TemporaryBRepManager.get()
    core=tm.createCylinderOrCone(adsk.core.Point3D.create(0,0,-0.1),0.3,adsk.core.Point3D.create(0,0,0.7),0.3)
    oldcore=boolean(old,core,adsk.fusion.BooleanTypes.IntersectionBooleanType)
    newcore=boolean(b,core,adsk.fusion.BooleanTypes.IntersectionBooleanType)
    rot=adsk.core.Matrix3D.create();assert rot.setToRotation(math.radians(PHASE),adsk.core.Vector3D.create(0,0,1),adsk.core.Point3D.create(0,0,0))
    rotated=world(old,rot)
    oldouter=boolean(rotated,core,adsk.fusion.BooleanTypes.DifferenceBooleanType)
    newouter=boolean(b,core,adsk.fusion.BooleanTypes.DifferenceBooleanType)
    v=dict(file=fileinfo(doc.dataFile),phase_deg=d.userParameters.itemByName('RackMeshPhase').value*180/math.pi,
      old_volume_mm3=old.volume*1000,new_volume_mm3=b.volume*1000,
      bore_region_difference_mm3=volume_difference(oldcore,newcore)+volume_difference(newcore,oldcore),
      outer_teeth_vs_rotated_original_difference_mm3=volume_difference(oldouter,newouter)+volume_difference(newouter,oldouter),
      healthy=all(int(f.healthState)==0 for f in r.features),solid=b.isSolid,originals_unchanged=originals_ok(s))
    v['verified']=abs(v['new_volume_mm3']-v['old_volume_mm3'])<0.01 and v['bore_region_difference_mm3']<0.001 and v['outer_teeth_vs_rotated_original_difference_mm3']<0.001 and v['healthy'] and v['solid'] and v['originals_unchanged']
    write('pinion_verification.json',v);assert v['verified'],v
def save_pinion():
    verify_pinion();assert state()['pinion_doc'].save('Align outer teeth phase to rack while preserving original D bore, shaft engagement and gear dimensions.')
    print('COPIED PINION SAVED')
def update_and_lower():
    s=state();asm=s['assembly'];assert asm.dataFile.id==ASM and asm.dataFile.parentFolder.id==FOLDER
    d=design(asm);asm.activate()
    files=list(s['target'].dataFiles);pf=[f for f in files if f.id==s['pinion_file'].id][0].latestVersion
    assert pf.versionNumber==2 and pf.isComplete,'Wait for pinion save processing.'
    ref=[x for x in asm.documentReferences if x.dataFile.id==pf.id][0]
    if ref.version!=2:ref.version=2
    param=d.allParameters.itemByName('d29');assert param and abs(param.value)<1e-9
    param.expression='4 mm'
    after=snapshot(asm)
    oldrack=[o for o in s['before']['occurrences'] if o['name']=='Rack:1'][0]
    newrack=[o for o in after['occurrences'] if o['name']=='Rack:1'][0]
    delta=(newrack['transform'][11]-oldrack['transform'][11])*10
    if abs(delta-4)<1e-5:
        param.expression='-4 mm';after=snapshot(asm)
        newrack=[o for o in after['occurrences'] if o['name']=='Rack:1'][0]
        delta=(newrack['transform'][11]-oldrack['transform'][11])*10
    write('rack_offset.json',dict(parameter=param.name,expression=param.expression,delta_z_mm=delta))
    assert abs(delta+4)<1e-5,delta
    s['offset_expression']=param.expression
    restore_poses(True)
    verify_existing()
    print('RACK LOWERED EXACTLY 4 mm; OTHER ORIGINAL ASSEMBLY POSES PRESERVED')
def verify_existing():
    s=state();asm=s['assembly'];after=snapshot(asm);byname={o['name']:o for o in after['occurrences']};issues=[]
    expected_names={o['name'] for o in s['before']['occurrences']}
    if s.get('spacer_occ'):expected_names.add(s['spacer_occ'].name)
    if set(byname)!=expected_names:issues.append(['assembly','occurrence set changed'])
    for old in s['before']['occurrences']:
        new=byname[old['name']]
        if len(old['bodies'])!=len(new['bodies']):issues.append([old['name'],'body count'])
        expected=list(old['transform'])
        if old['name']=='Rack:1':expected[11]-=0.4
        if max(abs(x-y) for x,y in zip(expected,new['transform']))>1e-6:issues.append([old['name'],'pose'])
        if old['name']=='Pinion:1':
            if new['reference']['version']!=2:issues.append([old['name'],'version'])
            if abs(old['bodies'][0]['volume_mm3']-new['bodies'][0]['volume_mm3'])>0.01:issues.append([old['name'],'volume'])
            continue
        if old['reference']!=new['reference'] or old['features']!=new['features'] or old['sketches']!=new['sketches']:issues.append([old['name'],'part changed'])
        for a,b in zip(old['bodies'],new['bodies']):
            if abs(a['volume_mm3']-b['volume_mm3'])>0.01:issues.append([old['name'],'volume'])
            for key in ['min_mm','max_mm']:
                e=list(a[key]);e[2]-=4 if old['name']=='Rack:1' else 0
                if max(abs(x-y) for x,y in zip(e,b[key]))>0.001:issues.append([old['name'],'bbox'])
    cs=[dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed) for c in design(asm).rootComponent.allAssemblyConstraints]
    v=dict(issues=issues,constraints=cs,originals_unchanged=originals_ok(s),existing_occurrences_preserved_except_authorized_changes=not issues)
    v['verified']=not issues and all(c['health']==0 and not c['suppressed'] for c in cs) and v['originals_unchanged']
    write('existing_components_verification.json',v);assert v['verified'],v
def spacer():
    s=state();asm=s['assembly'];assert asm.dataFile.id==ASM and asm.dataFile.parentFolder.id==FOLDER
    assert not s.get('spacer_occ')
    assert all(f.name!=SPACER for f in s['target'].dataFiles)
    verify_existing();asm.activate();d=design(asm);root=d.rootComponent
    rack=[o for o in root.allOccurrences if o.name=='Rack:1'][0];y=rack.transform2.translation.y
    pos=adsk.core.Matrix3D.create();pos.translation=adsk.core.Vector3D.create(-6,y,9.05)
    occ=root.occurrences.addNewExternalComponent(SPACER,s['target'],pos);assert occ
    s['spacer_occ']=occ;c=occ.component
    sk=c.sketches.add(c.xYConstructionPlane);sk.name='Spacer footprint and two clearance holes'
    sk.sketchCurves.sketchLines.addTwoPointRectangle(adsk.core.Point3D.create(-0.7625,-1,0),adsk.core.Point3D.create(0.7,1,0))
    for yy in [-0.6,0.6]:sk.sketchCurves.sketchCircles.addByCenterRadius(adsk.core.Point3D.create(0,yy,0),0.17)
    profiles=list(sk.profiles);profile=max(profiles,key=lambda p:p.areaProperties().area)
    assert profile.profileLoops.count==3
    inp=c.features.extrudeFeatures.createInput(profile,adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    extent=adsk.fusion.DistanceExtentDefinition.create(adsk.core.ValueInput.createByString('4 mm'))
    assert inp.setOneSideExtent(extent,adsk.fusion.ExtentDirections.PositiveExtentDirection)
    feat=c.features.extrudeFeatures.add(inp);feat.name='4 mm spacer thickness'
    body=c.bRepBodies.item(0);body.name='Rack Bar Spacer 4mm'
    assert abs(body.volume*1000-(14.625*20*4-2*math.pi*1.7**2*4))<0.001
    sk.isVisible=False
    ji=root.asBuiltJoints.createInput(occ,rack,None);assert ji.setAsRigidJointMotion()
    joint=root.asBuiltJoints.add(ji);assert joint;joint.name='Spacer rigid to Rack'
    s['spacer_joint']=joint
    write('spacer_created.json',dict(name=occ.name,dimensions_mm=[14.625,20,4],hole_diameter_mm=3.4,hole_spacing_mm=12,volume_mm3=body.volume*1000,world_bbox=bbox(occ.bRepBodies.item(0)),joint=joint.name))
    print('4 mm RIGID SPACER CREATED WITH TWO ALIGNED CLEARANCE HOLES')
try:
    if MODE=='restore_before':restore_poses(False)
    elif MODE=='phase':phase()
    elif MODE=='verify_pinion':verify_pinion()
    elif MODE=='save_pinion':save_pinion()
    elif MODE=='update_and_lower':update_and_lower()
    elif MODE=='verify_existing':verify_existing()
    elif MODE=='spacer':spacer()
except Exception:
    write('last_error.json',dict(mode=MODE,error=traceback.format_exc()));print(traceback.format_exc())
