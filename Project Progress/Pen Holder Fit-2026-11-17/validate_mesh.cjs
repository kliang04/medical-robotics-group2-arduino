const fs=require('fs'),path=require('path'),crypto=require('crypto');
const folder=__dirname,file=path.join(folder,'Pen_Holder_V2_Fit.stl');
if(!fs.existsSync(file)){console.log('STL not exported yet');process.exit(2);}
const candidate=JSON.parse(fs.readFileSync(path.join(folder,'candidate.json'),'utf8'));
const data=fs.readFileSync(file),count=data.readUInt32LE(80);if(data.length!==84+50*count)throw Error('Unexpected STL size');
const vertices=[],vertexIds=new Map(),edges=new Map(),triKeys=new Set(),parents=[],triangles=[];
const min=[Infinity,Infinity,Infinity],max=[-Infinity,-Infinity,-Infinity];let volume=0,degenerate=0,duplicates=0;
const sub=(a,b)=>a.map((v,i)=>v-b[i]),cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]],dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
const find=i=>{while(parents[i]!==i){parents[i]=parents[parents[i]];i=parents[i];}return i;};
for(let i=0;i<count;i++){
  parents[i]=i;const points=[],ids=[];
  for(let j=0;j<3;j++){
    const p=[0,1,2].map(k=>data.readFloatLE(84+i*50+12+12*j+4*k));if(!p.every(Number.isFinite))throw Error('Nonfinite vertex');
    p.forEach((v,k)=>{min[k]=Math.min(min[k],v);max[k]=Math.max(max[k],v);});
    const key=p.join(',');if(!vertexIds.has(key)){vertexIds.set(key,vertices.length);vertices.push(p);}ids.push(vertexIds.get(key));points.push(p);
  }
  const normal=cross(sub(points[1],points[0]),sub(points[2],points[0])),area=Math.hypot(...normal)/2;
  triangles.push({points,normal,area});volume+=dot(points[0],cross(points[1],points[2]))/6;if(area<1e-10)degenerate++;
  const key=ids.slice().sort((a,b)=>a-b).join(',');if(triKeys.has(key))duplicates++;triKeys.add(key);
  for(let j=0;j<3;j++){const a=ids[j],b=ids[(j+1)%3],key=Math.min(a,b)+','+Math.max(a,b);if(!edges.has(key))edges.set(key,[]);edges.get(key).push({i,dir:a<b?1:-1});}
}
let boundary=0,nonmanifold=0,winding=0;
for(const list of edges.values()){
  if(list.length===1)boundary++;if(list.length>2)nonmanifold++;if(list.length===2&&list[0].dir===list[1].dir)winding++;
  for(let j=1;j<list.length;j++){const a=find(list[0].i),b=find(list[j].i);parents[b]=a;}
}
const components=new Set(parents.map((_,i)=>find(i))).size;
const hole=triangles.filter(t=>t.points.every(p=>Math.hypot(p[0],p[1])<1.56)&&Math.abs(t.normal[2])<1e-7&&t.area>0);
const holePoints=hole.flatMap(t=>t.points),holeMin=[0,1,2].map(k=>Math.min(...holePoints.map(p=>p[k]))),holeMax=[0,1,2].map(k=>Math.max(...holePoints.map(p=>p[k])));
const flat=hole.filter(t=>t.points.every(p=>Math.abs(p[1]-1.1)<1e-5));
const flatArea=flat.reduce((a,t)=>a+t.area,0),flatExpected=2*Math.sqrt(1.55**2-1.1**2)*15.25;
const holePassed=Math.abs(holeMin[2])<1e-6&&Math.abs(holeMax[2]-15.25)<1e-6&&Math.abs(holeMin[1]+1.55)<1e-5&&Math.abs(holeMax[1]-1.1)<1e-5&&Math.abs(flatArea-flatExpected)<0.001;
// Curved XY extrema need not fall on STL vertices; keep the planar Z cut strict.
const bboxTolerance=[0.001,0.001,0.00001];
const bboxErrors={min_mm:min.map((v,i)=>v-candidate.shape.bbox.min_mm[i]),max_mm:max.map((v,i)=>v-candidate.shape.bbox.max_mm[i])};
const bboxPassed=bboxErrors.min_mm.every((v,i)=>Math.abs(v)<bboxTolerance[i])&&bboxErrors.max_mm.every((v,i)=>Math.abs(v)<bboxTolerance[i]);
const volumeError=volume-candidate.shape.volume_mm3,volumeRelativeError=volumeError/candidate.shape.volume_mm3;
const topologyPassed=components===1&&boundary===0&&nonmanifold===0&&winding===0&&degenerate===0&&duplicates===0&&volume>0;
const result={file,sha256:crypto.createHash('sha256').update(data).digest('hex'),method:'Independent binary STL parsing and edge topology; local D-hole planar facet and bounding-box checks. Curved XY extrema allow 0.001 mm chord approximation; planar Z allows 0.00001 mm. No CAD or UI access. No general self-intersection test.',triangles:count,vertices:vertices.length,edges:edges.size,components,boundary_edges:boundary,nonmanifold_edges:nonmanifold,winding_mismatches:winding,degenerate_triangles:degenerate,duplicate_triangles:duplicates,topology_passed:topologyPassed,min_mm:min,max_mm:max,bbox_errors:bboxErrors,bbox_tolerance_mm:bboxTolerance,bbox_passed:bboxPassed,signed_volume_mm3:volume,expected_cad_volume_mm3:candidate.shape.volume_mm3,volume_error_mm3:volumeError,volume_relative_error:volumeRelativeError,volume_passed:Math.abs(volumeRelativeError)<0.001,D_hole:{vertical_surface_triangles:hole.length,min_mm:holeMin,max_mm:holeMax,flat_y_mm:1.1,flat_area_mm2:flatArea,expected_flat_area_mm2:flatExpected,passed:holePassed},passed:topologyPassed&&bboxPassed&&Math.abs(volumeRelativeError)<0.001&&holePassed};
fs.writeFileSync(path.join(folder,'mesh_validation.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result,null,2));if(!result.passed)process.exitCode=1;
