import { Eye, EyeOff, Maximize2, Minimize2, RotateCcw } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

export interface Assembly3DPart {
  id: string;
  label: string;
  shape_type: string;
  thickness_mm?: number | null;
  length_mm?: number | null;
  width_mm?: number | null;
  diameter_mm?: number | null;
  inner_diameter_mm?: number | null;
  base_mm?: number | null;
  height_mm?: number | null;
  geometry_json?: Record<string, unknown> | null;
  installed: boolean;
  position_x?: number;
  position_y?: number;
  position_z?: number;
  rotation_deg?: number;
  is_schematic?: boolean;
  href?: string;
}

function buildPartShape(part: Assembly3DPart): THREE.Shape {
  const geom = part.geometry_json as { type?: string; coordinates?: unknown } | null | undefined;
  if (geom && geom.type === 'Polygon' && Array.isArray(geom.coordinates)) {
    const rings = geom.coordinates as number[][][];
    const outer = rings[0] ?? [];
    if (outer.length >= 3) {
      const shape = new THREE.Shape();
      outer.forEach((pt, idx) => {
        const x = pt[0] ?? 0;
        const y = pt[1] ?? 0;
        if (idx === 0) shape.moveTo(x, y);
        else shape.lineTo(x, y);
      });
      shape.closePath();
      for (const holeRing of rings.slice(1)) {
        if (holeRing.length < 3) continue;
        const hole = new THREE.Path();
        holeRing.forEach((pt, idx) => {
          const x = pt[0] ?? 0;
          const y = pt[1] ?? 0;
          if (idx === 0) hole.moveTo(x, y);
          else hole.lineTo(x, y);
        });
        hole.closePath();
        shape.holes.push(hole);
      }
      return shape;
    }
  }

  const st = (part.shape_type || 'RECTANGLE').toUpperCase();
  const s = new THREE.Shape();
  if (st.includes('RING')) {
    const ro = Math.max(10, (part.diameter_mm ?? 180) / 2);
    const ri = Math.max(4, (part.inner_diameter_mm ?? ro * 0.5) / 2);
    s.absarc(0, 0, ro, 0, Math.PI * 2, false);
    const hole = new THREE.Path();
    hole.absarc(0, 0, Math.min(ri, ro - 2), 0, Math.PI * 2, true);
    s.holes.push(hole);
    return s;
  }
  if (st.includes('CIRCLE') || st.includes('CIRCULAR')) {
    const r = Math.max(10, (part.diameter_mm ?? 160) / 2);
    s.absarc(0, 0, r, 0, Math.PI * 2, false);
    return s;
  }
  if (st.includes('TRIANGLE')) {
    const b = Math.max(20, part.base_mm ?? part.length_mm ?? 140);
    const h = Math.max(20, part.height_mm ?? part.width_mm ?? 120);
    s.moveTo(-b / 2, -h / 2);
    s.lineTo(b / 2, -h / 2);
    s.lineTo(-b / 2, h / 2);
    s.closePath();
    return s;
  }
  const w = Math.max(20, part.length_mm ?? 180);
  const h = Math.max(20, part.width_mm ?? 120);
  s.moveTo(-w / 2, -h / 2);
  s.lineTo(w / 2, -h / 2);
  s.lineTo(w / 2, h / 2);
  s.lineTo(-w / 2, h / 2);
  s.closePath();
  return s;
}

export function Assembly3DViewer({
  parts,
  title,
  isSchematic = true,
}: {
  parts: Assembly3DPart[];
  title: string;
  isSchematic?: boolean;
}) {
  const mountRef = useRef<HTMLDivElement>(null);
  const [explode, setExplode] = useState(0);
  const [opacity, setOpacity] = useState(0.92);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hiddenIds, setHiddenIds] = useState<Record<string, boolean>>({});
  const [fullscreen, setFullscreen] = useState(false);
  const [camPreset, setCamPreset] = useState<'ISO' | 'FRONT' | 'TOP' | 'SIDE'>('ISO');

  useEffect(() => {
    const el = mountRef.current;
    if (!el) return;
    const width = el.clientWidth || 640;
    const height = el.clientHeight || 380;

    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#f1f5f9');

    const camera = new THREE.PerspectiveCamera(42, width / height, 1, 10000);
    if (camPreset === 'TOP') camera.position.set(0, 0, 720);
    else if (camPreset === 'FRONT') camera.position.set(0, -720, 40);
    else if (camPreset === 'SIDE') camera.position.set(720, 0, 40);
    else camera.position.set(420, -420, 340);
    camera.up.set(0, 0, 1);

    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setSize(width, height);
    el.innerHTML = '';
    el.appendChild(renderer.domElement);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;

    const ambient = new THREE.AmbientLight(0xffffff, 0.72);
    scene.add(ambient);
    const dir = new THREE.DirectionalLight(0xffffff, 0.85);
    dir.position.set(300, -250, 500);
    scene.add(dir);

    const grid = new THREE.GridHelper(1200, 24, 0x94a3b8, 0xcbd5e1);
    grid.rotation.x = Math.PI / 2;
    scene.add(grid);

    const meshes: THREE.Mesh[] = [];
    parts.forEach((p, idx) => {
      if (hiddenIds[p.id]) return;
      const shape = buildPartShape(p);
      const depth = Math.max(2, Number(p.thickness_mm ?? 6));
      const geo = new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false });
      const isSelected = p.id === selectedId;
      const color = isSelected ? 0x0ea5e9 : p.installed ? 0x10b981 : 0xf59e0b;
      const mat = new THREE.MeshStandardMaterial({
        color,
        metalness: 0.35,
        roughness: 0.45,
        transparent: opacity < 1,
        opacity,
      });
      const mesh = new THREE.Mesh(geo, mat);
      const baseX = p.position_x ?? (idx % 3 - 1) * 210;
      const baseY = p.position_y ?? Math.floor(idx / 3) * 180;
      const baseZ = (p.position_z ?? idx * (depth + 14)) + idx * explode * 3.5;
      mesh.position.set(baseX, baseY, baseZ);
      if (p.rotation_deg) mesh.rotation.z = (p.rotation_deg * Math.PI) / 180;
      mesh.userData = { partId: p.id };
      scene.add(mesh);
      meshes.push(mesh);
    });

    let rafId = 0;
    const animate = () => {
      rafId = requestAnimationFrame(animate);
      controls.update();
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(rafId);
      controls.dispose();
      renderer.dispose();
    };
  }, [parts, explode, opacity, selectedId, hiddenIds, camPreset, fullscreen]);

  const selected = parts.find((p) => p.id === selectedId) ?? null;

  return (
    <div className={`space-y-3 rounded-md border border-steel-line bg-white p-3 text-xs ${fullscreen ? 'fixed inset-4 z-50 overflow-auto shadow-2xl' : ''}`}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span className="font-bold text-navy">{title} — 3D Extruded View</span>
          <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-900">
            {isSchematic ? 'SCHEMATIC LAYOUT' : 'VERIFIED POSITIONS'}
          </span>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {(['ISO', 'TOP', 'FRONT', 'SIDE'] as const).map((v) => (
            <button key={v} type="button" onClick={() => setCamPreset(v)} className={`rounded border px-2 py-0.5 font-semibold ${camPreset === v ? 'bg-navy text-white border-navy' : 'border-steel-strong text-navy'}`}>
              {v}
            </button>
          ))}
          <button type="button" onClick={() => { setExplode(0); setCamPreset('ISO'); }} className="rounded border border-steel-strong p-1" title="Reset view">
            <RotateCcw className="h-3.5 w-3.5" />
          </button>
          <button type="button" onClick={() => setFullscreen((f) => !f)} className="rounded border border-steel-strong p-1" title="Toggle fullscreen">
            {fullscreen ? <Minimize2 className="h-3.5 w-3.5" /> : <Maximize2 className="h-3.5 w-3.5" />}
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-4 text-[11px]">
        <label className="flex items-center gap-2">
          Explode
          <input type="range" min={0} max={40} value={explode} onChange={(e) => setExplode(Number(e.target.value))} />
        </label>
        <label className="flex items-center gap-2">
          Opacity
          <input type="range" min={0.2} max={1} step={0.05} value={opacity} onChange={(e) => setOpacity(Number(e.target.value))} />
        </label>
      </div>

      <div className="grid gap-3 lg:grid-cols-12">
        <div ref={mountRef} className="h-[360px] w-full overflow-hidden rounded border border-steel-line lg:col-span-9" />
        <div className="space-y-1.5 overflow-y-auto rounded border border-steel-line p-2 lg:col-span-3" style={{ maxHeight: 360 }}>
          <div className="font-semibold text-navy">Components ({parts.length})</div>
          {parts.map((p) => (
            <div key={p.id} className={`flex items-center justify-between gap-1 rounded px-1.5 py-1 ${p.id === selectedId ? 'bg-sky-50 border border-sky-300' : 'hover:bg-steel-bg'}`}>
              <button type="button" onClick={() => setSelectedId(p.id)} className="min-w-0 truncate text-left">
                <span className={`inline-block h-2 w-2 rounded-full mr-1.5 ${p.installed ? 'bg-[#10b981]' : 'bg-amber-500'}`} />
                <span className="font-mono font-semibold">{p.label}</span>
              </button>
              <button type="button" onClick={() => setHiddenIds((h) => ({ ...h, [p.id]: !h[p.id] }))} className="text-ink-muted hover:text-navy" aria-label="Toggle visibility">
                {hiddenIds[p.id] ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              </button>
            </div>
          ))}
          {selected && (
            <div className="mt-2 border-t border-steel-bg pt-2 text-[11px] space-y-0.5">
              <div className="font-bold text-navy">{selected.label}</div>
              <div>Shape: {selected.shape_type}</div>
              <div>Thickness: {selected.thickness_mm ?? '—'} mm</div>
              <div>Status: {selected.installed ? 'Installed' : 'Missing / Required'}</div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
