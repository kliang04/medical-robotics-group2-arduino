"""Read-only current-pose contact check using transient BRep copies only."""
import adsk.core, adsk.fusion, json, traceback
from pathlib import Path
OUT=Path(__file__).resolve().parent
def main():
    app=adsk.core.Application.get()
    des=adsk.fusion.Design.cast(app.activeProduct)
    assert app.activeDocument.name=='Assembled Robot V3'
    tm=adsk.fusion.TemporaryBRepManager.get()
    bodies=[]
    for o in des.rootComponent.allOccurrences:
        for b in o.component.bRepBodies:
            cp=tm.copy(b)
            assert tm.transform(cp,o.transform2)
            bodies.append((o.name,b.name,cp))
    result={'method':'Transient copies transformed into assembly coordinates; positive-volume intersections only; current pose only.', 'contacts':[], 'joints':[], 'failed_pairs':[], 'motor_cylinders':[]}
    for name,_,b in bodies:
        if not name.startswith('Pololu'):continue
        for f in b.faces:
            c=adsk.core.Cylinder.cast(f.geometry)
            if c:
                box=f.boundingBox
                result['motor_cylinders'].append(dict(radius_mm=c.radius*10,origin_mm=[10*getattr(c.origin,k) for k in ('x','y','z')],axis=[getattr(c.axis,k) for k in ('x','y','z')],min_mm=[10*getattr(box.minPoint,k) for k in ('x','y','z')],max_mm=[10*getattr(box.maxPoint,k) for k in ('x','y','z')]))
    for i,(an,ab,a) in enumerate(bodies):
        for bn,bb,b in bodies[i+1:]:
            if an==bn:continue
            aabb,bbbb=a.boundingBox,b.boundingBox
            if any(getattr(aabb.maxPoint,k)<=getattr(bbbb.minPoint,k)+1e-7 or getattr(bbbb.maxPoint,k)<=getattr(aabb.minPoint,k)+1e-7 for k in ('x','y','z')):continue
            try:
                cp=tm.copy(a)
                success=tm.booleanOperation(cp,tm.copy(b),adsk.fusion.BooleanTypes.IntersectionBooleanType)
                if success and cp.volume*1000>0.001:
                    box=cp.boundingBox
                    result['contacts'].append(dict(a=an,body_a=ab,b=bn,body_b=bb,intersection_mm3=cp.volume*1000,
                        intersection_bbox_mm=dict(min=[10*getattr(box.minPoint,k) for k in ('x','y','z')],max=[10*getattr(box.maxPoint,k) for k in ('x','y','z')])))
                if not success:result['failed_pairs'].append([an,bn])
            except Exception as e:result['failed_pairs'].append([an,bn,str(e)])
    for key in ('joints','asBuiltJoints'):
        for j in getattr(des.rootComponent,key):
            d=dict(collection=key,name=j.name,type=j.jointMotion.objectType)
            for k in ('occurrenceOne','occurrenceTwo'):
                try:d[k]=getattr(j,k).name
                except:pass
            for k in ('slideLimits','rotationLimits'):
                try:
                    lim=getattr(j.jointMotion,k)
                    d[k]={n:getattr(lim,n) for n in ('isMinimumValueEnabled','isMaximumValueEnabled','minimumValue','maximumValue')}
                except:pass
            result['joints'].append(d)
    (OUT/'current_pose_contacts.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print('READ-ONLY CURRENT POSE CHECK COMPLETE',len(result['contacts']),'positive-volume contacts')
try:main()
except:print(traceback.format_exc())
