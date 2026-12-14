import { createEffect, onCleanup, onMount } from "solid-js";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { LoadCaseResult, PhysicsFrame, VariantEvaluation } from "../types";

export interface Viewport3DProps {
  evaluation: VariantEvaluation;
  doorAnglesDeg: Record<string, number>;
  doorSecondaryAnglesDeg: Record<string, number>;
  showRoof: boolean;
  showWalls: boolean;
  showMachine: boolean;
  showFeaOverlay: boolean;
  activeLoadCase?: LoadCaseResult;
  feaScale: number;
  hoseFrame?: PhysicsFrame;
  showHose: boolean;
  cameraPreset?: { id: string; seq: number };
}

/** Convert engineering mm (X right, Y rear, Z up) to Three.js metres (X right, Y up, Z front). */
function toThree(xyz: [number, number, number]): THREE.Vector3 {
  return new THREE.Vector3(xyz[0] / 1000, xyz[2] / 1000, -xyz[1] / 1000);
}

function utilToColor(u: number): number {
  const clamped = Math.max(0, Math.min(1, u * 2.5));
  if (clamped < 0.5) {
    // green -> yellow
    const t = clamped * 2;
    const r = Math.round(34 + t * (234 - 34));
    const g = Math.round(197 + t * (179 - 197));
    const b = Math.round(94 + t * (8 - 94));
    return (r << 16) | (g << 8) | b;
  }
  const t = (clamped - 0.5) * 2;
  const r = Math.round(234 + t * (239 - 234));
  const g = Math.round(179 + t * (68 - 179));
  const b = Math.round(8 + t * (68 - 8));
  return (r << 16) | (g << 8) | b;
}

export default function Viewport3D(props: Viewport3DProps) {
  let hostRef!: HTMLDivElement;
  let renderer: THREE.WebGLRenderer | undefined;
  let scene: THREE.Scene;
  let camera: THREE.PerspectiveCamera;
  let controls: OrbitControls;
  let rafId = 0;

  let modelGroup: THREE.Group;
  let feaGroup: THREE.Group;
  let hoseGroup: THREE.Group;
  const doorPivots = new Map<string, { primary: THREE.Group; secondary?: THREE.Group }>();
  const categoryGroups = new Map<string, THREE.Object3D[]>();

  function clearGroup(group: THREE.Group) {
    while (group.children.length > 0) {
      const child = group.children[0];
      group.remove(child);
      child.traverse((obj) => {
        if ((obj as THREE.Mesh).geometry) (obj as THREE.Mesh).geometry.dispose();
        const mat = (obj as THREE.Mesh).material;
        if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
        else if (mat) mat.dispose();
      });
    }
  }

  function buildGeometry(ev: VariantEvaluation) {
    clearGroup(modelGroup);
    doorPivots.clear();
    categoryGroups.clear();

    const design = ev.design;
    const dims = design.variant.dimensions;
    const cx = dims.width_mm / 2000;
    const cy = dims.height_mm / 2000;
    const cz = -dims.depth_mm / 2000;

    // Create pivot groups for each door
    const doorById = new Map(design.doors.map((d) => [d.id, d]));
    for (const d of design.doors) {
      const pPos = toThree(d.hinge_pivot_mm);
      const primary = new THREE.Group();
      primary.position.copy(pPos);
      modelGroup.add(primary);

      let secondary: THREE.Group | undefined;
      if (d.mechanism === "bifold-track") {
        secondary = new THREE.Group();
        // Secondary leaf pivots at the outer edge of primary leaf
        if (d.side === "left-rear") {
          secondary.position.set(0, 0, d.leaf_width_mm / 1000);
        } else {
          secondary.position.set(-d.leaf_width_mm / 1000, 0, 0);
        }
        primary.add(secondary);
      }
      doorPivots.set(d.id, { primary, secondary });
    }

    for (const vp of design.visual_parts) {
      const sx = vp.size_mm[0] / 1000;
      const sy = vp.size_mm[2] / 1000; // engineering Z -> Three Y
      const sz = vp.size_mm[1] / 1000; // engineering Y -> Three Z

      const geom =
        vp.shape === "cylinder"
          ? new THREE.CylinderGeometry(sx / 2, sx / 2, sy, 20)
          : new THREE.BoxGeometry(sx, sy, sz);

      const mat = new THREE.MeshStandardMaterial({
        color: new THREE.Color(vp.color),
        roughness: vp.category === "extrusion" ? 0.38 : vp.category === "glazing" ? 0.15 : 0.72,
        metalness: vp.category === "extrusion" ? 0.55 : 0.08,
        transparent: vp.opacity < 0.99,
        opacity: vp.opacity,
        depthWrite: vp.opacity >= 0.85,
      });

      const mesh = new THREE.Mesh(geom, mat);
      const worldPos = toThree(vp.center_mm);

      // Attach to door pivot if moving
      const matchDoor = vp.motion_group.match(/^(front-left|front-right|left-rear|back-right)-(a|b)$/);
      if (matchDoor) {
        const doorId = matchDoor[1];
        const leaf = matchDoor[2];
        const piv = doorPivots.get(doorId);
        const dSpec = doorById.get(doorId);
        if (piv && dSpec) {
          const pWorld = toThree(dSpec.hinge_pivot_mm);
          if (leaf === "b" && piv.secondary) {
            const secOrigin = pWorld.clone().add(piv.secondary.position);
            mesh.position.copy(worldPos.sub(secOrigin));
            piv.secondary.add(mesh);
          } else {
            mesh.position.copy(worldPos.sub(pWorld));
            piv.primary.add(mesh);
          }
        } else {
          mesh.position.copy(worldPos);
          modelGroup.add(mesh);
        }
      } else {
        mesh.position.copy(worldPos);
        modelGroup.add(mesh);
      }

      // Subtle wireframe edge on extrusions & panels for crisp CAD legibility
      if (vp.category === "extrusion" || vp.category === "glazing") {
        const edges = new THREE.EdgesGeometry(geom);
        const line = new THREE.LineSegments(
          edges,
          new THREE.LineBasicMaterial({
            color: vp.category === "glazing" ? 0x38bdf8 : 0x1e293b,
            transparent: true,
            opacity: vp.category === "glazing" ? 0.35 : 0.45,
          })
        );
        mesh.add(line);
      }

      // Register visibility groups
      const key =
        vp.motion_group === "roof-panels"
          ? "roof"
          : vp.assembly === "walls"
            ? "walls"
            : vp.category === "reference"
              ? "machine"
              : "core";
      const arr = categoryGroups.get(key) ?? [];
      arr.push(mesh);
      categoryGroups.set(key, arr);
    }

    // Center orbit target on enclosure center
    controls.target.set(cx, cy, cz);
    controls.update();
  }

  function updateVisibility() {
    for (const obj of categoryGroups.get("roof") ?? []) obj.visible = props.showRoof;
    for (const obj of categoryGroups.get("walls") ?? []) obj.visible = props.showWalls;
    for (const obj of categoryGroups.get("machine") ?? []) obj.visible = props.showMachine;
  }

  function updateDoors() {
    const design = props.evaluation.design;
    for (const d of design.doors) {
      const piv = doorPivots.get(d.id);
      if (!piv) continue;
      const deg = props.doorAnglesDeg[d.id] ?? 0;
      const rad = THREE.MathUtils.degToRad(deg);
      const pBase = toThree(d.hinge_pivot_mm);

      if (d.mechanism === "lift-off") {
        // Slide lift-off panel outward up to 350 mm when slider opens
        const frac = Math.min(1, deg / 100);
        const offset = frac * 0.35;
        if (d.side === "left-rear") {
          piv.primary.position.set(pBase.x - offset, pBase.y, pBase.z);
        } else {
          piv.primary.position.set(pBase.x, pBase.y, pBase.z - offset);
        }
        piv.primary.rotation.y = 0;
      } else if (d.mechanism === "bifold-track") {
        piv.primary.position.copy(pBase);
        // Primary swings outward; secondary counter-rotates so tip tracks along wall
        piv.primary.rotation.y = d.swing_sign * rad;
        if (piv.secondary) {
          const secDeg = props.doorSecondaryAnglesDeg[d.id] ?? -1.9 * deg;
          piv.secondary.rotation.y = d.swing_sign * THREE.MathUtils.degToRad(secDeg);
        }
      } else {
        piv.primary.position.copy(pBase);
        piv.primary.rotation.y = d.swing_sign * rad;
      }
    }
  }

  function updateFeaOverlay() {
    clearGroup(feaGroup);
    if (!props.showFeaOverlay || !props.activeLoadCase) return;

    const design = props.evaluation.design;
    const lc = props.activeLoadCase;
    const scale = props.feaScale;
    const nodeMap = new Map(design.nodes.map((n) => [n.id, n]));

    for (const bm of design.beams) {
      const ni = nodeMap.get(bm.node_i);
      const nj = nodeMap.get(bm.node_j);
      if (!ni || !nj) continue;

      const di = lc.node_displacements_mm[bm.node_i] ?? [0, 0, 0];
      const dj = lc.node_displacements_mm[bm.node_j] ?? [0, 0, 0];

      const pi = toThree([
        ni.xyz_mm[0] + di[0] * scale,
        ni.xyz_mm[1] + di[1] * scale,
        ni.xyz_mm[2] + di[2] * scale,
      ]);
      const pj = toThree([
        nj.xyz_mm[0] + dj[0] * scale,
        nj.xyz_mm[1] + dj[1] * scale,
        nj.xyz_mm[2] + dj[2] * scale,
      ]);

      const util = lc.beam_utilizations[bm.id] ?? 0;
      const color = utilToColor(util);
      const curve = new THREE.LineCurve3(pi, pj);
      const tube = new THREE.Mesh(
        new THREE.TubeGeometry(curve, 2, 0.014, 8, false),
        new THREE.MeshBasicMaterial({ color })
      );
      feaGroup.add(tube);
    }

    // Highlight displaced nodes as glowing spheres
    for (const n of design.nodes) {
      const d = lc.node_displacements_mm[n.id] ?? [0, 0, 0];
      const mag = Math.hypot(d[0], d[1], d[2]);
      if (mag < 0.02) continue;
      const pos = toThree([
        n.xyz_mm[0] + d[0] * scale,
        n.xyz_mm[1] + d[1] * scale,
        n.xyz_mm[2] + d[2] * scale,
      ]);
      const dot = new THREE.Mesh(
        new THREE.SphereGeometry(0.026, 12, 12),
        new THREE.MeshBasicMaterial({ color: mag > 3.0 ? 0xef4444 : 0x38bdf8 })
      );
      dot.position.copy(pos);
      feaGroup.add(dot);
    }
  }

  function updateHoseOverlay() {
    clearGroup(hoseGroup);
    if (!props.showHose) return;
    const frame = props.hoseFrame ?? props.evaluation.mujoco.hose_test.frames[0];
    if (!frame || frame.hose_points_mm.length < 2) return;

    const pts = frame.hose_points_mm.map((p) => toThree(p));
    const curve = new THREE.CatmullRomCurve3(pts);
    const snagged = props.evaluation.mujoco.hose_test.snagged_or_kinked;
    const tube = new THREE.Mesh(
      new THREE.TubeGeometry(curve, 28, 0.022, 10, false),
      new THREE.MeshStandardMaterial({
        color: snagged ? 0xf97316 : 0x38bdf8,
        roughness: 0.4,
        metalness: 0.15,
      })
    );
    hoseGroup.add(tube);

    // Sweepy CNC router carriage marker
    const [gx, gy] = frame.gantry_xy_mm;
    const obsZ = props.evaluation.design.hose.obstacle_top_z_mm;
    const bootMesh = new THREE.Mesh(
      new THREE.CylinderGeometry(0.06, 0.06, 0.14, 18),
      new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.35 })
    );
    bootMesh.position.copy(toThree([gx, gy, obsZ - 40]));
    hoseGroup.add(bootMesh);
  }

  function applyCameraPreset(presetId: string) {
    const dims = props.evaluation.design.variant.dimensions;
    const cx = dims.width_mm / 2000;
    const cy = dims.height_mm / 2000;
    const cz = -dims.depth_mm / 2000;
    controls.target.set(cx, cy, cz);
    if (presetId === "front") {
      camera.position.set(cx, cy + 0.1, 2.65);
    } else if (presetId === "left") {
      camera.position.set(-2.5, cy + 0.25, cz);
    } else if (presetId === "top") {
      camera.position.set(cx, 3.8, cz + 0.01);
    } else {
      camera.position.set(cx - 2.0, cy + 1.45, 2.25);
    }
    controls.update();
  }

  onMount(() => {
    scene = new THREE.Scene();
    scene.background = null;

    const w = hostRef.clientWidth || 800;
    const h = hostRef.clientHeight || 560;
    camera = new THREE.PerspectiveCamera(42, w / h, 0.05, 40);
    camera.position.set(-1.1, 1.9, 2.3);

    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(w, h);
    hostRef.appendChild(renderer.domElement);

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.07;

    // Studio lights
    scene.add(new THREE.AmbientLight(0xdbeafe, 0.72));
    const key = new THREE.DirectionalLight(0xffffff, 1.05);
    key.position.set(3.5, 5.5, 4.0);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0x93c5fd, 0.45);
    fill.position.set(-3.5, 2.5, -3.0);
    scene.add(fill);

    // Workshop tabletop grid at Z = 0
    const grid = new THREE.GridHelper(4.4, 22, 0x334155, 0x1e293b);
    grid.position.set(0.84, -0.02, -0.82);
    scene.add(grid);

    modelGroup = new THREE.Group();
    feaGroup = new THREE.Group();
    hoseGroup = new THREE.Group();
    scene.add(modelGroup, feaGroup, hoseGroup);

    buildGeometry(props.evaluation);
    updateVisibility();
    updateDoors();
    updateFeaOverlay();
    updateHoseOverlay();
    applyCameraPreset("iso");

    const ro = new ResizeObserver(() => {
      if (!renderer || !hostRef) return;
      const nw = hostRef.clientWidth || 800;
      const nh = hostRef.clientHeight || 560;
      camera.aspect = nw / nh;
      camera.updateProjectionMatrix();
      renderer.setSize(nw, nh);
    });
    ro.observe(hostRef);

    const animate = () => {
      rafId = requestAnimationFrame(animate);
      controls.update();
      renderer?.render(scene, camera);
    };
    animate();

    onCleanup(() => {
      cancelAnimationFrame(rafId);
      ro.disconnect();
      controls.dispose();
      renderer?.dispose();
      renderer?.domElement.remove();
    });
  });

  createEffect(() => {
    const ev = props.evaluation;
    if (modelGroup) {
      buildGeometry(ev);
      updateVisibility();
      updateDoors();
      updateFeaOverlay();
      updateHoseOverlay();
    }
  });

  createEffect(() => {
    void props.showRoof;
    void props.showWalls;
    void props.showMachine;
    if (modelGroup) updateVisibility();
  });

  createEffect(() => {
    void props.doorAnglesDeg;
    void props.doorSecondaryAnglesDeg;
    if (modelGroup) updateDoors();
  });

  createEffect(() => {
    void props.showFeaOverlay;
    void props.activeLoadCase;
    void props.feaScale;
    if (feaGroup) updateFeaOverlay();
  });

  createEffect(() => {
    void props.showHose;
    void props.hoseFrame;
    if (hoseGroup) updateHoseOverlay();
  });

  createEffect(() => {
    if (props.cameraPreset && controls) {
      applyCameraPreset(props.cameraPreset.id);
    }
  });

  return <div ref={hostRef} class="viewport-canvas-host" />;
}
