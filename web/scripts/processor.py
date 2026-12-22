"""Run from web/ with Blender --background --factory-startup -P scripts/processor.py."""
import bpy, bmesh
import sys
from pathlib import Path

if not bpy.app.background or bpy.data.filepath:
    raise RuntimeError('Use an empty background session.')
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
materials = {}
for name, shade, metal, roughness in [
    ('Aluminium', (.49,.5,.5), .92,.23), ('Edge',(.78,.79,.8),.96,.19),
    ('Ceramic',(.022,.022,.021),.3,.36), ('Laminate',(.01,.012,.012),.52,.37),
    ('Alloy',(.27,.78,.46),.82,.24), ('Etching',(.82,.85,.83),.42,.22),
    ('Titanium',(.09,.092,.094),.72,.36), ('Die',(.042,.105,.071),.79,.2)]:
    m=bpy.data.materials.new(name)
    m.diffuse_color=(*shade,1)
    m.metallic=metal
    m.roughness=roughness
    m.use_nodes=True
    bsdf=next(node for node in m.node_tree.nodes if node.type=="BSDF_PRINCIPLED")
    bsdf.inputs["Base Color"].default_value=(*shade,1)
    bsdf.inputs["Metallic"].default_value=metal
    bsdf.inputs["Roughness"].default_value=roughness
    materials[name]=m

def plate(name,material,size,bottom,top,chamfer,bevel, x=0,y=0):
    w,h = (size,size) if isinstance(size,(int,float)) else size
    a,b,c=w/2,h/2,chamfer
    outline=[(-a+c,-b),(a-c,-b),(a,-b+c),(a,b-c),(a-c,b),(-a+c,b),(-a,b-c),(-a,-b+c)]
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata([(u,v,z) for z in [bottom,top] for u,v in outline],[],
        [tuple(reversed(range(8))),tuple(range(8,16))]+[(i,(i+1)%8,(i+1)%8+8,i+8) for i in range(8)])
    mesh.update()
    bm=bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.bevel(bm,geom=list(bm.edges),offset=bevel,segments=4,affect='EDGES')
    bmesh.ops.triangulate(bm,faces=list(bm.faces))
    bm.to_mesh(mesh)
    bm.free()
    obj=bpy.data.objects.new(name,mesh)
    scene.collection.objects.link(obj)
    obj.location=(x,y,0)
    mesh.materials.append(materials[material])
    return obj

# All pieces meet in the assembled view. Each name prefixes its moving assembly.
plate('Base_PCB','Laminate',4.45,0,.108,.105,.024)
plate('Base_Bus','Alloy',4.42,.108,.13,.1,.006)
plate('Base_Top','Ceramic',4.45,.13,.207,.105,.014)
plate('Base_Socket','Titanium',3.44,.207,.275,.09,.021)
plate('Core_Bottom','Edge',3.32,.275,.355,.115,.015)
plate('Core_Channel','Alloy',3.29,.355,.385,.113,.008)
plate('Core_Wafer','Ceramic',3.32,.385,.45,.115,.014)
for i in range(4):
    plate('Core_Die'+str(i),'Die',1.505,.45,.53,.04,.009,
          .77 if i%2 else -.77,.77 if i<2 else -.77)
plate('Lid_Lip','Aluminium',3.68,.53,.615,.19,.024)
plate('Lid_Seal','Ceramic',3.56,.615,.663,.155,.01)
plate('Lid_Rim','Edge',3.64,.663,.842,.2,.045)
plate('Lid_Face','Titanium',3.49,.842,.88,.161,.012)
for i in range(2):
    plate('Lid_Logo'+str(i),'Etching',(1.06,.195),.88,.896,.012,.004,0,(i-.5)*.406)

root=Path(__file__).resolve().parents[1]
qa_dir=Path.home()/'.codex/skills/blender-asset-qa/scripts'
bpy.context.view_layer.update()
# Cube-project UV islands for procedural material variants.
bpy.ops.object.select_all(action='SELECT')
bpy.context.view_layer.objects.active=next(iter(scene.objects))
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.ops.uv.smart_project(island_margin=.001)
bpy.ops.object.mode_set(mode='OBJECT')
if qa_dir.is_dir():
    sys.path.insert(0,str(qa_dir))
    import qa_check
    result=qa_check.run()
    print('Quality',result.get('pass'),result.get('errors'),result.get('warnings'))
    if not result.get('pass'):
        raise RuntimeError(result)
out=root/'public/processor.glb'
bpy.ops.export_scene.gltf(filepath=str(out),export_format='GLB',export_animations=False,export_cameras=False,export_lights=False,export_yup=True)
print('Export',out,out.stat().st_size,[(o.name,len(o.data.polygons)) for o in scene.objects])
if '--review' in sys.argv:
    import review_shots
    for mode in ['random','wire']:
        print(review_shots.run(out=str(root.parent/'output/playwright'/('chip-'+mode+'.png')),views=['three_quarter','top'],mode=mode,res=300))
