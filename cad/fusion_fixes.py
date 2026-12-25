"""Autodesk Fusion 360 API sync script for NecroClaw (`cad/claw-machine.f3d`).

Run inside Fusion 360:
  UTILITIES -> ADD-INS -> Scripts and Add-Ins -> Scripts -> + -> select this file -> Run.

Applies idempotent geometry fixes matching the repaired STLs in `stl/`:
  1. Bridges the 3 severed claw-cage wedges into one monolithic cage with a
     continuous top stiffening ring (Z=401..408 mm, r_in=23.5 mm, r_out=29.6 mm).
  2. Renames/separates the detached X-belt clamp cap inside the Carriage component
     so it exports independently as `carriage-belt-clamp.stl`.
  3. Logs a checklist of placeholder envelopes (EZBoard V2, PSU, 4 endstops,
     5 mm cross-beam overhang, rear panel) to finish after measuring physical donors.

Note: This script never deletes existing timelines or joints; it appends tagged
features prefixed with `[NecroClaw]`.
"""
import traceback


def run(context):
    import adsk.core
    import adsk.fusion

    ui = None
    try:
        app = adsk.core.Application.get()
        ui = app.userInterface
        design = adsk.fusion.Design.cast(app.activeProduct)
        if not design:
            ui.messageBox("Open cad/claw-machine.f3d first before running fusion_fixes.py.")
            return

        root = design.rootComponent
        report = []

        # 1. Heal claw cage: add continuous upper stiffening ring (r_in=2.35 cm, r_out=2.96 cm)
        cage_occ = None
        for occ in root.allOccurrences:
            if "claw cage" in occ.component.name.lower():
                cage_occ = occ
                break

        if cage_occ:
            comp = cage_occ.component
            if not any("[NecroClaw]" in f.name for f in comp.features.extrudeFeatures):
                bb = comp.boundingBox
                cx = 0.5 * (bb.minPoint.x + bb.maxPoint.x)
                cy = 0.5 * (bb.minPoint.y + bb.maxPoint.y)
                z_top = bb.maxPoint.z  # cm in Fusion API

                planes = comp.constructionPlanes
                p_in = planes.createInput()
                p_in.setByOffset(comp.xYConstructionPlane, adsk.core.ValueInput.createByReal(z_top))
                plane = planes.add(p_in)
                plane.name = "[NecroClaw] Cage Top Ring Plane"

                sk = comp.sketches.add(plane)
                sk.name = "[NecroClaw] Cage Bridge Ring"
                center = adsk.core.Point3D.create(cx, cy, 0)
                sk.sketchCurves.sketchCircles.addByCenterRadius(center, 2.96)
                sk.sketchCurves.sketchCircles.addByCenterRadius(center, 2.35)

                ring_prof = None
                for prof in sk.profiles:
                    if prof.profileLoops.count == 2:
                        ring_prof = prof
                        break

                if ring_prof:
                    exts = comp.features.extrudeFeatures
                    ext_in = exts.createInput(ring_prof, adsk.fusion.FeatureOperations.JoinFeatureOperation)
                    ext_in.setDistanceExtent(False, adsk.core.ValueInput.createByReal(-0.70))
                    ext = exts.add(ext_in)
                    ext.name = "[NecroClaw] Cage Monolithic Ring"
                    report.append("Added [NecroClaw] continuous bridge ring to claw cage (Z-7 mm, r=23.5..29.6 mm).")
                else:
                    report.append("WARNING: Could not find annular profile for claw cage ring.")
            else:
                report.append("Claw cage bridge ring already present (skipped).")
        else:
            report.append("WARNING: 'claw cage' component not found.")

        # 2. Separate carriage floating belt-clamp cap body for clean STL export
        carr_occ = None
        for occ in root.allOccurrences:
            if occ.component.name.lower().strip() == "print carriage":
                carr_occ = occ
                break
        if carr_occ and carr_occ.component.bRepBodies.count >= 2:
            bodies = sorted(
                list(carr_occ.component.bRepBodies),
                key=lambda b: b.volume,
                reverse=True,
            )
            bodies[0].name = "carriage-main"
            bodies[1].name = "carriage-belt-clamp"
            report.append("Tagged carriage bodies: 'carriage-main' and 'carriage-belt-clamp' (export separately!).")
        else:
            report.append("Carriage body check: already split or not found.")

        # 3. Hardware verification reminder checklist
        report.extend([
            "",
            "Manual donor-measurement checklist in Fusion 360:",
            " - Cut 4x 3.2 mm EZBoard V2 mounting holes in `board-tray` (check physical PCB revision).",
            " - Cut PSU side/bottom M4 mounting holes after verifying Ender 3 Pro PSU length with cover fitted.",
            " - Cut 2x M2.5/M3 holes at each of the 4 endstop switch envelopes (X, Y, Z, chute backup).",
            " - Add a 5.2 mm D-flat insert / brass grub-screw collar to `hoist-spool` matching donor motor shaft.",
            " - Align claw subassembly Y-axis to carriage hoist belt tangent (fix -6 mm Y offset from commit ebcd7bd).",
            " - Update window cutouts to 406 x 406 x 3 mm plain cast acrylic (left, right, front + rear cover).",
        ])
        ui.messageBox("\n".join(report), "NecroClaw Fusion 360 Sync")
    except Exception:
        if ui:
            ui.messageBox("Failed:\n{}".format(traceback.format_exc()))
