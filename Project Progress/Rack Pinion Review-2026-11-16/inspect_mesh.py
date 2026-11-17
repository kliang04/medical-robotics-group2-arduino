"""Read-only mesh inspection. All motion/booleans operate on temporary BRep copies."""
import adsk.core, adsk.fusion, builtins, json, traceback, math, datetime
from pathlib import Path
OUT=Path(__file__).resolve().parent
ASM='urn:adsk.wipprod:dm.lineage:8x7h0e3pSD-xEBMJdair7g'
FOLDER='urn:adsk.wipprod:fs.folder:co.na5XXoODR_KKhngt_9Q0yw'
helper=OUT.parent/'Independent Copy-2026-11-16'/'copy_and_verify.py'
ns={'__file__':str(helper),'MODE':None}
exec(compile(helper.read_text(encoding='utf-8'),str(helper),'exec'),ns)
snapshot=ns['snapshot'];fileinfo=ns['fileinfo']
geom=OUT.parent/'Design Review-2026-11-16'/'inspect_current_design.py'
gn={'__file__':str(geom)}
# Load definitions without the script's top-level main() call.
exec(compile(geom.read_text(encoding='utf-8').split('try:main()')[0],str(geom),'exec'),gn)
def write(name,value):(OUT/name).write_text(json.dumps(value,indent=2),encoding='utf-8')
def design(doc):return adsk.fusion.Design.cast(doc.products.itemByProductType('DesignProductType'))
def verify_unchanged(s):
    after=snapshot(s['doc']);same=after==s['before']
    write('unchanged.json',dict(verified=same,file=after['file'],modified_before=s['before']['modified'],modified_after=after['modified']))
    assert same,'Document changed during read-only inspection.'
def inspect():
    app=adsk.core.Application.get()
    docs=[d for d in app.documents if d.dataFile and d.dataFile.id==ASM]
    assert len(docs)==1
    doc=docs[0];assert doc.dataFile.parentFolder.id==FOLDER
    assert not hasattr(builtins,'_rack_mesh_review')
    s=dict(doc=doc,before=snapshot(doc),bodies={})
    builtins._rack_mesh_review=s
    write('assembly_before.json',s['before'])
    d=design(doc);tm=adsk.fusion.TemporaryBRepManager.get();items=[]
    for o in d.rootComponent.allOccurrences:
        cps=[]
        for body in o.component.bRepBodies:
            cp=tm.copy(body);assert tm.transform(cp,o.transform2);cps.append(cp)
        s['bodies'][o.name]=cps
        if not any(o.name.startswith(x) for x in ['Pinion','Rack','EMG30','Bar V3','Guide Rail']):continue
        c=o.component
        r=dict(name=o.name,file=fileinfo(o.documentReference.dataFile),transform=list(o.transform2.asArray()),
               bodies=[gn['body'](b,True) for b in cps],features=[],attributes=[])
        for a in c.attributes:r['attributes'].append(dict(group=a.groupName,name=a.name,value=a.value))
        for f in c.features:
            fd=dict(name=f.name,type=f.objectType,health=int(f.healthState))
            for key in ['quantity','quantityOne','quantityTwo','distanceOne','distanceTwo']:
                try:
                    p=getattr(f,key);fd[key]=dict(name=p.name,value=p.value,expression=p.expression)
                except:pass
            r['features'].append(fd)
        try:r['parameters']=[dict(name=p.name,value=p.value,expression=p.expression) for p in c.modelParameters]
        except:pass
        items.append(r)
    cs=[]
    for c in d.rootComponent.allAssemblyConstraints:
        r=dict(name=c.name,health=int(c.healthState),suppressed=c.isSuppressed,relationships=[])
        try:
            for gr in c.geometricRelationships:
                item={'type':gr.objectType}
                for key in ['geometryOne','geometryTwo','entityOne','entityTwo']:
                    try:
                        ent=getattr(gr,key);oc=ent.assemblyContext
                        item[key]=dict(type=ent.objectType,occurrence=oc.name if oc else None)
                    except:pass
                r['relationships'].append(item)
        except:pass
        cs.append(r)
    report=dict(captured_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),file=fileinfo(doc.dataFile),
                modified=doc.isModified,occurrences=items,constraints=cs,joints=d.rootComponent.joints.count,
                as_built_joints=d.rootComponent.asBuiltJoints.count,motion_links=d.rootComponent.motionLinks.count)
    write('current_mesh.json',report)
    verify_unchanged(s)
    print('READ-ONLY COPY MESH INSPECTED; GEOMETRY AND DOCUMENT STATE UNCHANGED')
def overlap(a,b):
    tm=adsk.fusion.TemporaryBRepManager.get();r=tm.copy(a)
    assert tm.booleanOperation(r,tm.copy(b),adsk.fusion.BooleanTypes.IntersectionBooleanType)
    return r.volume*1000
def sweep():
    s=builtins._rack_mesh_review;tm=adsk.fusion.TemporaryBRepManager.get()
    gear=s['bodies']['Pinion:1'][0];rack=s['bodies']['Rack:1'][0]
    a=[x for x in s['before']['occurrences'] if x['name']=='Pinion:1'][0]['transform']
    center=adsk.core.Point3D.create(a[3],a[7],a[11]);axis=adsk.core.Vector3D.create(0,0,1)
    def pair(angle_deg,dy_mm=0,dz_mm=0):
        g=tm.copy(gear);r=tm.copy(rack)
        rot=adsk.core.Matrix3D.create();assert rot.setToRotation(math.radians(angle_deg),axis,center);assert tm.transform(g,rot)
        mov=adsk.core.Matrix3D.create();mov.translation=adsk.core.Vector3D.create(0,dy_mm/10,dz_mm/10);assert tm.transform(r,mov)
        return overlap(g,r)
    # Phase scan spans one pinion tooth pitch at the actual current rack pose.
    pitch=360/14
    phase=[dict(angle_deg=-pitch/2+i*pitch/72,intersection_mm3=pair(-pitch/2+i*pitch/72)) for i in range(73)]
    # Geometric initial phase from current rack gap centers and pinion tooth center.
    closest_gap_offset_mm=0.5-(7.097774794697912-7.06855)
    correction=-math.degrees(closest_gap_offset_mm/10.5)
    fine=[dict(angle_deg=correction+i*0.025,intersection_mm3=pair(correction+i*0.025)) for i in range(-12,13)]
    roll=[]
    for i in range(49):
        travel=math.pi*1.5*i/48
        angle=correction+math.degrees(travel/10.5)
        roll.append(dict(travel_mm=travel,angle_deg=angle,current_width_intersection_mm3=pair(angle,travel),
            full_width_intersection_mm3=pair(angle,travel,-4.025)))
    out=dict(method='Temporary BRep transforms only; no occurrence transforms or CAD edits.',current_intersection_mm3=pair(0),
      phase_scan=phase,phase_correction_candidate_deg=correction,fine_phase_scan=fine,one_pitch_rolling_scan=roll,
      current_width_max_intersection_mm3=max(x['current_width_intersection_mm3'] for x in roll),
      full_width_max_intersection_mm3=max(x['full_width_intersection_mm3'] for x in roll))
    write('mesh_sweep.json',out);verify_unchanged(s)
    print('READ-ONLY TEMPORARY MESH SWEEP COMPLETE',out['current_intersection_mm3'],out['current_width_max_intersection_mm3'])
def clearance():
    s=builtins._rack_mesh_review;tm=adsk.fusion.TemporaryBRepManager.get()
    moving=[n for n in s['bodies'] if n.startswith(('Rack:','Bar V3:','Pololu ','Pen Holder','Pen:'))]
    assert len(moving)==5,moving
    sweepdata=json.loads((OUT/'mesh_sweep.json').read_text())
    phase=sweepdata['phase_correction_candidate_deg'];rows=[]
    for dz in [0,-4.0]:
        for dy in range(-65,66,5):
            transformed={}
            for name,bodies in s['bodies'].items():
                if name not in moving and name!='Pinion:1':transformed[name]=bodies;continue
                matrix=adsk.core.Matrix3D.create()
                if name=='Pinion:1':
                    assert matrix.setToRotation(math.radians(phase)+dy/10.5,adsk.core.Vector3D.create(0,0,1),adsk.core.Point3D.create(-8,0.05,8.31))
                else:matrix.translation=adsk.core.Vector3D.create(0,dy/10,dz/10 if name=='Rack:1' else 0)
                transformed[name]=[]
                for body in bodies:
                    b=tm.copy(body);assert tm.transform(b,matrix);transformed[name].append(b)
            collisions=[]
            for name in moving:
                for target,other in transformed.items():
                    if target in moving:continue
                    for a in transformed[name]:
                        for b in other:
                            ab,bb=a.boundingBox,b.boundingBox
                            if any(getattr(ab.maxPoint,k)<=getattr(bb.minPoint,k)+1e-7 or getattr(bb.maxPoint,k)<=getattr(ab.minPoint,k)+1e-7 for k in ('x','y','z')):continue
                            vol=overlap(a,b)
                            if vol>0.001:collisions.append(dict(moving=name,fixed=target,intersection_mm3=vol))
            rows.append(dict(rack_height_change_mm=dz,carriage_travel_mm=dy,collisions=collisions))
            write('travel_clearance.json',dict(method='Temporary 5 mm step samples over +/-65 mm; moving group translated together, pinion driven by ideal ratio. Rack -4 mm is hypothetical only; excludes new spacer/screw geometry and internal moving-group interfaces.',samples=rows))
    verify_unchanged(s)
    print('TEMPORARY TRAVEL/CLEARANCE SAMPLES COMPLETE; NO MODEL EDITS')
try:
    if MODE=='inspect':inspect()
    elif MODE=='sweep':sweep()
    elif MODE=='clearance':clearance()
except Exception:
    write('last_error.json',dict(mode=MODE,error=traceback.format_exc()))
    print(traceback.format_exc())
