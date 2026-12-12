# Blender 3D explainer

`aquasync_scene.py` builds the AquaSync AI tank, controller, probes, pumps and aerator procedurally and animates the full dosing cycle (batch arrives → sensors read → base pulses → learn → release).

```bash
pip install bpy            # Blender as a Python module (Python 3.11)
ANIM=0-575 RX=1280 RY=720 SMP=16 python aquasync_scene.py   # renders frames to ./out
python export_web.py       # exports the model to ../model/aquasync.glb for the web viewer
```

Rendered with Cycles. The film is in [`../media/AquaSync_AI_3D_How_It_Works.mp4`](../media/).
