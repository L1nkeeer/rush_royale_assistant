/**
 * Real-time 3D extruded interwoven hexagram -> directional edge + luminance ASCII renderer.
 * Zero per-frame allocations inside the Z-buffer + ASCII pass so 60 FPS startup/exit
 * animation runs cleanly inside Qt WebEngine and standard browsers.
 */

export interface HexagramRenderParams {
  rotX: number;
  rotY: number;
  rotZ: number;
  twistAngle: number;
  scale: number;
  offsetX: number;
  offsetY: number;
  opacity: number;
  timeSec: number;
  viewportW: number;
  viewportH: number;
  dpr: number;
}

interface TriMesh {
  /** Total triangles count */
  count: number;
  /** Packed local coords: [x0,y0,z0, x1,y1,z1, x2,y2,z2] per tri (len = count * 9) */
  verts: Float32Array;
  /** Packed outward normal: [nx,ny,nz] per tri (len = count * 3) */
  norms: Float32Array;
  /** 0 = upward triangle A, 1 = downward triangle B */
  groups: Uint8Array;
  /** 0 = front/back bar face, 1 = outer/inner bevel/side wall */
  kinds: Uint8Array;
  /** Weave depth coordinate at center of tri in [-1, 1] for subtle crossing AO */
  weaveDepth: Float32Array;
}

const SQRT3_2 = Math.sqrt(3) * 0.5;
const SEGMENTS_PER_BAR = 24;
const WEAVE_AMPLITUDE = 0.115;
const BAR_HALF_DEPTH = 0.082;
const INNER_SCALE = 0.61;
const FOV_DIST = 4.6;

// Luminance ramp tuned for Video 1-to-1 contrast: bright front faces hit solid '#'
const FILL_RAMP = " .:-=+*###";

function pushTri(
  vertsArr: number[],
  normsArr: number[],
  groupsArr: number[],
  kindsArr: number[],
  weaveArr: number[],
  ax: number,
  ay: number,
  az: number,
  bx: number,
  by: number,
  bz: number,
  cx: number,
  cy: number,
  cz: number,
  expectedNx: number,
  expectedNy: number,
  expectedNz: number,
  group: number,
  kind: number,
  weaveZ: number,
) {
  const ux = bx - ax;
  const uy = by - ay;
  const uz = bz - az;
  const vx = cx - ax;
  const vy = cy - ay;
  const vz = cz - az;
  let nx = uy * vz - uz * vy;
  let ny = uz * vx - ux * vz;
  let nz = ux * vy - uy * vx;
  const len = Math.hypot(nx, ny, nz) || 1;
  nx /= len;
  ny /= len;
  nz /= len;
  if (nx * expectedNx + ny * expectedNy + nz * expectedNz < 0) {
    nx = -nx;
    ny = -ny;
    nz = -nz;
  }
  vertsArr.push(ax, ay, az, bx, by, bz, cx, cy, cz);
  normsArr.push(nx, ny, nz);
  groupsArr.push(group);
  kindsArr.push(kind);
  weaveArr.push(weaveZ);
}

function pushQuad(
  vertsArr: number[],
  normsArr: number[],
  groupsArr: number[],
  kindsArr: number[],
  weaveArr: number[],
  p0x: number,
  p0y: number,
  p0z: number,
  p1x: number,
  p1y: number,
  p1z: number,
  p2x: number,
  p2y: number,
  p2z: number,
  p3x: number,
  p3y: number,
  p3z: number,
  enx: number,
  eny: number,
  enz: number,
  group: number,
  kind: number,
  weaveZ: number,
) {
  pushTri(
    vertsArr,
    normsArr,
    groupsArr,
    kindsArr,
    weaveArr,
    p0x,
    p0y,
    p0z,
    p1x,
    p1y,
    p1z,
    p2x,
    p2y,
    p2z,
    enx,
    eny,
    enz,
    group,
    kind,
    weaveZ,
  );
  pushTri(
    vertsArr,
    normsArr,
    groupsArr,
    kindsArr,
    weaveArr,
    p0x,
    p0y,
    p0z,
    p2x,
    p2y,
    p2z,
    p3x,
    p3y,
    p3z,
    enx,
    eny,
    enz,
    group,
    kind,
    weaveZ,
  );
}

/**
 * Builds the 3D extruded interwoven Star of David / hexagram mesh:
 * Triangle A (upward, clockwise Y-up): 90deg -> -30deg -> -150deg
 * Triangle B (downward, clockwise Y-up): 150deg -> 30deg -> -90deg
 * Both triangles apply `z_mid(u) = H * sin(2 * PI * u)` along each edge, yielding
 * seamless z=0 miter corners and strict alternating OVER/UNDER crossings at u=1/3, 2/3.
 */
export function buildWovenHexagramMesh(): TriMesh {
  const vertsArr: number[] = [];
  const normsArr: number[] = [];
  const groupsArr: number[] = [];
  const kindsArr: number[] = [];
  const weaveArr: number[] = [];

  const triSpecs: Array<{
    group: number;
    outer: Array<[number, number]>;
  }> = [
    {
      group: 0,
      outer: [
        [0, 1],
        [SQRT3_2, -0.5],
        [-SQRT3_2, -0.5],
      ],
    },
    {
      group: 1,
      outer: [
        [-SQRT3_2, 0.5],
        [SQRT3_2, 0.5],
        [0, -1],
      ],
    },
  ];

  for (const spec of triSpecs) {
    const outer = spec.outer;
    const inner: Array<[number, number]> = outer.map(([x, y]) => [
      x * INNER_SCALE,
      y * INNER_SCALE,
    ]);

    for (let e = 0; e < 3; e++) {
      const next = (e + 1) % 3;
      const o0 = outer[e]!;
      const o1 = outer[next]!;
      const i0 = inner[e]!;
      const i1 = inner[next]!;

      // Outward 2D normal for edge (o0 -> o1) rotated clockwise around origin
      const edx = o1[0] - o0[0];
      const edy = o1[1] - o0[1];
      const edLen = Math.hypot(edx, edy) || 1;
      // Since edge runs clockwise around origin, outward normal is (-edy, edx) rotated or +90deg CCW of edge
      const outNx = -edy / edLen;
      const outNy = edx / edLen;
      // Sanity: ensure outN points away from origin (midpoint dot outN > 0)
      const midX = (o0[0] + o1[0]) * 0.5;
      const midY = (o0[1] + o1[1]) * 0.5;
      const signFix = midX * outNx + midY * outNy >= 0 ? 1 : -1;
      const enx = outNx * signFix;
      const eny = outNy * signFix;

      for (let s = 0; s < SEGMENTS_PER_BAR; s++) {
        const u0 = s / SEGMENTS_PER_BAR;
        const u1 = (s + 1) / SEGMENTS_PER_BAR;
        const um = (u0 + u1) * 0.5;

        const zMid0 = WEAVE_AMPLITUDE * Math.sin(2 * Math.PI * u0);
        const zMid1 = WEAVE_AMPLITUDE * Math.sin(2 * Math.PI * u1);
        const weaveNorm = Math.sin(2 * Math.PI * um);

        const ox0 = o0[0] + (o1[0] - o0[0]) * u0;
        const oy0 = o0[1] + (o1[1] - o0[1]) * u0;
        const ox1 = o0[0] + (o1[0] - o0[0]) * u1;
        const oy1 = o0[1] + (o1[1] - o0[1]) * u1;

        const ix0 = i0[0] + (i1[0] - i0[0]) * u0;
        const iy0 = i0[1] + (i1[1] - i0[1]) * u0;
        const ix1 = i0[0] + (i1[0] - i0[0]) * u1;
        const iy1 = i0[1] + (i1[1] - i0[1]) * u1;

        const fz0 = zMid0 + BAR_HALF_DEPTH;
        const fz1 = zMid1 + BAR_HALF_DEPTH;
        const bz0 = zMid0 - BAR_HALF_DEPTH;
        const bz1 = zMid1 - BAR_HALF_DEPTH;

        // Front face (+Z)
        pushQuad(
          vertsArr,
          normsArr,
          groupsArr,
          kindsArr,
          weaveArr,
          ox0,
          oy0,
          fz0,
          ox1,
          oy1,
          fz1,
          ix1,
          iy1,
          fz1,
          ix0,
          iy0,
          fz0,
          0,
          0,
          1,
          spec.group,
          0,
          weaveNorm,
        );

        // Back face (-Z)
        pushQuad(
          vertsArr,
          normsArr,
          groupsArr,
          kindsArr,
          weaveArr,
          ix0,
          iy0,
          bz0,
          ix1,
          iy1,
          bz1,
          ox1,
          oy1,
          bz1,
          ox0,
          oy0,
          bz0,
          0,
          0,
          -1,
          spec.group,
          0,
          weaveNorm,
        );

        // Outer wall
        pushQuad(
          vertsArr,
          normsArr,
          groupsArr,
          kindsArr,
          weaveArr,
          ox0,
          oy0,
          bz0,
          ox1,
          oy1,
          bz1,
          ox1,
          oy1,
          fz1,
          ox0,
          oy0,
          fz0,
          enx,
          eny,
          0,
          spec.group,
          1,
          weaveNorm,
        );

        // Inner wall (faces inward toward origin)
        pushQuad(
          vertsArr,
          normsArr,
          groupsArr,
          kindsArr,
          weaveArr,
          ix0,
          iy0,
          fz0,
          ix1,
          iy1,
          fz1,
          ix1,
          iy1,
          bz1,
          ix0,
          iy0,
          bz0,
          -enx,
          -eny,
          0,
          spec.group,
          1,
          weaveNorm,
        );
      }
    }
  }

  return {
    count: vertsArr.length / 9,
    verts: new Float32Array(vertsArr),
    norms: new Float32Array(normsArr),
    groups: new Uint8Array(groupsArr),
    kinds: new Uint8Array(kindsArr),
    weaveDepth: new Float32Array(weaveArr),
  };
}

export class AsciiHexagramRenderer {
  private readonly mesh: TriMesh;
  private subW = 0;
  private subH = 0;
  private cols = 0;
  private rows = 0;
  private zBuf = new Float32Array(0);
  private lumBuf = new Float32Array(0);
  private grpBuf = new Int8Array(0);
  private kindBuf = new Int8Array(0);
  private measuredCellRatio = 0.6;
  private measuredFontPx = 0;

  constructor() {
    this.mesh = buildWovenHexagramMesh();
  }

  private ensureBuffers(cols: number, rows: number) {
    const subW = cols * 2;
    const subH = rows * 2;
    if (subW === this.subW && subH === this.subH) return;
    this.cols = cols;
    this.rows = rows;
    this.subW = subW;
    this.subH = subH;
    const len = subW * subH;
    this.zBuf = new Float32Array(len);
    this.lumBuf = new Float32Array(len);
    this.grpBuf = new Int8Array(len);
    this.kindBuf = new Int8Array(len);
  }

  render(ctx: CanvasRenderingContext2D, params: HexagramRenderParams): void {
    const {
      rotX,
      rotY,
      rotZ,
      twistAngle,
      scale,
      offsetX,
      offsetY,
      opacity,
      timeSec,
      viewportW,
      viewportH,
      dpr,
    } = params;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, viewportW, viewportH);

    if (opacity <= 0.005 || scale <= 0.005 || viewportW < 64 || viewportH < 64) {
      return;
    }

    const fontPx = Math.max(
      10,
      Math.min(14, Math.round(Math.min(viewportW, viewportH) * 0.0145)),
    );
    const fontStr = `500 ${fontPx}px "JetBrains Mono", "Consolas", "Cascadia Mono", monospace`;
    ctx.font = fontStr;
    if (this.measuredFontPx !== fontPx) {
      const m = ctx.measureText("#");
      const cw = m.width || fontPx * 0.6;
      this.measuredFontPx = fontPx;
      this.measuredCellRatio = cw / fontPx;
    }

    const cellW = fontPx * this.measuredCellRatio;
    const cellH = fontPx * 0.96;
    const cols = Math.max(24, Math.floor(viewportW / cellW));
    const rows = Math.max(16, Math.floor(viewportH / cellH));
    this.ensureBuffers(cols, rows);

    const subW = this.subW;
    const subH = this.subH;
    const zBuf = this.zBuf;
    const lumBuf = this.lumBuf;
    const grpBuf = this.grpBuf;
    const kindBuf = this.kindBuf;

    zBuf.fill(-1e9);
    lumBuf.fill(0);
    grpBuf.fill(-1);
    kindBuf.fill(-1);

    // Precompute trig for global rotation + per-triangle-group counter-twist
    const cxRot = Math.cos(rotX);
    const sxRot = Math.sin(rotX);
    const cyRot = Math.cos(rotY);
    const syRot = Math.sin(rotY);

    // Precompute two rotation matrices (group 0: +twistAngle, group 1: -twistAngle)
    const mats = [0, 1].map((g) => {
      const tw = g === 0 ? twistAngle : -twistAngle;
      const cz = Math.cos(rotZ + tw);
      const sz = Math.sin(rotZ + tw);
      // Order: Rz -> Rx -> Ry (matches 3D stage tumble naturally)
      // Step 1: Rz
      // x1 = x*cz - y*sz, y1 = x*sz + y*cz, z1 = z
      // Step 2: Rx
      // x2 = x1, y2 = y1*cx - z1*sx, z2 = y1*sx + z1*cx
      // Step 3: Ry
      // x3 = x2*cy + z2*sy, y3 = y2, z3 = -x2*sy + z2*cy
      const m00 = cz * cyRot + sz * sxRot * syRot;
      const m01 = -sz * cyRot + cz * sxRot * syRot;
      const m02 = cxRot * syRot;

      const m10 = sz * cxRot;
      const m11 = cz * cxRot;
      const m12 = -sxRot;

      const m20 = -cz * syRot + sz * sxRot * cyRot;
      const m21 = sz * syRot + cz * sxRot * cyRot;
      const m22 = cxRot * cyRot;

      return [m00, m01, m02, m10, m11, m12, m20, m21, m22] as const;
    });

    // Subtle animated key-light + specular sweep
    const sheenPhase = Math.sin(timeSec * 1.15) * 0.22;
    let lx = -0.3 + sheenPhase;
    let ly = 0.42;
    let lz = 0.855;
    const lLen = Math.hypot(lx, ly, lz) || 1;
    lx /= lLen;
    ly /= lLen;
    lz /= lLen;

    // Projection scale in CSS pixels mapped to 2x subpixel grid
    const starPixelRadius = Math.min(viewportW, viewportH) * 0.305 * scale;
    const projUnitX = (starPixelRadius * FOV_DIST) / cellW * 2;
    const projUnitY = (starPixelRadius * FOV_DIST) / cellH * 2;
    const centerSubX = ((viewportW * 0.5 + offsetX) / cellW) * 2;
    const centerSubY = ((viewportH * 0.46 + offsetY) / cellH) * 2;

    const { count, verts, norms, groups, kinds, weaveDepth } = this.mesh;

    for (let t = 0; t < count; t++) {
      const grp = groups[t]!;
      const kind = kinds[t]!;
      const m = mats[grp]!;

      const vi = t * 9;
      const ax0 = verts[vi]!;
      const ay0 = verts[vi + 1]!;
      const az0 = verts[vi + 2]!;
      const bx0 = verts[vi + 3]!;
      const by0 = verts[vi + 4]!;
      const bz0 = verts[vi + 5]!;
      const cx0 = verts[vi + 6]!;
      const cy0 = verts[vi + 7]!;
      const cz0 = verts[vi + 8]!;

      const ax = m[0] * ax0 + m[1] * ay0 + m[2] * az0;
      const ay = m[3] * ax0 + m[4] * ay0 + m[5] * az0;
      const az = m[6] * ax0 + m[7] * ay0 + m[8] * az0;

      const bx = m[0] * bx0 + m[1] * by0 + m[2] * bz0;
      const by = m[3] * bx0 + m[4] * by0 + m[5] * bz0;
      const bz = m[6] * bx0 + m[7] * by0 + m[8] * bz0;

      const cx = m[0] * cx0 + m[1] * cy0 + m[2] * cz0;
      const cy = m[3] * cx0 + m[4] * cy0 + m[5] * cz0;
      const cz = m[6] * cx0 + m[7] * cy0 + m[8] * cz0;

      const ni = t * 3;
      const nx0 = norms[ni]!;
      const ny0 = norms[ni + 1]!;
      const nz0 = norms[ni + 2]!;
      let nx = m[0] * nx0 + m[1] * ny0 + m[2] * nz0;
      let ny = m[3] * nx0 + m[4] * ny0 + m[5] * nz0;
      let nz = m[6] * nx0 + m[7] * ny0 + m[8] * nz0;
      // Ensure double-sided mesh illuminates cleanly when tumbled 180deg
      if (nz < 0) {
        nx = -nx;
        ny = -ny;
        nz = -nz;
      }

      const da = Math.max(0.5, FOV_DIST - az);
      const db = Math.max(0.5, FOV_DIST - bz);
      const dc = Math.max(0.5, FOV_DIST - cz);

      const sx0 = centerSubX + (ax / da) * projUnitX;
      const sy0 = centerSubY - (ay / da) * projUnitY;
      const sx1 = centerSubX + (bx / db) * projUnitX;
      const sy1 = centerSubY - (by / db) * projUnitY;
      const sx2 = centerSubX + (cx / dc) * projUnitX;
      const sy2 = centerSubY - (cy / dc) * projUnitY;

      const area = (sx1 - sx0) * (sy2 - sy0) - (sy1 - sy0) * (sx2 - sx0);
      if (Math.abs(area) < 0.08) continue;

      const minX = Math.max(0, Math.floor(Math.min(sx0, sx1, sx2)));
      const maxX = Math.min(subW - 1, Math.ceil(Math.max(sx0, sx1, sx2)));
      const minY = Math.max(0, Math.floor(Math.min(sy0, sy1, sy2)));
      const maxY = Math.min(subH - 1, Math.ceil(Math.max(sy0, sy1, sy2)));
      if (minX > maxX || minY > maxY) continue;

      // Compute shading luminance
      const ndotl = Math.max(0, nx * lx + ny * ly + nz * lz);
      const rim = Math.pow(1 - Math.abs(nz), 1.6) * 0.16;
      const weaveAo = weaveDepth[t]! < -0.15 ? 0.9 : 1.0;
      const baseLit =
        kind === 0
          ? 0.56 + 0.44 * ndotl + rim * 0.4
          : 0.22 + 0.62 * ndotl + rim;
      const lum = Math.min(1, baseLit * weaveAo);

      const invArea = 1 / area;
      const e01y = sy0 - sy1;
      const e01x = sx1 - sx0;
      const e12y = sy1 - sy2;
      const e12x = sx2 - sx1;
      const e20y = sy2 - sy0;
      const e20x = sx0 - sx2;

      for (let py = minY; py <= maxY; py++) {
        const cyP = py + 0.5;
        const rowOff = py * subW;
        for (let px = minX; px <= maxX; px++) {
          const cxP = px + 0.5;
          const w0 = ((cxP - sx1) * e12y + (cyP - sy1) * e12x) * invArea;
          const w1 = ((cxP - sx2) * e20y + (cyP - sy2) * e20x) * invArea;
          const w2 = ((cxP - sx0) * e01y + (cyP - sy0) * e01x) * invArea;
          if (w0 < -1e-4 || w1 < -1e-4 || w2 < -1e-4) continue;

          const z = w0 * az + w1 * bz + w2 * cz;
          const idx = rowOff + px;
          if (z > zBuf[idx]!) {
            zBuf[idx] = z;
            lumBuf[idx] = lum;
            grpBuf[idx] = grp;
            kindBuf[idx] = kind;
          }
        }
      }
    }

    ctx.textBaseline = "top";
    ctx.textAlign = "left";

    // Draw ASCII cells grouped minimally via alpha quantization (clean crisp text, zero GC)
    for (let cy = 0; cy < rows; cy++) {
      const syBase = cy * 2;
      const drawY = cy * cellH;
      for (let cx = 0; cx < cols; cx++) {
        const sxBase = cx * 2;
        const i00 = syBase * subW + sxBase;
        const i10 = i00 + 1;
        const i01 = i00 + subW;
        const i11 = i01 + 1;

        let hits = 0;
        let maxZ = -1e9;
        let domGrp = -1;
        let domKind = -1;
        let lumSum = 0;

        const idxs = [i00, i10, i01, i11];
        for (let k = 0; k < 4; k++) {
          const idx = idxs[k]!;
          if (grpBuf[idx]! >= 0) {
            hits++;
            lumSum += lumBuf[idx]!;
            if (zBuf[idx]! > maxZ) {
              maxZ = zBuf[idx]!;
              domGrp = grpBuf[idx]!;
              domKind = kindBuf[idx]!;
            }
          }
        }
        if (hits === 0) continue;

        // Check weave crossing occlusion seam: if an opposing group sits noticeably closer
        // immediately next to this cell, carve a sharp dark seam around the over-bar
        const otherGrp = 1 - domGrp;
        let nearHigherOpposing = false;
        let nearBoundary = hits < 4;
        const nMinX = Math.max(0, sxBase - 2);
        const nMaxX = Math.min(subW - 1, sxBase + 3);
        const nMinY = Math.max(0, syBase - 2);
        const nMaxY = Math.min(subH - 1, syBase + 3);

        let sumX = 0;
        let sumY = 0;
        let totalSamples = 0;
        const midSampleX = sxBase + 0.5;
        const midSampleY = syBase + 0.5;

        for (let ny = nMinY; ny <= nMaxY; ny++) {
          const nOff = ny * subW;
          for (let nx = nMinX; nx <= nMaxX; nx++) {
            const nIdx = nOff + nx;
            const nGrp = grpBuf[nIdx]!;
            if (nGrp < 0) {
              nearBoundary = true;
              continue;
            }
            const nZ = zBuf[nIdx]!;
            if (nGrp === otherGrp && nZ > maxZ + 0.032) {
              nearHigherOpposing = true;
            }
            if (nGrp === domGrp || nZ <= maxZ + 0.032) {
              if (nGrp === domGrp) {
                sumX += nx - midSampleX;
                sumY += ny - midSampleY;
                totalSamples++;
              }
            }
          }
        }

        const avgLum = lumSum / hits;
        let ch: string;
        let cellAlpha: number;

        if (nearHigherOpposing && hits <= 3) {
          // Razor-sharp dark border seam under opposing over-bar matching Video 1-to-1
          if (hits <= 2) continue;
          ch = "-";
          cellAlpha = opacity * 0.25;
        } else if (hits < 3 && nearBoundary && totalSamples > 0) {
          // Outline edge glyph strictly on partial-coverage silhouette cells
          if (hits === 1 && scale >= 0.55) {
            // Suppress stray 1-subpixel corner ears
            continue;
          }
          const gx = -sumX;
          const gy = -sumY;
          const gLen = Math.hypot(gx, gy);
          if (gLen > 0.45) {
            const tanX = -gy;
            const tanY = gx;
            if (Math.abs(tanX) > 2.2 * Math.abs(tanY)) {
              ch = gy < 0 ? "-" : "_";
            } else if (Math.abs(tanY) > 2.2 * Math.abs(tanX)) {
              ch = "|";
            } else {
              ch = tanX * tanY > 0 ? "\\" : "/";
            }
          } else {
            ch = ".";
          }
          cellAlpha = opacity * Math.max(0.36, Math.min(0.92, avgLum * (hits * 0.36)));
        } else {
          // Interior fill character (stays dense & solid even on docked mini star)
          if (domKind === 0 && avgLum > 0.68) {
            ch = "#";
          } else {
            const rampIdx = Math.max(
              1,
              Math.min(
                FILL_RAMP.length - 1,
                Math.floor(avgLum * (FILL_RAMP.length - 1)),
              ),
            );
            ch = FILL_RAMP[rampIdx]!;
          }
          cellAlpha = opacity * Math.max(0.32, Math.min(0.98, avgLum));
        }

        if (cellAlpha <= 0.02 || ch === " ") continue;
        // Subtle tonal luminance separation in monochrome crisp silver-white
        const shade = Math.round(180 + 75 * Math.min(1, avgLum));
        ctx.fillStyle = `rgba(${shade},${shade},${shade},${cellAlpha.toFixed(3)})`;
        ctx.fillText(ch, cx * cellW, drawY);
      }
    }
  }
}
