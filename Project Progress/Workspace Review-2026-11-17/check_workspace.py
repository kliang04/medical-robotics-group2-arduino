"""Read-only configuration-space checks of saved independent assembly v7.
All transformations/Boolean operations use TemporaryBRep copies only.
No component transforms, parameters, visibility, features, saves or recomputes.
"""
import adsk.core, adsk.fusion, builtins, json, math, traceback, time
from pathlib import Path
OUT=Path(__file__).resolve().parent
hp=OUT.parent/'Pen Holder Fit-2026-11-17'/'revise_holder.py';h={'__file__':str(hp),'MODE':None}
exec(compile(hp.read_text(encoding='utf-8'),str(hp),'exec'),h)
snapshot=h['snapshot'];fileinfo=h['fileinfo'];des=h['des'];world=h['world'];tm=h['tm'];box=h['box'];intersection=h['intersection'];gn=h['gn']
def write(n,v):(OUT/n).write_text(json.dumps(v,indent=2),encoding='utf-8')
def state():return builtins._workspace_v7
def ivol(a,b):
    aa,bb=a.boundingBox,b.boundingBox
    if any(getattr(aa.maxPoint,k)<=getattr(bb.minPoint,k)+1e-8 or getattr(bb.maxPoint,k)<=getattr(aa.minPoint,k)+1e-8 for k in ('x','y','z')):return 0.0
    return intersection(a,b).volume*1000
def move(b,dy=0,dz=0):
    m=adsk.core.Matrix3D.create();m.translation=adsk.core.Vector3D.create(0,dy/10,dz/10);return world(b,m)
def rot(b,angle,cx=0.3,cy=6.797774794697915):
    m=adsk.core.Matrix3D.create();assert m.setToRotation(math.radians(angle),adsk.core.Vector3D.create(0,0,1),adsk.core.Point3D.create(cx/10,cy/10,0));return world(b,m)
def guard():
    s=state();assert snapshot(s['doc'])==s['before'],'CAD document changed during read-only review'
    assert {f.id:fileinfo(f) for f in s['source'].dataFiles}==s['source_before']
def init():
    app=adsk.core.Application.get();docs=[d for d in app.documents if d.dataFile and d.dataFile.id==h['ASM']]
    assert len(docs)==1;doc=docs[0];assert doc.dataFile.parentFolder.id==h['FOLDER'] and doc.dataFile.versionNumber==7 and not doc.isModified
    assert not hasattr(builtins,'_workspace_v7')
    r=des(doc).rootComponent;src=next(f for f in doc.dataFile.parentProject.rootFolder.dataFolders if f.id==h['SOURCE'])
    bs={o.name:[world(b,o.transform2) for b in o.component.bRepBodies] for o in r.allOccurrences}
    motor=next(n for n in bs if n.startswith('Pololu'))
    fixed=[n for n in bs if not n.startswith(('Rack:','Bar V3:','Pololu ','Pen Holder','Pen:','Rack Bar Spacer'))]
    linear=['Rack:1','Bar V3:1',motor,'Rack Bar Spacer 4mm:1']
    housing=intersection(bs[motor][0],box(-10,10,-5,20,60,105.47))
    builtins._workspace_v7=dict(doc=doc,before=snapshot(doc),bs=bs,motor=motor,fixed=fixed,linear=linear,source=src,
        source_before={f.id:fileinfo(f) for f in src.dataFiles},housing=housing,linear_cache={},angular_cache={},external_cache={})
    write('assembly_before.json',snapshot(doc))
    write('setup.json',dict(file=fileinfo(doc.dataFile),linear=linear,rotating=['Pen Holder V2:1','Pen:1'],fixed=fixed,
        coordinates=dict(travel='s in mm relative to saved pose, world +Y',angle='theta degrees about world +Z; saved arm toward -Y is zero',pivot_mm=[0.3,6.797774794697915],arm_mm=50),
        pen_height='Model tip Z=0. User confirms manual adjustment only; h=5/10 mm are sensitivity cases, not specified operating heights.',
        bodies={n:[gn['body'](b,False) for b in v] for n,v in bs.items()},
        rack_root_y_mm=[-60.73622520530207,74.93177479469794],conservative_engagement_s_mm=[-62.43177479469794,49.23622520530207],
        left_rail_full_support_s_mm=[-77.09777764081969,62.90222235918031],boolean_volume_threshold_mm3=0.001))
    guard();print('READ-ONLY WORKSPACE MODEL INITIALIZED: SAVED v7; CAD UNCHANGED')
def contacts(groups,targets):
    rows=[]
    for a,aa in groups.items():
        for b,bb in targets.items():
            vol=sum(ivol(x,y) for x in aa for y in bb)
            if vol>0.001:rows.append(dict(a=a,b=b,volume_mm3=vol))
    return rows
def linear(sval):
    s=state();key=round(sval,9)
    if key in s['linear_cache']:return s['linear_cache'][key]
    moved={n:[move(b,sval) for b in s['bs'][n]] for n in s['linear']}
    fixed={n:s['bs'][n] for n in s['fixed']}
    fixed['Pinion:1']=[rot(b,math.degrees(sval/10.5),-80,0.5) for b in s['bs']['Pinion:1']]
    c=contacts(moved,fixed);s['linear_cache'][key]=c;return c
def angular(angle,height=0):
    s=state();key=(round(angle,8),height)
    if key in s['angular_cache']:return s['angular_cache'][key]
    moving={n:[move(rot(b,angle),dz=height if n=='Pen:1' else 0) for b in s['bs'][n]] for n in ['Pen Holder V2:1','Pen:1']}
    fixed={n:s['bs'][n] for n in ['Bar V3:1','Rack:1','Rack Bar Spacer 4mm:1']};fixed['Pololu stationary housing']=[s['housing']]
    c=contacts(moving,fixed);s['angular_cache'][key]=dict(bodies=moving,contacts=c);return s['angular_cache'][key]
def external(sval,angle,height=0):
    s=state();key=(round(sval,8),round(angle,8),height)
    if key in s['external_cache']:return s['external_cache'][key]
    moving={n:[move(b,sval) for b in bs] for n,bs in angular(angle,height)['bodies'].items()}
    fixed={n:s['bs'][n] for n in s['fixed'] if n!='Pinion:1'}
    fixed['Pinion:1']=[rot(b,math.degrees(sval/10.5),-80,0.5) for b in s['bs']['Pinion:1']]
    c=contacts(moving,fixed);s['external_cache'][key]=c;return c
def axial():
    guard();rows=[]
    for v in range(-80,81):
        rows.append(dict(s_mm=v,contacts=linear(v)))
        if v%10==0:write('progress.json',dict(stage='axial',s_mm=v));adsk.doEvents()
    state()['axial_rows']=rows;write('axial_scan.json',rows);guard();print('AXIAL 1 mm SCAN COMPLETE; CAD UNCHANGED')
def angular_scan():
    guard();rows=[]
    for a in range(-180,181):
        rows.append(dict(theta_deg=a,contacts=angular(a)['contacts']))
        if a%15==0:write('progress.json',dict(stage='angular',angle_deg=a));adsk.doEvents()
    state()['angular_rows']=rows;write('angular_scan.json',rows);guard();print('ANGULAR 1 degree SCAN COMPLETE; CAD UNCHANGED')
def grid(chunk):
    guard();rows=[];svals=list(range(-70,61,5));angles=list(range(-180,181,5))[chunk*10:(chunk+1)*10]
    for a in angles:
        ac=angular(a)['contacts']
        for sv in svals:
            lc=linear(sv);ec=[] if ac or lc else external(sv,a)
            domain=-62.4317747947<=sv<=49.2362252053
            status='carriage collision' if lc else 'internal rotation collision' if ac else 'external collision' if ec else 'outside conservative engagement' if not domain else 'clear sampled pose'
            rows.append(dict(s_mm=sv,theta_deg=a,status=status,contacts=lc+ac+ec))
        write('progress.json',dict(stage='grid',chunk=chunk,angle_deg=a));adsk.doEvents()
    write('grid_%02d.json'%chunk,rows);guard();print('CONFIGURATION GRID CHUNK',chunk,'COMPLETE; CAD UNCHANGED')
def grid_remaining():
    for chunk in range(8):
        if not (OUT/('grid_%02d.json'%chunk)).exists():grid(chunk)
def bisect_change(fun,a,b):
    ca=bool(fun(a));cb=bool(fun(b));assert ca!=cb
    for i in range(16):
        if b-a<=0.005:break
        m=(a+b)/2
        if bool(fun(m))==ca:a=m
        else:b=m
    return dict(low=a,high=b,low_colliding=ca,high_colliding=cb,low_contacts=fun(a),high_contacts=fun(b))
def boundaries():
    guard();s=state();results=dict(linear=[],internal_rotation=[],external_by_angle=[])
    rows=s.get('axial_rows') or json.loads((OUT/'axial_scan.json').read_text())
    for a,b in zip(rows,rows[1:]):
        if bool(a['contacts'])!=bool(b['contacts']):results['linear'].append(bisect_change(linear,a['s_mm'],b['s_mm']))
    rows=s.get('angular_rows') or json.loads((OUT/'angular_scan.json').read_text())
    for a,b in zip(rows,rows[1:]):
        if bool(a['contacts'])!=bool(b['contacts']):results['internal_rotation'].append(bisect_change(lambda v:angular(v)['contacts'],a['theta_deg'],b['theta_deg']))
    for angle in range(-60,61,5):
        vals=[]
        for v in range(-65,51,5):vals.append((v,external(v,angle)))
        changes=[]
        for (a,ca),(b,cb) in zip(vals,vals[1:]):
            if bool(ca)!=bool(cb):changes.append(bisect_change(lambda v:external(v,angle),a,b))
        results['external_by_angle'].append(dict(theta_deg=angle,changes=changes))
        write('progress.json',dict(stage='boundaries',angle_deg=angle));adsk.doEvents()
    write('boundaries.json',results);guard();print('BOUNDARY BRACKETS REFINED TO 0.005 mm/degrees; CAD UNCHANGED')
def bbox_distance(a,b):
    aa,bb=a.boundingBox,b.boundingBox;v=[]
    for k in ('x','y','z'):v.append(max(0,getattr(aa.minPoint,k)-getattr(bb.maxPoint,k),getattr(bb.minPoint,k)-getattr(aa.maxPoint,k))*10)
    return math.sqrt(sum(x*x for x in v))
def minimum(a,b):
    return adsk.core.Application.get().measureManager.measureMinimumDistance(a,b).value*10
def certify_translation(a,b,lo,hi,depth=0):
    mid=(lo+hi)/2;radius=(hi-lo)/2;c=move(a,mid);lower=bbox_distance(c,b)
    if lower>radius+0.001:return dict(clear=True,method='bounding-box distance bound',clearance_lower_bound_mm=lower-radius,interval=[lo,hi])
    if ivol(c,b)>0.001:return dict(clear=False,reason='midpoint collision',interval=[lo,hi])
    dist=minimum(c,b)
    if dist>radius+0.001:return dict(clear=True,method='minimum-distance translation bound',clearance_lower_bound_mm=dist-radius,interval=[lo,hi])
    if depth>=14:return dict(clear=False,reason='unresolved near-contact interval',interval=[lo,hi],midpoint_distance_mm=dist)
    aa=certify_translation(a,b,lo,mid,depth+1);bb=certify_translation(a,b,mid,hi,depth+1)
    return dict(clear=aa['clear'] and bb['clear'],method='subdivided translation interval',children=[aa,bb])
def cylinder(x,y,r,z0,z1):
    return tm().createCylinderOrCone(adsk.core.Point3D.create(x/10,y/10,z0/10),r/10,adsk.core.Point3D.create(x/10,y/10,z1/10),r/10)
def conservative_domain():
    guard();s=state();lo,hi=-38.0,44.0;theta=55.0;cx,cy=.3,6.797774794697915
    rows=[]
    for a in s['linear']:
        for b in s['fixed']:
            if b=='Pinion:1':continue
            for ai,ab in enumerate(s['bs'][a]):
                for bi,bb in enumerate(s['bs'][b]):
                    if a=='Bar V3:1' and b.startswith('Guide Rail:'):
                        q=bb.boundingBox;env=box(q.minPoint.x*10,q.maxPoint.x*10,q.minPoint.y*10-hi,q.maxPoint.y*10-lo,97,105)
                        result=dict(clear=ivol(ab,env)<0.001,method='entire rail prism swept relative to Bar',clearance_mm=minimum(ab,env))
                    else:result=certify_translation(ab,bb,lo,hi)
                    rows.append(dict(a=a,b=b,ai=ai,bi=bi,result=result))
        write('progress.json',dict(stage='conservative envelope',part=a));adsk.doEvents()
    ax=50*math.sin(math.radians(theta));y0=cy-50-5;y1=cy-50*math.cos(math.radians(theta))+5
    pen_relative=box(cx-ax-5,cx+ax+5,y0,y1,0,144)
    pen_fixed=box(cx-ax-5,cx+ax+5,y0+lo,y1+hi,0,144)
    rot_envelopes=[('pen',pen_relative)]
    holder_layers=[('lower boss cylinder',cylinder(cx,cy,4.99,106,108.75)),('bearing flange cylinder',cylinder(cx,cy,6.25,108.75,109.25)),('upper arm box',box(cx-60.5,cx+60.5,cy-60.5,cy+60.5,109.25,121.25))]
    # Prove the three layers enclose the actual holder, rather than relying only on dimensions.
    rem=tm().copy(s['bs']['Pen Holder V2:1'][0])
    for _,b in holder_layers:rem=h['difference'](rem,b)
    containment=rem.volume*1000
    rot_envelopes+=holder_layers
    hb=s['bs']['Pen Holder V2:1'][0].boundingBox
    radial_bound=math.hypot(max(abs(hb.minPoint.x*10-cx),abs(hb.maxPoint.x*10-cx)),max(abs(hb.minPoint.y*10-cy),abs(hb.maxPoint.y*10-cy)))
    assert radial_bound<=60.5+1e-6
    pen_cylinder=cylinder(cx,cy-50,5,0,144)
    pen_outside_cylinder=h['difference'](s['bs']['Pen:1'][0],pen_cylinder).volume*1000
    assert pen_outside_cylinder<0.001
    pen_cylinder_holder_intersection=ivol(pen_cylinder,s['bs']['Pen Holder V2:1'][0]);assert pen_cylinder_holder_intersection<0.001
    envrows=[];relative_targets={n:s['bs'][n] for n in ['Bar V3:1','Rack:1','Rack Bar Spacer 4mm:1']};relative_targets['Pololu stationary housing']=[s['housing']]
    for label,env in rot_envelopes:
        for n,bs in relative_targets.items():
            for b in bs:
                vol=ivol(env,b);dist=minimum(env,b) if bbox_distance(env,b)<0.01 else bbox_distance(env,b)
                envrows.append(dict(envelope=label,against=n,frame='carriage',intersection_mm3=vol,distance_lower_bound_mm=dist,declared_support_contact=label in ['bearing flange cylinder','upper arm box'] and n=='Bar V3:1'))
        if label=='pen':fixedenv=pen_fixed
        else:
            q=env.boundingBox;fixedenv=box(q.minPoint.x*10,q.maxPoint.x*10,q.minPoint.y*10+lo,q.maxPoint.y*10+hi,q.minPoint.z*10,q.maxPoint.z*10)
        for n in s['fixed']:
            targets=[box(-92,-68,-11.5,12.5,83.1,89.1)] if n=='Pinion:1' else s['bs'][n]
            for b in targets:
                vol=ivol(fixedenv,b);dist=minimum(fixedenv,b) if bbox_distance(fixedenv,b)<0.01 else bbox_distance(fixedenv,b)
                envrows.append(dict(envelope=label,against=n,frame='fixed',intersection_mm3=vol,distance_lower_bound_mm=dist,declared_support_contact=False))
    gearenv=box(-92,-68,-11.5,12.5,83.1,89.1);gearrows=[]
    for n in s['linear']:
        if n=='Rack:1':continue
        for b in s['bs'][n]:gearrows.append(dict(other=n,frame='carriage',result=certify_translation(b,gearenv,lo,hi)))
    emg_upper=[]
    for n in s['fixed']:
        if n=='Pinion:1':continue
        for b in s['bs'][n]:
            if n=='EMG30:1':
                upper=intersection(b,box(-110,-50,-30,20,79.1,100))
                shaft_envelope=cylinder(-80,.5,2.5,79.1,89.1)
                outside=h['difference'](upper,shaft_envelope).volume*1000
                emg_upper.append(outside);assert outside<0.001
                b=intersection(b,box(-110,-50,-30,20,-10,79.1))
                if b.volume<1e-9:continue
            gearrows.append(dict(other=n,frame='fixed',intersection_mm3=ivol(gearenv,b),distance_lower_bound_mm=bbox_distance(gearenv,b)))
    lift=[]
    for height in [0,5,10]:
        ap=move(s['bs']['Pen:1'][0],dz=height)
        lift.append(dict(h_mm=height,holder_intersection_mm3=ivol(ap,s['bs']['Pen Holder V2:1'][0]),
            initial_pose_external=external(0,0,height),negative_collision_example=external(-45,0,height),internal_example=angular(90,height)['contacts']))
    gearok=all(r['result']['clear'] if 'result' in r else r['intersection_mm3']<0.001 for r in gearrows)
    verified=containment<0.001 and gearok and all(r['result']['clear'] for r in rows) and all(r['intersection_mm3']<0.001 for r in envrows) and all(x['holder_intersection_mm3']<0.001 for x in lift)
    out=dict(verified=verified,travel_mm=[lo,hi],angle_deg=[-theta,theta],manual_pen_lift_sensitivity_mm=[0,5,10],
        method='Conservative enclosing solids cover the entire angular/translation rectangle. Sliding-body intervals certified with min distance > half interval motion. Rail swept prisms checked separately. Mesh motion remains the previously sampled nominal tooth pair; existing D-bore and support contacts are intentional.',
        linear_pairs=rows,rotation_envelopes=envrows,holder_outside_envelopes_mm3=containment,holder_xy_radius_bound_mm=radial_bound,
        pen_outside_radius_5_cylinder_mm3=pen_outside_cylinder,pen_lift_envelope_holder_intersection_mm3=pen_cylinder_holder_intersection,
        gear_nonmesh_pairs=gearrows,emg_upper_outside_co_rotating_shaft_mm3=emg_upper,lift_sensitivity=lift,
        limitations=['Not physical stopping-distance or printing validation.','Does not certify continuous gear-tooth contact, friction, cables or fasteners absent from CAD.','Existing holder/Bar support contact and shaft fits are retained.'])
    write('conservative_domain.json',out)
    write('recommended_domain.json',dict(s_min_mm=lo,s_max_mm=hi,theta_min_deg=-theta,theta_max_deg=theta,verified=verified,note='Initial geometry-based candidate only; establish physical homing and verify stopping margin before controller use.'))
    guard();print('CONSERVATIVE DOMAIN CHECK FINISHED',verified,'CAD UNCHANGED')
def finish():
    guard();s=state();domain=json.loads((OUT/'conservative_domain.json').read_text());assert domain['verified']
    rows=[]
    for i in range(8):rows+=json.loads((OUT/('grid_%02d.json'%i)).read_text())
    assert len(rows)==1971 and len({(r['s_mm'],r['theta_deg']) for r in rows})==1971
    write('assembly_after.json',snapshot(s['doc']))
    write('completion.json',dict(verified=True,file=fileinfo(s['doc'].dataFile),modified=s['doc'].isModified,
        assembly_snapshot_unchanged=snapshot(s['doc'])==s['before'],original_files_unchanged={f.id:fileinfo(f) for f in s['source'].dataFiles}==s['source_before'],
        coarse_grid_positions=1971,axial_1mm_positions=161,angular_1deg_positions=361,volume_threshold_mm3=0.001,
        refinement_interval_max=0.005,conservative_domain=dict(travel_mm=domain['travel_mm'],angle_deg=domain['angle_deg'],height_sensitivity_mm=[0,5,10]),
        coordinate_note='Travel and angle zeros are the SAVED CAD v7 pose, not the unhomed Arduino startup position.',
        note='Read-only; no CAD geometry, occurrence poses, constraints, parameters, saves, or control-code edits. Temporary BRep operations only. External/inter-part geometric envelopes validated; not a physical safety or continuous tooth-contact certification.'))
    s['doc'].activate()
    print('WORKSPACE REVIEW COMPLETE: 1971 CONFIGURATIONS; BOUNDARIES REFINED; CANDIDATE s=-38..44 mm / theta=-55..55 deg VERIFIED; SAVED v7 UNCHANGED')
def main():
    mode=globals().get('MODE','init')
    if mode=='init':init()
    elif mode=='axial':axial()
    elif mode=='angular':angular_scan()
    elif mode=='grid':grid(globals().get('CHUNK',0))
    elif mode=='grid_remaining':grid_remaining()
    elif mode=='boundaries':boundaries()
    elif mode=='conservative':conservative_domain()
    elif mode=='finish':finish()
try:main()
except:
    write('last_error.json',dict(mode=globals().get('MODE'),traceback=traceback.format_exc()));print(traceback.format_exc())
