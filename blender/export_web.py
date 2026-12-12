import sys, json, bpy
sys.argv = ['x']
import aquasync_scene as SC
SC.apply(0)
# glTF-friendly glass
g = bpy.data.materials['glass']; g.node_tree.nodes.clear()
o = g.node_tree.nodes.new('ShaderNodeOutputMaterial'); b = g.node_tree.nodes.new('ShaderNodeBsdfPrincipled')
b.inputs['Base Color'].default_value = (0.9, 0.96, 1, 1); b.inputs['Roughness'].default_value = 0.05; b.inputs['Transmission Weight'].default_value = 1.0; b.inputs['Alpha'].default_value = 0.25
g.node_tree.links.new(b.outputs[0], o.inputs['Surface']); g.blend_method = 'BLEND' if hasattr(g, 'blend_method') else None
for ob in list(bpy.data.objects):
    if ob.type in ('CURVE', 'FONT'):
        bpy.ops.object.select_all(action='DESELECT'); ob.select_set(True); bpy.context.view_layer.objects.active = ob
        bpy.ops.object.convert(target='MESH')
for nm in ('scr_txt',):
    bpy.data.objects[nm].hide_render = True
lights = [ob for ob in bpy.data.objects if ob.type == 'LIGHT']
for l in lights: bpy.data.objects.remove(l)
bpy.ops.export_scene.gltf(filepath='../model/aquasync.glb', export_format='GLB', export_apply=True, export_cameras=False, export_lights=False, use_visible=False)
json.dump({'ph': SC.PATH_PH, 'tu': SC.PATH_TU, 'nozB': SC.NOZ_B, 'waterTop': SC.WATER_TOP, 'streamTop': SC.STREAM_TOP, 'inX': SC.INX, 'Z0': SC.Z0, 'WL': SC.WL, 'TX': SC.TX, 'TY': SC.TY, 'TW': SC.TW,
           'bubbles': [[b.name, p0, ox, oy, spd, wob] for (b, p0, ox, oy, spd, wob) in SC.bubbles]}, open('../model/paths.json', 'w'))
print('EXPORTED')
