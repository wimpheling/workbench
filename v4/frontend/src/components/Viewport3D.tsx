import { createEffect, onCleanup, onMount } from "solid-js";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type {
  LoadCaseResult,
  ModalMode,
  PhysicsFrame,
  VariantEvaluation,
  VisualPart,
} from "../types";

export interface Viewport3DProps {
  evaluation: VariantEvaluation;
  doorAnglesDeg: Record<string, number>;
  doorSecondaryAnglesDeg: Record<string, number>;
  showRoof: boolean;
  showWalls: boolean;
  showHardware: boolean;
  showMachine: boolean;
  showFeaOverlay: boolean;
  activeLoadCase?: LoadCaseResult;
  feaScale: number;
  activeModalMode?: ModalMode | null;
  modalPhase: number;
  explodeFactor: number;
  stabilityTiltDeg: number;
  hoseFrame?: PhysicsFrame;
  showHose: boolean;
  cameraPreset?: { id: string; seq: number };
  selectedPartId?: string | null;
  onSelectPart?: (part: VisualPart | null) => void;
  assemblyStep?: number | null;
  stepDropIn?: number;
  dimPreviousSteps?: boolean;
  highlightedPartIds?: string[];
}

/** Convert engineering mm (X right, Y rear, Z up) to Three.js metres (X right, Y up, Z front). */
function toThree(xyz: [number, number, number]): THREE.Vector3 {
  return new THREE.Vector3(xyz[0] / 1000, xyz[2] / 1000, -xyz[1] / 1000);
}

/** Convert engineering XYZ Euler degrees (applied Rx -> Ry -> Rz) to a Three.js Quaternion. */
function engRotToQuat(deg: [number, number, number]): THREE.Quaternion {
  const rx = THREE.MathUtils.degToRad(deg[0]);
  const ry = THREE.MathUtils.degToRad(deg[1]);
  const rz = THREE.MathUtils.degToRad(deg[2]);
  const qx = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), rx);
  const qy = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, -1), ry);
  const qz = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), rz);
  return qz.multiply(qy).multiply(qx);
}

interface StepMeshEntry {
  geometry: THREE.BufferGeometry;
  sizeMm: [number, number, number];
  sourceStep: string;
  kind?: string;
}

const stepMeshCache = new Map<string, StepMeshEntry>();
let stepLoadPromise: Promise<void> | null = null;

function ensureStepMeshesLoaded(): Promise<void> {
  if (stepLoadPromise) return stepLoadPromise;
  stepLoadPromise = (async () => {
    try {
      const res = await fetch("/meshes/manifest.json");
      if (!res.ok) return;
      const manifest = (await res.json()) as Record<
        string,
        { file: string; source_step: string; kind?: string; size_mm: [number, number, number] }
      >;
      await Promise.all(
        Object.entries(manifest).map(async ([meshId, info]) => {
          const r = await fetch(`/meshes/${info.file}`);
          if (!r.ok) return;
          const buf = await r.arrayBuffer();
          const hdr = new Uint32Array(buf, 0, 2);
          const nVerts = hdr[0];
          const nIdx = hdr[1];
          const pos = new Float32Array(buf, 8, nVerts * 3);
          const idx = new Uint32Array(buf, 8 + nVerts * 12, nIdx);
          const geom = new THREE.BufferGeometry();
          geom.setAttribute("position", new THREE.BufferAttribute(pos, 3));
          geom.setIndex(new THREE.BufferAttribute(idx, 1));
          geom.computeVertexNormals();
          stepMeshCache.set(meshId, {
            geometry: geom,
            sizeMm: info.size_mm,
            sourceStep: info.source_step,
            kind: info.kind,
          });
        })
      );
    } catch {
      // Fall back gracefully to parametric boxes if offline or in unit tests
    }
  })();
  return stepLoadPromise;
}

function utilToColor(u: number): number {
  const clamped = Math.max(0, Math.min(1, u * 2.5));
  if (clamped < 0.5) {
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

/** Hermite cubic interpolation in engineering mm using nodal displacements & small rotations. */
function hermiteBeamPoints(
  pi: [number, number, number],
  pj: [number, number, number],
  di: [number, number, number],
  dj: [number, number, number],
  ri: [number, number, number],
  rj: [number, number, number],
  scale: number,
  steps = 8
): THREE.Vector3[] {
  const dx = pj[0] - pi[0];
  const dy = pj[1] - pi[1];
  const dz = pj[2] - pi[2];
  const L = Math.hypot(dx, dy, dz) || 1;
  const ex = [dx / L, dy / L, dz / L];

  // Cross product r x ex gives transverse slope du/ds (scaled by `scale`)
  const slope = (r: [number, number, number]): [number, number, number] => [
    (r[1] * ex[2] - r[2] * ex[1]) * scale,
    (r[2] * ex[0] - r[0] * ex[2]) * scale,
    (r[0] * ex[1] - r[1] * ex[0]) * scale,
  ];
  const si = slope(ri);
  const sj = slope(rj);

  const pts: THREE.Vector3[] = [];
  for (let k = 0; k <= steps; k++) {
    const s = k / steps;
    const h00 = 2 * s ** 3 - 3 * s ** 2 + 1;
    const h10 = s ** 3 - 2 * s ** 2 + s;
    const h01 = -2 * s ** 3 + 3 * s ** 2;
    const h11 = s ** 3 - s ** 2;

    const x =
      pi[0] + dx * s + h00 * di[0] * scale + h10 * L * si[0] + h01 * dj[0] * scale + h11 * L * sj[0];
    const y =
      pi[1] + dy * s + h00 * di[1] * scale + h10 * L * si[1] + h01 * dj[1] * scale + h11 * L * sj[1];
    const z =
      pi[2] + dz * s + h00 * di[2] * scale + h10 * L * si[2] + h01 * dj[2] * scale + h11 * L * sj[2];
    pts.push(toThree([x, y, z]));
  }
  return pts;
}

interface MeshEntry {
  mesh: THREE.Mesh;
  part: VisualPart;
  categoryKey: string;
  baseLocalPos: THREE.Vector3;
  baseColor: THREE.Color;
  edgeLine?: THREE.LineSegments;
  baseEdgeOpacity: number;
}

const DIM_SLATE_COLOR = new THREE.Color(0x475569);

/** Compute a purposeful engineering drop-in vector (mm) for Assembly Studio step animations. */
function getAssemblyDropDir(
  part: VisualPart,
  dims: { width_mm: number; depth_mm: number; height_mm: number }
): [number, number, number] {
  const [ex, ey, ez] = part.explode_dir;
  const mag = Math.hypot(ex, ey, ez);

  // Bottom brackets & lower gussets should drop in from above the tabletop (+Z), not through the table
  if (
    part.id.startsWith("hw-bot-corner-") ||
    (part.id.startsWith("hw-cjp-") && part.id.endsWith("-b"))
  ) {
    return [ex * 1.4, ey * 1.4, Math.abs(ez) * 1.8 + 80];
  }
  if (
    (part.id.startsWith("hw-post-") || part.id.startsWith("hw-midpost-")) &&
    part.id.endsWith("-b")
  ) {
    const cx = dims.width_mm / 2;
    const cy = dims.depth_mm / 2;
    const dx = part.center_mm[0] - cx;
    const dy = part.center_mm[1] - cy;
    const r = Math.hypot(dx, dy) || 1;
    return [(dx / r) * 110, (dy / r) * 110, 85];
  }

  if (mag > 1) {
    const scale = mag < 110 ? 110 / mag : 1.0;
    return [ex * scale, ey * scale, ez * scale];
  }

  // Fallback drop-in vectors for parts whose explode_dir is [0, 0, 0]
  if (part.id === "rail-front-bot") return [0, -170, 55];
  if (part.id === "rail-back-bot") return [0, 170, 55];
  if (part.id === "rail-left-bot") return [-170, 0, 55];
  if (part.id === "rail-right-bot") return [170, 0, 55];
  if (part.id.startsWith("post-")) return [0, 0, 260];
  if (part.id.startsWith("rail-") && part.id.endsWith("-top")) return [0, 0, 340];
  if (part.category === "reference" || part.id.startsWith("ref-")) return [0, -240, 120];

  const step = part.assembly_step ?? 1;
  if (step === 2 || step === 6) return [0, 0, 240];
  const dx = part.center_mm[0] - dims.width_mm / 2;
  const dy = part.center_mm[1] - dims.depth_mm / 2;
  const r = Math.hypot(dx, dy) || 1;
  return [(dx / r) * 180, (dy / r) * 180, 60];
}

export default function Viewport3D(props: Viewport3DProps) {
  let hostRef!: HTMLDivElement;
  let renderer: THREE.WebGLRenderer | undefined;
  let scene: THREE.Scene;
  let camera: THREE.PerspectiveCamera;
  let controls: OrbitControls;
  let rafId = 0;

  let rootEnclosure: THREE.Group;
  let modelGroup: THREE.Group;
  let feaGroup: THREE.Group;
  let hoseGroup: THREE.Group;
  const doorPivots = new Map<string, { primary: THREE.Group; secondary?: THREE.Group }>();
  const categoryGroups = new Map<string, THREE.Object3D[]>();
  const pickableMeshes: THREE.Mesh[] = [];
  const meshEntries: MeshEntry[] = [];
  let camTransition: {
    startPos: THREE.Vector3;
    endPos: THREE.Vector3;
    startTarget: THREE.Vector3;
    endTarget: THREE.Vector3;
    startTime: number;
    durationMs: number;
  } | null = null;

  function clearGroup(group: THREE.Group) {
    while (group.children.length > 0) {
      const child = group.children[0];
      group.remove(child);
      child.traverse((obj) => {
        if ((obj as THREE.Mesh).geometry && !obj.userData.sharedGeom) {
          (obj as THREE.Mesh).geometry.dispose();
        }
        const mat = (obj as THREE.Mesh).material;
        if (Array.isArray(mat)) mat.forEach((m) => m.dispose());
        else if (mat) mat.dispose();
      });
    }
  }

  function buildGeometry(ev: VariantEvaluation, resetTarget = true) {
    clearGroup(modelGroup);
    doorPivots.clear();
    categoryGroups.clear();
    pickableMeshes.length = 0;
    meshEntries.length = 0;

    const design = ev.design;
    const dims = design.variant.dimensions;
    const cx = dims.width_mm / 2000;
    const cy = dims.height_mm / 2000;
    const cz = -dims.depth_mm / 2000;

    const doorById = new Map(design.doors.map((d) => [d.id, d]));
    for (const d of design.doors) {
      const pPos = toThree(d.hinge_pivot_mm);
      const primary = new THREE.Group();
      primary.position.copy(pPos);
      modelGroup.add(primary);

      let secondary: THREE.Group | undefined;
      if (d.mechanism === "bifold-track") {
        secondary = new THREE.Group();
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
      const sy = vp.size_mm[2] / 1000;
      const sz = vp.size_mm[1] / 1000;

      const lookupId =
        vp.step_mesh_id ?? (vp.category === "extrusion" && vp.catalog_id ? vp.catalog_id : null);
      const stepEntry = lookupId ? stepMeshCache.get(lookupId) : undefined;
      const geom = stepEntry
        ? stepEntry.geometry
        : vp.shape === "cylinder"
          ? new THREE.CylinderGeometry(sx / 2, sx / 2, sy, 20)
          : new THREE.BoxGeometry(sx, sy, sz);

      const baseColor = new THREE.Color(vp.color);
      const mat = new THREE.MeshStandardMaterial({
        color: baseColor.clone(),
        roughness:
          stepEntry?.kind === "extrusion"
            ? 0.30
            : stepEntry?.kind === "printed"
              ? 0.56
              : stepEntry?.kind === "cnc"
                ? vp.category === "airflow"
                  ? 0.72
                  : 0.32
                : stepEntry
                  ? 0.34
                  : vp.category === "extrusion"
                    ? 0.36
                    : vp.category === "glazing"
                      ? 0.14
                      : 0.68,
        metalness:
          stepEntry?.kind === "extrusion"
            ? 0.68
            : stepEntry?.kind === "printed"
              ? 0.06
              : stepEntry?.kind === "cnc"
                ? vp.category === "airflow"
                  ? 0.05
                  : 0.65
                : stepEntry
                  ? 0.62
                  : vp.category === "extrusion"
                    ? 0.56
                    : vp.category === "hardware"
                      ? 0.45
                      : 0.08,
        transparent: vp.opacity < 0.99,
        opacity: vp.opacity,
        depthWrite: vp.opacity >= 0.85,
      });

      const mesh = new THREE.Mesh(geom, mat);
      mesh.userData.part = vp;
      if (stepEntry) {
        mesh.userData.sharedGeom = true;
        if (stepEntry.kind === "extrusion") {
          // Canonical extrusion mesh: unit 1.0 m along eng X, narrow width along eng Y, tall height along eng Z
          const [ex, ey, ez] = vp.size_mm;
          let lenM: number;
          let rot: [number, number, number];
          if (ex >= ey && ex >= ez) {
            lenM = ex / 1000;
            rot = ez >= ey ? [0, 0, 0] : [90, 0, 0];
          } else if (ey >= ex && ey >= ez) {
            lenM = ey / 1000;
            rot = ez >= ex ? [0, 0, 90] : [90, 0, 90];
          } else {
            lenM = ez / 1000;
            rot = ex >= ey ? [0, -90, 0] : [0, -90, 90];
          }
          mesh.scale.set(lenM, 1, 1);
          mesh.quaternion.copy(engRotToQuat(rot));
        } else {
          // Preserve authentic vendor STEP proportions
          if (lookupId?.startsWith("GN237")) {
            mesh.scale.setScalar(1.65);
          } else if (lookupId === "CBR3030" && Math.max(...vp.size_mm) >= 38) {
            mesh.scale.setScalar(1.22);
          } else if (lookupId === "GN115") {
            mesh.scale.setScalar(0.68);
          } else if (lookupId === "GN753") {
            mesh.scale.setScalar(1.25);
          }
          if (vp.rotation_deg && (vp.rotation_deg[0] || vp.rotation_deg[1] || vp.rotation_deg[2])) {
            mesh.quaternion.copy(engRotToQuat(vp.rotation_deg));
          }
        }
      }
      const worldPos = toThree(vp.center_mm);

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

      let edgeLine: THREE.LineSegments | undefined;
      const baseEdgeOpacity = vp.category === "glazing" ? 0.35 : 0.42;
      if (!stepEntry && (vp.category === "extrusion" || vp.category === "glazing" || vp.category === "hardware")) {
        const edges = new THREE.EdgesGeometry(geom);
        edgeLine = new THREE.LineSegments(
          edges,
          new THREE.LineBasicMaterial({
            color: vp.category === "glazing" ? 0x38bdf8 : 0x1e293b,
            transparent: true,
            opacity: baseEdgeOpacity,
          })
        );
        mesh.add(edgeLine);
      }

      const key =
        vp.motion_group === "roof-panels"
          ? "roof"
          : vp.assembly === "walls" && vp.category === "panel"
            ? "walls"
            : vp.category === "hardware" || vp.category === "printed" || vp.category === "airflow" || vp.category === "electrical"
              ? "hardware"
              : vp.category === "reference"
                ? "machine"
                : "core";

      if (vp.category !== "reference") {
        pickableMeshes.push(mesh);
      }
      meshEntries.push({
        mesh,
        part: vp,
        categoryKey: key,
        baseLocalPos: mesh.position.clone(),
        baseColor,
        edgeLine,
        baseEdgeOpacity,
      });

      const arr = categoryGroups.get(key) ?? [];
      arr.push(mesh);
      categoryGroups.set(key, arr);
    }

    if (resetTarget) {
      controls.target.set(cx, cy, cz);
      controls.update();
    }
  }

  function isCategoryVisible(key: string): boolean {
    if (key === "roof") return props.showRoof;
    if (key === "walls") return props.showWalls;
    if (key === "hardware") return props.showHardware;
    if (key === "machine") return props.showMachine;
    return true;
  }

  function updateVisibility() {
    const activeStep = props.assemblyStep;
    if (activeStep == null) {
      for (const entry of meshEntries) {
        entry.mesh.visible = isCategoryVisible(entry.categoryKey);
      }
      return;
    }
    for (const entry of meshEntries) {
      const catVis = isCategoryVisible(entry.categoryKey);
      if (entry.part.category === "reference") {
        entry.mesh.visible = catVis && activeStep === 7;
      } else {
        const partStep = entry.part.assembly_step ?? 1;
        entry.mesh.visible = catVis && partStep <= activeStep;
      }
    }
  }

  function updateExplodeAndSelection() {
    const activeStep = props.assemblyStep;
    const selId = props.selectedPartId;

    if (activeStep == null) {
      const f = props.explodeFactor;
      for (const entry of meshEntries) {
        const [ex, ey, ez] = entry.part.explode_dir;
        const off = toThree([ex * f, ey * f, ez * f]);
        entry.mesh.position.copy(entry.baseLocalPos).add(off);

        const mat = entry.mesh.material as THREE.MeshStandardMaterial;
        const wantTrans = entry.part.opacity < 0.99;
        if (mat.transparent !== wantTrans) {
          mat.transparent = wantTrans;
          mat.needsUpdate = true;
        }
        mat.color.copy(entry.baseColor);
        mat.opacity = entry.part.opacity;
        mat.depthWrite = entry.part.opacity >= 0.85;
        if (entry.edgeLine) {
          (entry.edgeLine.material as THREE.LineBasicMaterial).opacity = entry.baseEdgeOpacity;
        }
        if (selId && entry.part.id === selId) {
          mat.emissive.setHex(0x38bdf8);
          mat.emissiveIntensity = 0.55;
        } else {
          mat.emissive.setHex(0x000000);
          mat.emissiveIntensity = 0;
        }
      }
      return;
    }

    const dropIn = props.stepDropIn ?? 0;
    const dimPrev = props.dimPreviousSteps ?? true;
    const highlightSet = new Set(props.highlightedPartIds ?? []);
    const dims = props.evaluation.design.variant.dimensions;

    for (const entry of meshEntries) {
      const partStep = entry.part.assembly_step ?? 1;
      const isCurrentStep = partStep === activeStep;
      const isPrevStep = partStep < activeStep;
      const isSelected = Boolean(selId && entry.part.id === selId);
      const isGroupHighlighted = highlightSet.has(entry.part.id);

      if (isCurrentStep && dropIn > 0.001) {
        const [dx, dy, dz] = getAssemblyDropDir(entry.part, dims);
        const off = toThree([dx * dropIn, dy * dropIn, dz * dropIn]);
        entry.mesh.position.copy(entry.baseLocalPos).add(off);
      } else {
        entry.mesh.position.copy(entry.baseLocalPos);
      }

      const mat = entry.mesh.material as THREE.MeshStandardMaterial;
      if (isPrevStep && dimPrev && !isSelected && !isGroupHighlighted) {
        if (!mat.transparent) {
          mat.transparent = true;
          mat.needsUpdate = true;
        }
        mat.color.copy(entry.baseColor).lerp(DIM_SLATE_COLOR, activeStep === 7 ? 0.25 : 0.58);
        mat.opacity =
          entry.part.category === "glazing"
            ? Math.min(entry.part.opacity, activeStep === 7 ? 0.26 : 0.14)
            : activeStep === 7
              ? 0.52
              : 0.28;
        mat.depthWrite = false;
        mat.emissive.setHex(0x000000);
        mat.emissiveIntensity = 0;
        if (entry.edgeLine) {
          (entry.edgeLine.material as THREE.LineBasicMaterial).opacity = 0.1;
        }
      } else {
        const wantTrans = entry.part.opacity < 0.99;
        if (mat.transparent !== wantTrans) {
          mat.transparent = wantTrans;
          mat.needsUpdate = true;
        }
        mat.color.copy(entry.baseColor);
        mat.opacity = entry.part.opacity;
        mat.depthWrite = entry.part.opacity >= 0.85;
        if (entry.edgeLine) {
          (entry.edgeLine.material as THREE.LineBasicMaterial).opacity = entry.baseEdgeOpacity;
        }
        if (isSelected) {
          mat.emissive.setHex(0x38bdf8);
          mat.emissiveIntensity = 0.6;
        } else if (isGroupHighlighted) {
          mat.emissive.setHex(0xf59e0b);
          mat.emissiveIntensity = 0.45;
        } else if (isCurrentStep) {
          mat.emissive.setHex(0x38bdf8);
          mat.emissiveIntensity = 0.14;
        } else {
          mat.emissive.setHex(0x000000);
          mat.emissiveIntensity = 0;
        }
      }
    }
  }

  function updateDoors() {
    const design = props.evaluation.design;
    for (const d of design.doors) {
      const piv = doorPivots.get(d.id);
      if (!piv) continue;
      const deg = props.doorAnglesDeg[d.id] ?? 0;
      const rad = THREE.MathUtils.degToRad(deg);
      const pBase = toThree(d.hinge_pivot_mm);

      if (d.mechanism === "lift-off-framed" || d.mechanism === "lift-off-vhb") {
        const frac = Math.min(1, deg / 100);
        const offset = frac * 0.36;
        const liftUp = Math.min(1, frac * 2.5) * 0.03; // clears bottom U-channel ledge
        if (d.side === "left-rear") {
          piv.primary.position.set(pBase.x - offset, pBase.y + liftUp, pBase.z);
        } else {
          piv.primary.position.set(pBase.x, pBase.y + liftUp, pBase.z - offset);
        }
        piv.primary.rotation.y = 0;
      } else if (d.mechanism === "sliding-exterior") {
        const frac = Math.min(1, deg / 100);
        const travel = (d.leaf_width_mm / 1000) * 0.96 * frac;
        if (d.side === "left-rear") {
          // Slide forward (-Y engineering = +Z Three.js) cleanly over wall-left-front
          piv.primary.position.set(pBase.x, pBase.y, pBase.z + travel);
        } else {
          // Slide left (-X) cleanly over wall-back-left
          piv.primary.position.set(pBase.x - travel, pBase.y, pBase.z);
        }
        piv.primary.rotation.y = 0;
      } else if (d.mechanism === "bifold-track") {
        piv.primary.position.copy(pBase);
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
    const design = props.evaluation.design;
    const nodeMap = new Map(design.nodes.map((n) => [n.id, n]));

    // Modal vibration shape takes priority when active
    if (props.activeModalMode) {
      const mode = props.activeModalMode;
      const ampMm = 65.0 * Math.sin(props.modalPhase);
      for (const bm of design.beams) {
        const ni = nodeMap.get(bm.node_i);
        const nj = nodeMap.get(bm.node_j);
        if (!ni || !nj) continue;
        const mi = mode.node_mode_shape[bm.node_i] ?? [0, 0, 0];
        const mj = mode.node_mode_shape[bm.node_j] ?? [0, 0, 0];
        const pi = toThree([
          ni.xyz_mm[0] + mi[0] * ampMm,
          ni.xyz_mm[1] + mi[1] * ampMm,
          ni.xyz_mm[2] + mi[2] * ampMm,
        ]);
        const pj = toThree([
          nj.xyz_mm[0] + mj[0] * ampMm,
          nj.xyz_mm[1] + mj[1] * ampMm,
          nj.xyz_mm[2] + mj[2] * ampMm,
        ]);
        const curve = new THREE.LineCurve3(pi, pj);
        const tube = new THREE.Mesh(
          new THREE.TubeGeometry(curve, 2, 0.015, 8, false),
          new THREE.MeshBasicMaterial({ color: 0xa855f7 })
        );
        feaGroup.add(tube);
      }
      return;
    }

    if (!props.showFeaOverlay || !props.activeLoadCase) return;
    const lc = props.activeLoadCase;
    const scale = props.feaScale;

    for (const bm of design.beams) {
      const ni = nodeMap.get(bm.node_i);
      const nj = nodeMap.get(bm.node_j);
      if (!ni || !nj) continue;

      const di = lc.node_displacements_mm[bm.node_i] ?? [0, 0, 0];
      const dj = lc.node_displacements_mm[bm.node_j] ?? [0, 0, 0];
      const ri = lc.node_rotations_rad?.[bm.node_i] ?? [0, 0, 0];
      const rj = lc.node_rotations_rad?.[bm.node_j] ?? [0, 0, 0];

      const pts = hermiteBeamPoints(ni.xyz_mm, nj.xyz_mm, di, dj, ri, rj, scale, 8);
      const curve = new THREE.CatmullRomCurve3(pts);
      const util = lc.beam_utilizations[bm.id] ?? 0;
      const color = utilToColor(util);
      const tube = new THREE.Mesh(
        new THREE.TubeGeometry(curve, 12, 0.014, 8, false),
        new THREE.MeshBasicMaterial({ color })
      );
      feaGroup.add(tube);
    }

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
    if (props.assemblyStep != null && props.assemblyStep < 6) return;
    const frame = props.hoseFrame ?? props.evaluation.mujoco.hose_test.frames[0];
    if (!frame || frame.hose_points_mm.length < 2) return;

    const hoseSpec = props.evaluation.design.hose;
    const dims = props.evaluation.design.variant.dimensions;
    const snagged = props.evaluation.mujoco.hose_test.snagged_or_kinked;
    const hoseMat = new THREE.MeshStandardMaterial({
      color: snagged ? 0xf97316 : 0x38bdf8,
      roughness: 0.4,
      metalness: 0.15,
    });
    const armMat = new THREE.MeshStandardMaterial({
      color: 0xe2e8f0,
      roughness: 0.3,
      metalness: 0.72,
    });
    const jointMat = new THREE.MeshStandardMaterial({
      color: 0xf59e0b,
      roughness: 0.35,
      metalness: 0.55,
    });

    const [gx, gy] = frame.gantry_xy_mm;
    const obsZ = hoseSpec.obstacle_top_z_mm;
    const bootSocketMm: [number, number, number] = [gx, gy, obsZ + 30];

    if (hoseSpec.system === "overhead-boom" && frame.hose_points_mm.length >= 3) {
      // Beam-mounted constant-length 2-link articulated folding boom arm
      // Swivel hub bolts directly under the roof beam steel turntable plate (boom_pivot_xy_mm);
      // roof hose bulkhead sits cleanly beside the beam in the open roof bay (roof_entry_xy_mm).
      const ex = hoseSpec.roof_entry_xy_mm[0];
      const ey = hoseSpec.roof_entry_xy_mm[1];
      const px = hoseSpec.boom_pivot_xy_mm?.[0] ?? ex;
      const py = hoseSpec.boom_pivot_xy_mm?.[1] ?? ey;
      const L = hoseSpec.boom_link_length_mm ?? 460.0;
      const roofZ = hoseSpec.roof_underside_z_mm;
      const tipRaw = frame.hose_points_mm[1];
      const tx = tipRaw[0];
      const ty = tipRaw[1];
      const hoseZ = tipRaw[2];
      const armZ = hoseZ + 28; // rigid boom arm rides cleanly 28 mm above the clipped hose

      const dx = tx - px;
      const dy = ty - py;
      const d = Math.max(1.0, Math.hypot(dx, dy));
      const dClamp = Math.min(d, 2 * L - 4.0);
      const a = dClamp / 2.0;
      const h = Math.sqrt(Math.max(0.0, L * L - a * a));
      const ux = dx / d;
      const uy = dy / d;
      const elx = (px + tx) / 2.0 - uy * h;
      const ely = (py + ty) / 2.0 + ux * h;

      const hubPos = toThree([px, py, armZ]);
      const elbowArmPos = toThree([elx, ely, armZ]);
      const tipArmPos = toThree([tx, ty, armZ]);
      const elbowHosePos = toThree([elx, ely, hoseZ]);
      const tipHosePos = toThree([tx, ty, hoseZ]);

      // 1. Kingpin swivel shaft connecting steel turntable plate under 60x60 roof beam -> upper boom arm
      const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.032, 0.042, 16), jointMat);
      hub.position.copy(toThree([px, py, (roofZ - 17 + armZ) / 2]));
      hoseGroup.add(hub);

      // 2. Rigid constant-length Upper Arm (L) & Forearm (L) — stacked 20x20 alum square tubes
      for (const [pA, pB] of [
        [hubPos, elbowArmPos],
        [elbowArmPos, tipArmPos],
      ] as [THREE.Vector3, THREE.Vector3][]) {
        if (pA.distanceTo(pB) > 0.01) {
          const bar = new THREE.Mesh(
            new THREE.TubeGeometry(new THREE.LineCurve3(pA, pB), 2, 0.014, 8, false),
            armMat
          );
          hoseGroup.add(bar);
        }
      }

      // 3. Real ISO 608 / SKF 608-2RS STEP elbow bearing + elbow hose ring + yellow tip saddle clamp
      const iso608 = stepMeshCache.get("ISO608");
      const elbowJoint = iso608
        ? new THREE.Mesh(iso608.geometry, new THREE.MeshStandardMaterial({ color: 0xe2e8f0, roughness: 0.25, metalness: 0.85 }))
        : new THREE.Mesh(new THREE.CylinderGeometry(0.026, 0.026, 0.048, 14), jointMat);
      if (iso608) {
        elbowJoint.userData.sharedGeom = true;
        elbowJoint.scale.setScalar(1.5);
      }
      elbowJoint.position.copy(elbowArmPos);
      hoseGroup.add(elbowJoint);

      const elbowRing = new THREE.Mesh(new THREE.TorusGeometry(0.026, 0.006, 8, 16), jointMat);
      elbowRing.position.copy(elbowHosePos);
      hoseGroup.add(elbowRing);

      const tipSaddle = new THREE.Mesh(new THREE.CylinderGeometry(0.032, 0.032, 0.046, 16), jointMat);
      tipSaddle.position.copy(tipHosePos);
      hoseGroup.add(tipSaddle);

      // 4. Overhead hose run: roof bulkhead (open bay beside beam) -> swivel guide -> clipped along 2-link arm -> tip saddle
      const boomHosePts = [
        toThree([ex, ey, roofZ + 40]),
        toThree([ex, ey, hoseZ + 8]),
        toThree([px, py, hoseZ]),
        toThree([(px + elx) / 2, (py + ely) / 2, hoseZ]),
        elbowHosePos,
        toThree([(elx + tx) / 2, (ely + ty) / 2, hoseZ]),
        tipHosePos,
      ];
      const boomCurve = new THREE.CatmullRomCurve3(boomHosePts, false, "centripetal", 0.25);
      hoseGroup.add(new THREE.Mesh(new THREE.TubeGeometry(boomCurve, 32, 0.021, 10, false), hoseMat));

      // 5. Flexible MuJoCo vertical drop from yellow tip saddle -> yellow dust boot collar
      const dropPts = frame.hose_points_mm.slice(1).map((p) => toThree(p));
      dropPts[dropPts.length - 1] = toThree(bootSocketMm);
      const dropCurve = new THREE.CatmullRomCurve3(dropPts, false, "centripetal", 0.5);
      hoseGroup.add(new THREE.Mesh(new THREE.TubeGeometry(dropCurve, 24, 0.021, 10, false), hoseMat));
    } else if (hoseSpec.system === "xy-trolley" && frame.hose_points_mm.length >= 3) {
      const tipRaw = frame.hose_points_mm[1];
      const tipHosePos = toThree(tipRaw);
      const bridgeZ = tipRaw[2] + 34;

      // Moving transverse X-bridge gliding along the twin Y-rails at live Y = tipRaw[1]
      const bridge = new THREE.Mesh(
        new THREE.BoxGeometry((dims.width_mm - 260) / 1000, 0.024, 0.024),
        armMat
      );
      bridge.position.copy(toThree([dims.width_mm / 2, tipRaw[1], bridgeZ]));
      hoseGroup.add(bridge);

      // Moving yellow trolley carriage centered right on the hose anchor at (tipX, tipY, tipZ)
      const trolley = new THREE.Mesh(new THREE.BoxGeometry(0.068, 0.056, 0.068), jointMat);
      trolley.position.copy(tipHosePos);
      hoseGroup.add(trolley);

      // Overhead festoon from roof bulkhead -> trolley saddle
      const entryMm = frame.hose_points_mm[0];
      const festoonPts = [
        toThree([entryMm[0], entryMm[1], entryMm[2] + 12]),
        toThree([(entryMm[0] + tipRaw[0]) / 2, (entryMm[1] + tipRaw[1]) / 2, (entryMm[2] + tipRaw[2]) / 2]),
        tipHosePos,
      ];
      const festoonCurve = new THREE.CatmullRomCurve3(festoonPts, false, "centripetal", 0.5);
      hoseGroup.add(new THREE.Mesh(new THREE.TubeGeometry(festoonCurve, 20, 0.021, 10, false), hoseMat));

      // Flexible MuJoCo drop from yellow trolley -> yellow dust boot collar
      const dropPts = frame.hose_points_mm.slice(1).map((p) => toThree(p));
      dropPts[dropPts.length - 1] = toThree(bootSocketMm);
      const dropCurve = new THREE.CatmullRomCurve3(dropPts, false, "centripetal", 0.5);
      hoseGroup.add(new THREE.Mesh(new THREE.TubeGeometry(dropCurve, 24, 0.021, 10, false), hoseMat));
    } else {
      // Straight-placeholder baseline: single raw MuJoCo spline
      const pts = frame.hose_points_mm.map((p) => toThree(p));
      const curve = new THREE.CatmullRomCurve3(pts, false, "centripetal", 0.5);
      hoseGroup.add(new THREE.Mesh(new THREE.TubeGeometry(curve, 28, 0.021, 10, false), hoseMat));
    }

    // Yellow CNC dust boot + dark top hose socket collar (top face sits at obsZ + 30 mm)
    const bootMesh = new THREE.Mesh(
      new THREE.CylinderGeometry(0.06, 0.06, 0.14, 18),
      new THREE.MeshStandardMaterial({ color: 0xfacc15, roughness: 0.35 })
    );
    bootMesh.position.copy(toThree([gx, gy, obsZ - 40]));
    hoseGroup.add(bootMesh);

    const collarMesh = new THREE.Mesh(
      new THREE.CylinderGeometry(0.028, 0.028, 0.032, 16),
      new THREE.MeshStandardMaterial({ color: 0x0f172a, roughness: 0.45, metalness: 0.3 })
    );
    collarMesh.position.copy(toThree([gx, gy, obsZ + 30]));
    hoseGroup.add(collarMesh);
  }

  function applyCameraPreset(presetId: string, immediate = false) {
    const dims = props.evaluation.design.variant.dimensions;
    const cx = dims.width_mm / 2000;
    const cy = dims.height_mm / 2000;
    const cz = -dims.depth_mm / 2000;

    let endTarget = new THREE.Vector3(cx, cy, cz);
    let endPos = new THREE.Vector3(cx - 2.15, cy + 1.5, 2.4);

    if (presetId === "front") {
      endPos = new THREE.Vector3(cx, cy + 0.12, 2.95);
    } else if (presetId === "left") {
      endPos = new THREE.Vector3(-3.15, cy + 0.3, cz);
    } else if (presetId === "back") {
      endPos = new THREE.Vector3(cx, cy + 0.25, cz - 3.15);
    } else if (presetId === "top") {
      endPos = new THREE.Vector3(cx, 3.9, cz + 0.01);
    } else if (presetId === "step-1") {
      // Low oblique base perimeter view
      endTarget = new THREE.Vector3(cx, 0.08, cz);
      endPos = new THREE.Vector3(cx - 1.85, 0.98, 1.9);
    } else if (presetId === "step-2") {
      // Full structural frame iso view
      endTarget = new THREE.Vector3(cx, cy + 0.06, cz);
      endPos = new THREE.Vector3(cx - 2.15, cy + 1.45, 2.35);
    } else if (presetId === "step-3") {
      // Right-rear oblique showing fixed shear walls, green intake maze & inside G4 filter
      endTarget = new THREE.Vector3(cx + 0.32, cy - 0.04, cz - 0.12);
      endPos = new THREE.Vector3(cx + 2.45, cy + 0.92, cz - 1.95);
    } else if (presetId === "step-4") {
      // Rear-left oblique showing controller, E-STOP cradle & Ø50 mm TPU cable grommet
      endTarget = new THREE.Vector3(cx - 0.34, cy - 0.06, cz - 0.65);
      endPos = new THREE.Vector3(cx - 1.6, cy + 0.58, cz - 2.35);
    } else if (presetId === "step-5") {
      // Front-left oblique showing doors, articulated hinges & tracks
      endTarget = new THREE.Vector3(cx - 0.08, cy, cz + 0.12);
      endPos = new THREE.Vector3(cx - 2.05, cy + 0.68, 2.2);
    } else if (presetId === "step-6") {
      // High top-oblique showing 60x60 beam, swivel plate, 2-link boom, roof deck & 90° exhaust elbow
      endTarget = new THREE.Vector3(cx, cy + 0.34, cz);
      endPos = new THREE.Vector3(cx - 1.65, cy + 2.15, 1.55);
    } else if (presetId === "step-7") {
      // Wide commissioning iso view
      endTarget = new THREE.Vector3(cx, cy, cz);
      endPos = new THREE.Vector3(cx - 2.35, cy + 1.55, 2.6);
    }

    if (immediate) {
      camTransition = null;
      controls.target.copy(endTarget);
      camera.position.copy(endPos);
      controls.update();
    } else {
      camTransition = {
        startPos: camera.position.clone(),
        endPos,
        startTarget: controls.target.clone(),
        endTarget,
        startTime: performance.now(),
        durationMs: 420,
      };
    }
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
    const onControlStart = () => {
      camTransition = null;
    };
    controls.addEventListener("start", onControlStart);

    scene.add(new THREE.AmbientLight(0xdbeafe, 0.72));
    const key = new THREE.DirectionalLight(0xffffff, 1.05);
    key.position.set(3.5, 5.5, 4.0);
    scene.add(key);
    const fill = new THREE.DirectionalLight(0x93c5fd, 0.45);
    fill.position.set(-3.5, 2.5, -3.0);
    scene.add(fill);

    const grid = new THREE.GridHelper(4.6, 23, 0x334155, 0x1e293b);
    grid.position.set(0.84, -0.02, -0.82);
    scene.add(grid);

    rootEnclosure = new THREE.Group();
    modelGroup = new THREE.Group();
    feaGroup = new THREE.Group();
    hoseGroup = new THREE.Group();
    rootEnclosure.add(modelGroup, feaGroup, hoseGroup);
    scene.add(rootEnclosure);

    // Click picking (distinguish click vs orbit drag)
    const raycaster = new THREE.Raycaster();
    const pointerDown = { x: 0, y: 0 };
    const onPointerDown = (e: PointerEvent) => {
      pointerDown.x = e.clientX;
      pointerDown.y = e.clientY;
    };
    const onPointerUp = (e: PointerEvent) => {
      if (Math.hypot(e.clientX - pointerDown.x, e.clientY - pointerDown.y) > 5) return;
      if (!renderer || !props.onSelectPart) return;
      const rect = renderer.domElement.getBoundingClientRect();
      const ndc = new THREE.Vector2(
        ((e.clientX - rect.left) / rect.width) * 2 - 1,
        -((e.clientY - rect.top) / rect.height) * 2 + 1
      );
      raycaster.setFromCamera(ndc, camera);
      const visiblePickable = pickableMeshes.filter((m) => m.visible);
      const hits = raycaster.intersectObjects(visiblePickable, false);
      if (hits.length > 0) {
        const part = hits[0].object.userData.part as VisualPart | undefined;
        props.onSelectPart(part ?? null);
      } else {
        props.onSelectPart(null);
      }
    };
    renderer.domElement.addEventListener("pointerdown", onPointerDown);
    renderer.domElement.addEventListener("pointerup", onPointerUp);

    buildGeometry(props.evaluation);
    updateVisibility();
    updateExplodeAndSelection();
    updateDoors();
    updateFeaOverlay();
    updateHoseOverlay();
    applyCameraPreset(props.cameraPreset?.id ?? "iso", true);

    // Load real OpenCascade-tessellated vendor STEP meshes and hot-swap them into the scene
    let disposed = false;
    void ensureStepMeshesLoaded().then(() => {
      if (disposed || stepMeshCache.size === 0) return;
      buildGeometry(props.evaluation, false);
      updateVisibility();
      updateExplodeAndSelection();
      updateDoors();
      updateHoseOverlay();
    });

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
      if (camTransition) {
        const t = Math.min(1, (performance.now() - camTransition.startTime) / camTransition.durationMs);
        const ease = 1 - Math.pow(1 - t, 3);
        camera.position.lerpVectors(camTransition.startPos, camTransition.endPos, ease);
        controls.target.lerpVectors(camTransition.startTarget, camTransition.endTarget, ease);
        if (t >= 1) camTransition = null;
      }
      controls.update();
      renderer?.render(scene, camera);
    };
    animate();

    onCleanup(() => {
      disposed = true;
      cancelAnimationFrame(rafId);
      ro.disconnect();
      controls.removeEventListener("start", onControlStart);
      renderer?.domElement.removeEventListener("pointerdown", onPointerDown);
      renderer?.domElement.removeEventListener("pointerup", onPointerUp);
      controls.dispose();
      renderer?.dispose();
      renderer?.domElement.remove();
    });
  });

  createEffect(() => {
    const ev = props.evaluation;
    if (modelGroup) {
      buildGeometry(ev, props.cameraPreset == null);
      updateVisibility();
      updateExplodeAndSelection();
      updateDoors();
      updateFeaOverlay();
      updateHoseOverlay();
    }
  });

  createEffect(() => {
    void props.showRoof;
    void props.showWalls;
    void props.showHardware;
    void props.showMachine;
    void props.assemblyStep;
    if (modelGroup) updateVisibility();
  });

  createEffect(() => {
    void props.explodeFactor;
    void props.selectedPartId;
    void props.assemblyStep;
    void props.stepDropIn;
    void props.dimPreviousSteps;
    void props.highlightedPartIds;
    if (modelGroup) updateExplodeAndSelection();
  });

  createEffect(() => {
    void props.doorAnglesDeg;
    void props.doorSecondaryAnglesDeg;
    if (modelGroup) updateDoors();
  });

  createEffect(() => {
    if (rootEnclosure) {
      // Visual tilt amplification (5x) so sub-degree E-stop impulse response is visible
      rootEnclosure.rotation.x = THREE.MathUtils.degToRad(props.stabilityTiltDeg * 5.0);
    }
  });

  createEffect(() => {
    void props.showFeaOverlay;
    void props.activeLoadCase;
    void props.feaScale;
    void props.activeModalMode;
    void props.modalPhase;
    if (feaGroup) updateFeaOverlay();
  });

  createEffect(() => {
    void props.showHose;
    void props.hoseFrame;
    void props.assemblyStep;
    if (hoseGroup) updateHoseOverlay();
  });

  createEffect(() => {
    if (props.cameraPreset && controls) {
      applyCameraPreset(props.cameraPreset.id);
    }
  });

  return <div ref={hostRef} class="viewport-canvas-host" />;
}
