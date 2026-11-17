"""Validate the authorized copied assembly. Collision sweeps use temporary bodies only."""
import adsk.core,adsk.fusion,builtins,json,math,traceback
from pathlib import Path
OUT=Path(__file__).resolve().parent
helper=OUT/'apply_change.py';h={'__file__':str(helper),'MODE':None}
exec(compile(helper.read_text(encoding='utf-8'),str(helper),'exec'),h)
state=h['state'];design=h['design'];snapshot=h['snapshot'];fileinfo=h['fileinfo'];world=h['world'];verify_existing=h['verify_existing']
def write(n,v):(OUT/n).write_text(json.dumps(v,indent=2),encoding='utf-8')
def overlap(a,b):
    aa,bb=a.boundingBox,b.boundingBox
    if any(getattr(aa.maxPoint,k)<=getattr(bb.minPoint,k)+1e-8 or getattr(bb.maxPoint,k)<=getattr(aa.minPoint,k)+1e-8 for k in ('x','y','z')):return 0.0
    tm=adsk.fusion.TemporaryBRepManager.get();c=tm.copy(a)
    assert tm.booleanOperation(c,tm.copy(b),adsk.fusion.BooleanTypes.IntersectionBooleanType)
    return c.volume*1000
def bodies():
    return {o.name:[world(b,o.transform2) for b in o.component.bRepBodies] for o in design(state()['assembly']).rootComponent.allOccurrences}
def collisions(bs):
    names=list(bs);rows=[]
    for i,a in enumerate(names):
        for b in names[i+1:]:
            vol=sum(overlap(x,y) for x in bs[a] for y in bs[b])
            if vol>0.001:rows.append(dict(a=a,b=b,volume_mm3=vol))
    return rows
def verify_static():
    s=state();verify_existing();asm=s['assembly'];before=snapshot(asm);d=design(asm);r=d.rootComponent
    bs=bodies();s['after_bodies']=bs
    baseline={}
    occs={o.name:o for o in r.allOccurrences}
    for old in s['before']['occurrences']:
        mat=adsk.core.Matrix3D.create();assert mat.setWithArray(old['transform'])
        raw=[s['pinion_original_body']] if old['name']=='Pinion:1' else list(occs[old['name']].component.bRepBodies)
        baseline[old['name']]=[world(b,mat) for b in raw]
    oldcoll=collisions(baseline);newcoll=collisions(bs)
    sn=s['spacer_occ'].name;sp=bs[sn][0];rack=bs['Rack:1'][0];bar=bs['Bar V3:1'][0];gear=bs['Pinion:1'][0]
    holes={}
    for name in [sn,'Rack:1','Bar V3:1']:
        rows=[]
        for b in bs[name]:
            for face in b.faces:
                cyl=adsk.core.Cylinder.cast(face.geometry)
                if cyl and abs(cyl.radius*10-1.7)<1e-5 and abs(cyl.axis.z)>0.999:
                    rows.append(dict(x_mm=cyl.origin.x*10,y_mm=cyl.origin.y*10,r_mm=cyl.radius*10))
        holes[name]=rows
    sp_holes=holes[sn];assert len(sp_holes)==2
    holes_aligned=all(any(abs(a['x_mm']-b['x_mm'])<1e-5 and abs(a['y_mm']-b['y_mm'])<1e-5 for b in holes[n]) for a in sp_holes for n in ['Rack:1','Bar V3:1'])
    gaps=dict(rack_to_spacer_mm=(sp.boundingBox.minPoint.z-rack.boundingBox.maxPoint.z)*10,
              spacer_to_bar_mm=(bar.boundingBox.minPoint.z-sp.boundingBox.maxPoint.z)*10)
    width=(min(rack.boundingBox.maxPoint.z,gear.boundingBox.maxPoint.z)-max(rack.boundingBox.minPoint.z,gear.boundingBox.minPoint.z))*10
    joints=[dict(name=j.name,valid=j.isValid,suppressed=j.isSuppressed,motion=int(j.jointMotion.jointType),one=j.occurrenceOne.name,two=j.occurrenceTwo.name) for j in r.asBuiltJoints]
    allowed={tuple(sorted([x['a'],x['b']])):x['volume_mm3'] for x in oldcoll if set([x['a'],x['b']])!=set(['Pinion:1','Rack:1'])}
    extra=[x for x in newcoll if tuple(sorted([x['a'],x['b']])) not in allowed or abs(x['volume_mm3']-allowed[tuple(sorted([x['a'],x['b']]))])>0.01]
    out=dict(baseline_collisions=oldcoll,current_collisions=newcoll,new_or_increased_collisions=extra,
        holes=holes,holes_aligned=holes_aligned,contact_gaps=gaps,gear_rack_width_overlap_mm=width,
        pinion_motor_intersection_mm3=sum(overlap(a,b) for a in bs['Pinion:1'] for b in bs['EMG30:1']),
        spacer_intersections=[x for x in newcoll if sn in [x['a'],x['b']]],as_built_joints=joints,
        offset_expression=d.allParameters.itemByName('d29').expression,
        body_count=sum(len(b) for b in bs.values()),occurrence_count=len(bs))
    out['verified']=not extra and holes_aligned and all(abs(g)<1e-5 for g in gaps.values()) and abs(width-6)<1e-5 and len(joints)==1 and all(j['valid'] and not j['suppressed'] and j['motion']==0 and set([j['one'],j['two']])==set([sn,'Rack:1']) for j in joints)
    write('static_verification.json',out);assert out['verified'],out
    assert snapshot(asm)==before
    print('STATIC CHECK PASSED: GEAR/RACK AND SPACER CLEAR; EXISTING UNRELATED CONTACTS UNCHANGED')
def verify_motion():
    s=state();asm=s['assembly'];before=snapshot(asm);bs=bodies();tm=adsk.fusion.TemporaryBRepManager.get()
    gear=bs['Pinion:1'][0];rack=bs['Rack:1'][0];roll=[]
    def moved(b,dy):
        m=adsk.core.Matrix3D.create();m.translation=adsk.core.Vector3D.create(0,dy/10,0);return world(b,m)
    def rotated(b,dy):
        m=adsk.core.Matrix3D.create();assert m.setToRotation(dy/10.5,adsk.core.Vector3D.create(0,0,1),adsk.core.Point3D.create(-8,0.05,8.31));return world(b,m)
    for i in range(49):
        dy=math.pi*1.5*i/48
        roll.append(dict(travel_mm=dy,intersection_mm3=overlap(rotated(gear,dy),moved(rack,dy))))
    moving=[n for n in bs if n.startswith(('Rack:','Bar V3:','Pololu ','Pen Holder','Pen:','Rack Bar Spacer'))]
    assert len(moving)==6
    rows=[]
    for dy in range(-65,66,5):
        transformed={n:[moved(b,dy) for b in bb] if n in moving else [rotated(b,dy) for b in bb] if n=='Pinion:1' else bb for n,bb in bs.items()}
        cc=[]
        for name in moving:
            for target,bb in transformed.items():
                if target in moving:continue
                v=sum(overlap(a,b) for a in transformed[name] for b in bb)
                if v>0.001:cc.append(dict(moving=name,fixed=target,volume_mm3=v))
        rows.append(dict(travel_mm=dy,collisions=cc))
    out=dict(method='Temporary BRep copies. 49 samples over one tooth pitch; additional +/-65 mm carriage samples in 5 mm steps. New pinion already rephased; only dy/r rotation added. Includes actual spacer in moving group. Shaft fit checked statically because real motor shaft rotates with pinion. Internal moving-group interfaces checked statically. No screw models or continuous collision certification.',
        one_pitch_samples=roll,max_mesh_intersection_mm3=max(x['intersection_mm3'] for x in roll),moving=moving,travel_samples=rows,
        spacer_collisions=[dict(travel_mm=row['travel_mm'],**c) for row in rows for c in row['collisions'] if c['moving'].startswith('Rack Bar Spacer')])
    write('motion_verification.json',out)
    assert out['max_mesh_intersection_mm3']<0.001 and not out['spacer_collisions']
    assert snapshot(asm)==before
    print('ONE PITCH MESH AND SPACER TRAVEL SAMPLES PASSED; PRE-EXISTING END-TRAVEL COLLISIONS RECORDED')
def save():
    s=state();asm=s['assembly'];assert asm.dataFile.id==h['ASM'];verify_existing();d=design(asm)
    for fn in ['static_verification.json','motion_verification.json']:assert (OUT/fn).exists()
    if d.snapshots.hasPendingSnapshot:
        snap=d.snapshots.add();assert snap;snap.name='Rack 4mm spacer assembly position'
    verify_existing()
    s['saved_expected']=snapshot(asm);write('assembly_after_before_save.json',s['saved_expected'])
    assert asm.save('Align copied pinion teeth phase; add 4 mm rack-to-Bar spacer and lower rack 4 mm. Original parts and other assembly poses preserved. Static and sampled mesh checks completed.')
    print('COPIED ASSEMBLY AND NEW SPACER SAVE REQUESTED')
def reopen():
    s=state();asm=s['assembly'];df=asm.dataFile.latestVersion
    assert df.versionNumber==5 and df.isComplete and not asm.isModified
    sp=s['spacer_occ'].documentReference.dataFile
    assert sp and sp.isComplete and sp.parentFolder.id==h['FOLDER'] and sp.versionNumber==1
    app=adsk.core.Application.get()
    assert asm.close(False)
    doc=app.documents.open(df,True);assert doc;s['assembly']=doc
    r=design(doc).rootComponent;s['spacer_occ']=next(o for o in r.allOccurrences if o.name=='Rack Bar Spacer 4mm:1')
    verify_existing();verify_static()
    after=snapshot(doc)
    assert all(x and x['folder_id']==h['FOLDER'] for x in after['references'])
    assert not doc.isModified
    write('reopened.json',dict(file=fileinfo(doc.dataFile),spacer=fileinfo(s['spacer_occ'].documentReference.dataFile),snapshot=after,originals_unchanged=h['originals_ok'](s),verified=True))
    print('SAVED ASSEMBLY v5 AND SPACER v1 REOPENED AND VERIFIED; ORIGINALS UNCHANGED')
try:
    if MODE=='static':verify_static()
    elif MODE=='motion':verify_motion()
    elif MODE=='save':save()
    elif MODE=='reopen':reopen()
except Exception:
    write('verification_error.json',dict(mode=MODE,error=traceback.format_exc()));print(traceback.format_exc())
