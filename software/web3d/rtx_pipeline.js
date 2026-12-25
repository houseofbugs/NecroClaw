/**
 * NecroClaw 3D Simulator — Dual-Mode RTX Rendering Pipeline.
 *
 * Mode 1 ("realtime", 60-120 FPS default):
 *   HDR HalfFloatType EffectComposer (non-MSAA for clean depth textures):
 *     RenderPass -> selective SSRPass (excluding transmissive acrylic!)
 *     -> GTAOPass -> UnrealBloomPass (threshold 1.08, strength 0.34, radius 0.55)
 *     -> SMAAPass -> OutputPass (ACESFilmicToneMapping + sRGB)
 *   Software GL (SwiftShader/llvmpipe) or any pass-init failure gracefully
 *   bypasses SSRPass/GTAOPass while preserving RenderPass + Bloom + OutputPass
 *   so rendering never throws or black-screens.
 *
 * Mode 2 ("pathtrace", physically accurate BVH GPU path tracer):
 *   Lazy-loads `three-gpu-pathtracer@0.0.23` (`WebGLPathTracer`) backed by
 *   `three-mesh-bvh@0.7.8`: 6 bounces, 6 transmissive bounces,
 *   filterGlossyFactor = 0.35, multipleImportanceSampling = true.
 *   Smart interaction: while orbiting or while scene motion is active, drops
 *   seamlessly to crisp "realtime" raster and resumes BVH path-tracing the
 *   moment motion stops (with ~4 Hz rebuild throttling when dirty).
 *
 * Supports URL query flag `?mode=pathtrace` and 1-click synchronous PNG
 * screenshot capture (`captureScreenshot(filename)`).
 */

import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { GTAOPass } from "three/addons/postprocessing/GTAOPass.js";
import { SSRPass } from "three/addons/postprocessing/SSRPass.js";
import { ShaderPass } from "three/addons/postprocessing/ShaderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { SMAAPass } from "three/addons/postprocessing/SMAAPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

const AUTO_PT_IDLE_MS = 1800;
const MOTION_SETTLE_MS = 220;
const BVH_REBUILD_MIN_INTERVAL_MS = 250; // ~4 Hz throttle
const MAX_PT_SAMPLES = 256; // Native desktop convergence cap -> 0% GPU idle once reached
const MAX_PIXEL_RATIO = 2.0; // Native 100% 4K / HiDPI rendering
const MATRIX_EPSILON = 1e-5;

function detectGpuInfo(renderer) {
  let raw = "";
  try {
    const gl = renderer?.getContext?.();
    if (gl) {
      const dbg = gl.getExtension("WEBGL_debug_renderer_info");
      raw = dbg
        ? String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || "")
        : String(gl.getParameter(gl.RENDERER) || "");
    }
  } catch {
    raw = "";
  }

  const isSoftwareGl = /SwiftShader|Software|llvmpipe|Subzero|Microsoft Basic Render/i.test(raw);

  let gpuName = "WebGL2 GPU";
  const rtxMatch = raw.match(/\b(RTX\s*\d{3,4}(?:\s*(?:Ti|SUPER|Laptop|Mobile))?)\b/i);
  const gtxMatch = raw.match(/\b(GTX\s*\d{3,4}(?:\s*(?:Ti|SUPER))?)\b/i);
  const rxMatch = raw.match(/\b(RX\s*\d{3,4}(?:\s*(?:XTX|XT|GRE|M))?)\b/i);
  const arcMatch = raw.match(/\b(Arc\s*[AB]\d{3}(?:\s*M)?)\b/i);
  const appleMatch = raw.match(/\b(Apple\s*M\d+(?:\s*(?:Pro|Max|Ultra))?)\b/i);
  const intelMatch = raw.match(/\b((?:Iris|UHD)\s*(?:Xe|Plus)?\s*Graphics(?:\s*\d+)?)\b/i);

  if (rtxMatch) {
    gpuName = rtxMatch[1].replace(/\s+/g, " ").trim();
  } else if (gtxMatch) {
    gpuName = gtxMatch[1].replace(/\s+/g, " ").trim();
  } else if (rxMatch) {
    gpuName = rxMatch[1].replace(/\s+/g, " ").trim();
  } else if (arcMatch) {
    gpuName = arcMatch[1].replace(/\s+/g, " ").trim();
  } else if (appleMatch) {
    gpuName = appleMatch[1].replace(/\s+/g, " ").trim();
  } else if (isSoftwareGl) {
    gpuName = /SwiftShader/i.test(raw) ? "SwiftShader (Software)" : "Software GL";
  } else if (intelMatch) {
    gpuName = intelMatch[1].replace(/\s+/g, " ").trim();
  } else if (raw) {
    // Strip outer ANGLE (...) wrapper if present
    const inner = raw.match(/ANGLE\s*\([^,]+,\s*([^,(]+)/i);
    gpuName = (inner ? inner[1] : raw).replace(/\s+/g, " ").trim().slice(0, 32);
  }

  const isHighPerfGpu =
    !isSoftwareGl && /\b(RTX|RX\s*[6789]|Arc\s*A[57]|Apple\s*M[234])\b/i.test(gpuName);

  return { gpuName, unmaskedRenderer: raw, isSoftwareGl, isHighPerfGpu };
}

function isTransmissiveOrTransparent(material) {
  if (!material) return false;
  const list = Array.isArray(material) ? material : [material];
  return list.some((m) => {
    if (!m) return false;
    if (typeof m.transmission === "number" && m.transmission > 0.01) return true;
    if (m.transparent === true && typeof m.opacity === "number" && m.opacity < 0.99) return true;
    return false;
  });
}

function isShaderOnlyMaterial(material) {
  if (!material) return true;
  const list = Array.isArray(material) ? material : [material];
  return list.some((m) => !m || m.isShaderMaterial || m.isRawShaderMaterial);
}

function matricesDiffer(a, b) {
  const ea = a.elements;
  const eb = b.elements;
  for (let i = 0; i < 16; i++) {
    if (Math.abs(ea[i] - eb[i]) > MATRIX_EPSILON) return true;
  }
  return false;
}

function readInitialMode() {
  try {
    const params = new URLSearchParams(window.location.search);
    const m = (params.get("mode") || "").toLowerCase();
    const r = (params.get("rtx") || "").toLowerCase();
    if (m === "fast" || m === "off" || r === "0" || r === "false" || r === "off") return "fast";
    if (m === "pathtrace" || m === "pt") return "pathtrace";
  } catch {
    // Ignore non-browser environments
  }
  return "realtime";
}

function triggerPngDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function dataUrlToBlob(dataUrl) {
  const parts = dataUrl.split(",");
  const mime = (parts[0].match(/:(.*?);/) || [])[1] || "image/png";
  const bin = atob(parts[1] || "");
  const buf = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) buf[i] = bin.charCodeAt(i);
  return new Blob([buf], { type: mime });
}

export function createRtxPipeline({ THREE, renderer, scene, camera, container, onStatus }) {
  const emitStatus = (msg, extra = {}) => {
    if (typeof onStatus === "function") {
      try {
        onStatus({
          mode: requestedMode,
          activeMode: effectivePathTracing ? "pathtrace" : "realtime",
          autoPt,
          samples: currentSamples,
          maxSamples: MAX_PT_SAMPLES,
          isCompiling: Boolean(pathTracer?.isCompiling),
          gpuName: gpuInfo.gpuName,
          isSoftwareGl: gpuInfo.isSoftwareGl,
          pathTracerReady: Boolean(pathTracer),
          pathTracerLoading: ptLoading,
          message: msg || "",
          ...extra,
        });
      } catch {
        // Ignore observer errors
      }
    }
  };

  const gpuInfo = detectGpuInfo(renderer);

  // Enforce ACESFilmic tone mapping for both composer OutputPass and WebGLPathTracer
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  if (renderer.toneMappingExposure == null || renderer.toneMappingExposure <= 0) {
    renderer.toneMappingExposure = 1.05;
  }

  let width = Math.max(1, Math.floor(container?.clientWidth || window.innerWidth || 1280));
  let height = Math.max(1, Math.floor(container?.clientHeight || window.innerHeight || 720));
  let pixelRatio = Math.min(renderer.getPixelRatio() || window.devicePixelRatio || 1, MAX_PIXEL_RATIO);

  // --- Real-Time HDR EffectComposer Setup ---
  let composer = null;
  let composerTarget = null;
  let renderPass = null;
  let ssrPass = null;
  let gtaoPass = null;
  let sanitizePass = null;
  let bloomPass = null;
  let smaaPass = null;
  let outputPass = null;

  let ssrSelects = [];
  let nonPhysicalHelpers = [];
  let hasGtao = false;
  let hasSsr = false;
  let hasBloom = false;
  let hasSmaa = false;

  const effW = Math.max(1, Math.floor(width * pixelRatio));
  const effH = Math.max(1, Math.floor(height * pixelRatio));

  try {
    composerTarget = new THREE.WebGLRenderTarget(effW, effH, {
      type: renderer.capabilities?.isWebGL2 ? THREE.HalfFloatType : THREE.UnsignedByteType,
      samples: 0, // Non-MSAA so depth textures work cleanly with GTAOPass/SSRPass
      colorSpace: THREE.LinearSRGBColorSpace,
    });
  } catch {
    composerTarget = new THREE.WebGLRenderTarget(effW, effH, { samples: 0 });
  }

  try {
    composer = new EffectComposer(renderer, composerTarget);

    renderPass = new RenderPass(scene, camera);
    composer.addPass(renderPass);

    // SSRPass BEFORE GTAOPass: in Three r165 SSRPass re-renders into its internal
    // beautyRenderTarget and composites SSR over it, so placing SSR before GTAO
    // preserves BOTH screen-space reflections AND GTAO contact shadows.
    // Keep SSRPass native render target types untouched — mutating texture.type
    // after FBO creation feeds NaN into HalfFloat UnrealBloomPass mip chains.
    if (!gpuInfo.isSoftwareGl) {
      try {
        ssrPass = new SSRPass({
          renderer,
          scene,
          camera,
          width: effW,
          height: effH,
          groundReflector: null,
          selects: [],
        });
        ssrPass.thickness = 0.03;
        ssrPass.maxDistance = 1.5;
        ssrPass.opacity = 0.34;
        ssrPass.fresnel = true;
        ssrPass.distanceAttenuation = true;
        ssrPass.infiniteThick = false;
        ssrPass.bouncing = false;
        ssrPass.blur = true;
        ssrPass.enabled = false; // Enabled once setSsrSelects() receives valid opaque meshes

        composer.addPass(ssrPass);
        hasSsr = true;
      } catch (err) {
        console.warn("[RTX] SSRPass disabled:", err);
        ssrPass = null;
        hasSsr = false;
      }
    }

    if (!gpuInfo.isSoftwareGl) {
      try {
        gtaoPass = new GTAOPass(scene, camera, effW, effH);
        gtaoPass.output = GTAOPass.OUTPUT.Default;
        gtaoPass.blendIntensity = 0.72;
        if (typeof gtaoPass.updateGtaoMaterial === "function") {
          gtaoPass.updateGtaoMaterial({
            radius: 0.32, // 32 mm in Three.js units (SCALE=0.01)
            distanceExponent: 1.8,
            thickness: 0.85,
            scale: 1.0,
            samples: 6,
            distanceFallOff: 1.0,
            screenSpaceRadius: false,
          });
        }
        if (typeof gtaoPass.updatePdMaterial === "function") {
          gtaoPass.updatePdMaterial({
            lumaPhi: 10.0,
            depthPhi: 2.0,
            normalPhi: 3.0,
            radius: 4,
            radiusExponent: 1.0,
            rings: 2,
            samples: 6,
          });
        }
        composer.addPass(gtaoPass);
        hasGtao = true;
      } catch (err) {
        console.warn("[RTX] GTAOPass disabled:", err);
        gtaoPass = null;
        hasGtao = false;
      }
    }

    // GLSL3 HDR sanitize pass immediately before UnrealBloomPass: on D3D11 ANGLE,
    // HLSL fast-math optimizes away GLSL1 `x != x`, whereas GLSL3 `isnan()/isinf()`
    // compiles to real IEEE-754 intrinsics, preventing any NaN/Inf from poisoning
    // UnrealBloomPass's 5-level 1/32 mip blur into black quadrants.
    if (renderer.capabilities?.isWebGL2) {
      try {
        sanitizePass = new ShaderPass(
          new THREE.ShaderMaterial({
            glslVersion: THREE.GLSL3,
            depthTest: false,
            depthWrite: false,
            uniforms: {
              tDiffuse: { value: null },
            },
            vertexShader: /* glsl */ `
              out vec2 vUv;
              void main() {
                vUv = uv;
                gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
              }
            `,
            fragmentShader: /* glsl */ `
              uniform sampler2D tDiffuse;
              in vec2 vUv;
              layout(location = 0) out vec4 fragColor;
              float sanitizeChannel(float v) {
                return (isnan(v) || isinf(v)) ? 0.0 : clamp(v, 0.0, 32.0);
              }
              void main() {
                vec4 c = texture(tDiffuse, vUv);
                fragColor = vec4(
                  sanitizeChannel(c.r),
                  sanitizeChannel(c.g),
                  sanitizeChannel(c.b),
                  1.0
                );
              }
            `,
          })
        );
        composer.addPass(sanitizePass);
      } catch (err) {
        console.warn("[RTX] HDR sanitize pass disabled:", err);
        sanitizePass = null;
      }
    }

    try {
      bloomPass = new UnrealBloomPass(
        new THREE.Vector2(effW, effH),
        0.24, // subtle refined bloom — crisp EZNeo glow without blowing out silver LCD bezel
        0.46, // radius
        1.18  // threshold
      );
      composer.addPass(bloomPass);
      hasBloom = true;
    } catch (err) {
      console.warn("[RTX] UnrealBloomPass disabled:", err);
      bloomPass = null;
      hasBloom = false;
    }

    if (!gpuInfo.isSoftwareGl) {
      try {
        smaaPass = new SMAAPass(effW, effH);
        composer.addPass(smaaPass);
        hasSmaa = true;
      } catch (err) {
        console.warn("[RTX] SMAAPass disabled:", err);
        smaaPass = null;
        hasSmaa = false;
      }
    }

    outputPass = new OutputPass();
    composer.addPass(outputPass);

    // Sync ALL added passes consistently to physical pixel dimensions
    composer.setPixelRatio(pixelRatio);
    composer.setSize(width, height);
  } catch (err) {
    console.warn("[RTX] EffectComposer init failed; falling back to direct WebGLRenderer:", err);
    composer = null;
    ssrPass = null;
    gtaoPass = null;
    bloomPass = null;
    smaaPass = null;
    outputPass = null;
    hasSsr = false;
    hasGtao = false;
    hasBloom = false;
    hasSmaa = false;
  }

  // --- Mode, Auto-PT, Interaction & Path-Tracer State ---
  let requestedMode = readInitialMode();
  let autoPt = false;
  let effectivePathTracing = false;
  let pathTracer = null;
  let ptLoading = false;
  let ptLoadPromise = null;
  let ptFailed = false;
  let ptSceneBuilt = false;
  let ptSceneDirty = true;
  let ptCameraDirty = false;
  let ptMaterialsDirty = false;
  let ptEnvDirty = false;
  let currentSamples = 0;

  let lastMotionTime = performance.now();
  let lastBvhBuildTime = 0;
  let lastReportedSample = -1;
  let disposed = false;

  // Snapshot camera matrices to auto-detect OrbitControls/preset motion
  const lastCamWorld = new THREE.Matrix4().copy(camera.matrixWorld);
  const lastCamProj = new THREE.Matrix4().copy(camera.projectionMatrix);

  function setSsrSelects(meshArray) {
    if (!Array.isArray(meshArray)) {
      ssrSelects = [];
    } else {
      const seen = new Set();
      ssrSelects = [];
      for (const obj of meshArray) {
        if (!obj || !obj.isMesh || seen.has(obj)) continue;
        // Hard-exclude transmissive/transparent acrylic panels & raw shader meshes
        if (isTransmissiveOrTransparent(obj.material)) continue;
        if (isShaderOnlyMaterial(obj.material)) continue;
        seen.add(obj);
        ssrSelects.push(obj);
      }
    }
    if (ssrPass) {
      ssrPass.selects = ssrSelects;
      ssrPass.enabled = !gpuInfo.isSoftwareGl && ssrSelects.length > 0;
    }
  }

  function setNonPhysicalHelpers(objs) {
    nonPhysicalHelpers = Array.isArray(objs) ? objs.filter(Boolean) : [];
    ptSceneDirty = true;
  }

  // Track pointer/wheel interactions on canvas so auto-PT & interactive orbit drop smoothly
  const onUserInteract = () => {
    lastMotionTime = performance.now();
    if (autoPt && requestedMode === "realtime" && effectivePathTracing) {
      effectivePathTracing = false;
      currentSamples = 0;
      lastReportedSample = -1;
      emitStatus("Realtime");
    }
  };
  const interactTarget = container || renderer.domElement;
  if (interactTarget && typeof interactTarget.addEventListener === "function") {
    interactTarget.addEventListener("pointerdown", onUserInteract, { passive: true });
    interactTarget.addEventListener("wheel", onUserInteract, { passive: true });
    interactTarget.addEventListener("touchstart", onUserInteract, { passive: true });
  }

  async function initPathTracer() {
    if (pathTracer) return true;
    if (ptFailed) return false;
    if (ptLoadPromise) return ptLoadPromise;

    ptLoading = true;
    emitStatus("Loading WebGLPathTracer…");

    ptLoadPromise = (async () => {
      try {
        const mod = await import("three-gpu-pathtracer");
        const WebGLPathTracer = mod?.WebGLPathTracer;
        if (typeof WebGLPathTracer !== "function") {
          throw new Error("three-gpu-pathtracer did not export WebGLPathTracer");
        }
        if (disposed) return false;

        const pt = new WebGLPathTracer(renderer);
        pt.bounces = 5;
        pt.transmissiveBounces = 5;
        pt.filterGlossyFactor = 0.35;
        pt.multipleImportanceSampling = true;
        pt.renderToCanvas = true;
        pt.synchronizeRenderSize = true;
        pt.renderScale = 1.0;
        pt.dynamicLowRes = false;
        pt.minSamples = 1;
        pt.renderDelay = 0;
        pt.fadeDuration = 0;

        if (pt.tiles?.set) {
          // (3, 3) tiling keeps GPU duty cycle light and leaves plenty of
          // headroom for concurrent games/apps.
          pt.tiles.set(3, 3);
        }

        pathTracer = pt;
        ptSceneBuilt = false;
        ptSceneDirty = true;
        ptLoading = false;
        emitStatus("Path-tracer ready");
        return true;
      } catch (err) {
        ptLoading = false;
        ptFailed = true;
        console.error("[RTX] Failed to load three-gpu-pathtracer:", err);
        emitStatus(`Path-tracer unavailable: ${err?.message || "load error"}`);
        if (requestedMode === "pathtrace") {
          requestedMode = "realtime";
          effectivePathTracing = false;
        }
        return false;
      } finally {
        ptLoadPromise = null;
      }
    })();

    return ptLoadPromise;
  }

  /**
   * Temporarily hide non-physical helper objects and shader/invalid geometries
   * while `pathTracer.setScene(scene, camera)` bakes the BVH, then restore them
   * immediately so raster fallback frames remain complete.
   */
  function rebuildPathTracerScene() {
    if (!pathTracer) return false;
    // Never interrupt async D3D11/WebGL2 shader compilation with a duplicate setScene()
    if (pathTracer.isCompiling) return false;
    const savedVisibility = [];
    const savedMaterials = [];
    const hideObj = (obj) => {
      if (!obj || !obj.visible) return;
      savedVisibility.push([obj, obj.visible]);
      obj.visible = false;
    };

    try {
      for (const h of nonPhysicalHelpers) {
        hideObj(h);
      }

      scene.traverse((obj) => {
        if (!obj || !obj.visible) return;
        if (
          obj.isLine ||
          obj.isLineSegments ||
          obj.isLineLoop ||
          obj.isPoints ||
          obj.isSprite ||
          obj.isGridHelper ||
          obj.isAxesHelper ||
          obj.isBoxHelper ||
          obj.isDirectionalLightHelper ||
          obj.isSpotLightHelper ||
          obj.isPointLightHelper ||
          obj.isCameraHelper
        ) {
          hideObj(obj);
          return;
        }
        if (obj.isMesh) {
          const geo = obj.geometry;
          const pos = geo?.attributes?.position;
          if (!geo || !pos || pos.count === 0) {
            hideObj(obj);
            return;
          }
          if (isShaderOnlyMaterial(obj.material)) {
            hideObj(obj);
            return;
          }
          if (!geo.attributes.normal && typeof geo.computeVertexNormals === "function") {
            try {
              geo.computeVertexNormals();
            } catch {
              // Ignore unmodifiable geometry
            }
          }

          // three-gpu-pathtracer@0.0.23 StaticGeometryGenerator merges strictly
          // 1 group per mesh (ignoring mesh.geometry.groups) while getMaterials()
          // spreads Array.isArray(mesh.material), shifting every subsequent
          // materialIndex. Collapse multi-material meshes (e.g. V-slot [aluRaw, aluBlack])
          // to a single material for exact 1:1 alignment during setScene().
          if (Array.isArray(obj.material)) {
            savedMaterials.push([obj, obj.material]);
            obj.material = obj.material[1] || obj.material[0];
          }
        }
      });

      camera.updateMatrixWorld(true);
      scene.updateMatrixWorld(true);

      // three-gpu-pathtracer@0.0.23 never clears _generator.geometry.groups
      // between setScene() calls (including the constructor's initial dummy scene).
      pathTracer._generator?.geometry?.clearGroups?.();

      pathTracer.setScene(scene, camera);
      lastCamWorld.copy(camera.matrixWorld);
      lastCamProj.copy(camera.projectionMatrix);
      lastBvhBuildTime = performance.now();
      ptSceneBuilt = true;
      ptSceneDirty = false;
      ptCameraDirty = false;
      ptMaterialsDirty = false;
      ptEnvDirty = false;
      currentSamples = 0;
      lastReportedSample = -1;
      return true;
    } catch (err) {
      console.error("[RTX] pathTracer.setScene() failed:", err);
      emitStatus(`Path-trace build error: ${err?.message || "unknown"}`);
      ptSceneDirty = true;
      return false;
    } finally {
      for (let i = savedMaterials.length - 1; i >= 0; i--) {
        const [obj, origMat] = savedMaterials[i];
        obj.material = origMat;
      }
      for (let i = savedVisibility.length - 1; i >= 0; i--) {
        const [obj, wasVisible] = savedVisibility[i];
        obj.visible = wasVisible;
      }
    }
  }

  function renderRealtimeFrame() {
    if (composer) {
      try {
        composer.render();
        return;
      } catch (err) {
        console.warn("[RTX] EffectComposer render error; falling back to WebGLRenderer:", err);
        // Disable heavy passes once if a runtime shader/target issue occurs
        if (ssrPass) ssrPass.enabled = false;
        if (gtaoPass) gtaoPass.enabled = false;
        try {
          renderer.render(scene, camera);
        } catch (err2) {
          console.error("[RTX] Direct renderer fallback failed:", err2);
        }
        return;
      }
    }
    renderer.render(scene, camera);
  }

  function syncCameraMotion() {
    camera.updateMatrixWorld();
    const moved =
      matricesDiffer(camera.matrixWorld, lastCamWorld) ||
      matricesDiffer(camera.projectionMatrix, lastCamProj);
    if (moved) {
      lastCamWorld.copy(camera.matrixWorld);
      lastCamProj.copy(camera.projectionMatrix);
      lastMotionTime = performance.now();
      ptCameraDirty = true;
      if (effectivePathTracing) {
        currentSamples = 0;
        lastReportedSample = -1;
      }
    }
    return moved;
  }

  function markDirty(reason = "scene") {
    lastMotionTime = performance.now();
    if (reason === "camera") {
      ptCameraDirty = true;
    } else if (reason === "material" || reason === "materials") {
      ptMaterialsDirty = true;
    } else if (reason === "env" || reason === "environment") {
      ptEnvDirty = true;
    } else {
      ptSceneDirty = true;
    }

    if (effectivePathTracing) {
      currentSamples = 0;
      lastReportedSample = -1;
    }
  }

  function setMode(nextMode) {
    let target = "realtime";
    if (nextMode === "fast" || nextMode === "off") target = "fast";
    else if (nextMode === "pathtrace") target = "pathtrace";
    requestedMode = target;
    if (target === "fast") {
      effectivePathTracing = false;
      currentSamples = 0;
      lastReportedSample = -1;
      emitStatus("RTX OFF (Turbo)");
      return;
    }
    if (target === "realtime") {
      effectivePathTracing = false;
      currentSamples = 0;
      lastReportedSample = -1;
      emitStatus("Realtime RTX");
      return;
    }

    ptFailed = false;
    ptSceneDirty = true;
    lastMotionTime = performance.now() - MOTION_SETTLE_MS; // Start converging immediately when still
    initPathTracer().then((ok) => {
      if (ok && requestedMode === "pathtrace" && !disposed) {
        emitStatus("Path-Tracing (BVH)…");
      }
    });
  }

  function toggleRtx() {
    setMode(requestedMode === "fast" ? "realtime" : "fast");
    return requestedMode;
  }

  function togglePathTrace() {
    setMode(requestedMode === "pathtrace" ? "realtime" : "pathtrace");
    return requestedMode;
  }

  function setAutoPt(enabled) {
    autoPt = Boolean(enabled);
    if (!autoPt && requestedMode === "realtime" && effectivePathTracing) {
      effectivePathTracing = false;
      currentSamples = 0;
      lastReportedSample = -1;
    }
    emitStatus(autoPt ? "Auto Path-Trace ON" : "Auto Path-Trace OFF");
  }

  function resize(w, h) {
    width = Math.max(1, Math.floor(w || container?.clientWidth || window.innerWidth || 1280));
    height = Math.max(1, Math.floor(h || container?.clientHeight || window.innerHeight || 720));
    pixelRatio = Math.min(renderer.getPixelRatio() || window.devicePixelRatio || 1, MAX_PIXEL_RATIO);

    renderer.setSize(width, height);

    // Let EffectComposer resize all passes using physical pixelRatio-scaled dimensions;
    // do NOT override individual passes with unscaled CSS (width, height).
    if (composer) {
      try {
        composer.setPixelRatio(pixelRatio);
        composer.setSize(width, height);
      } catch (err) {
        console.warn("[RTX] composer.setSize failed:", err);
      }
    }
    if (pathTracer) {
      try {
        if (typeof pathTracer.updateCamera === "function") pathTracer.updateCamera();
        if (typeof pathTracer.reset === "function") pathTracer.reset();
        currentSamples = 0;
        lastReportedSample = -1;
        lastMotionTime = performance.now();
      } catch {
        ptSceneDirty = true;
      }
    }
  }

  function render() {
    if (disposed) return;

    // Turbo / RTX OFF: direct single-pass WebGL render (skips SSR, GTAO, Bloom, SMAA, Auto-PT)
    if (requestedMode === "fast") {
      effectivePathTracing = false;
      renderer.render(scene, camera);
      return;
    }

    const now = performance.now();
    syncCameraMotion();
    const idleMs = now - lastMotionTime;

    const shouldPt =
      (requestedMode === "pathtrace" && idleMs >= MOTION_SETTLE_MS) ||
      (requestedMode === "realtime" && autoPt && idleMs >= AUTO_PT_IDLE_MS);

    if (shouldPt) {
      if (!pathTracer) {
        if (!ptLoading && !ptFailed) {
          initPathTracer();
        }
        effectivePathTracing = false;
        renderRealtimeFrame();
        return;
      }

      // Wait cleanly while three-gpu-pathtracer compiles shaders asynchronously
      if (pathTracer.isCompiling) {
        effectivePathTracing = true;
        if (lastReportedSample !== -2) {
          lastReportedSample = -2;
          emitStatus("COMPILING…", { isCompiling: true });
        }
        renderRealtimeFrame();
        return;
      }

      // Build or update BVH/materials/env/camera before tracing
      let ready = ptSceneBuilt;
      if (!ptSceneBuilt || ptSceneDirty) {
        if (!ptSceneBuilt || now - lastBvhBuildTime >= BVH_REBUILD_MIN_INTERVAL_MS) {
          ready = rebuildPathTracerScene();
        } else {
          // Throttled rebuild window — show smooth realtime frame until next tick
          effectivePathTracing = false;
          renderRealtimeFrame();
          return;
        }
      } else {
        try {
          if (ptEnvDirty) {
            if (typeof pathTracer.updateEnvironment === "function") {
              pathTracer.updateEnvironment();
            } else {
              ready = rebuildPathTracerScene();
            }
            ptEnvDirty = false;
            currentSamples = 0;
          }
          if (ptMaterialsDirty && ready) {
            if (typeof pathTracer.updateMaterials === "function") {
              pathTracer.updateMaterials();
            } else {
              ready = rebuildPathTracerScene();
            }
            ptMaterialsDirty = false;
            currentSamples = 0;
          }
          if (ptCameraDirty && ready) {
            if (typeof pathTracer.updateCamera === "function") {
              pathTracer.updateCamera();
            }
            ptCameraDirty = false;
            currentSamples = 0;
          }
        } catch (err) {
          console.warn("[RTX] Path-tracer incremental update failed; rebuilding BVH:", err);
          ready = rebuildPathTracerScene();
        }
      }

      if (!ready) {
        effectivePathTracing = false;
        renderRealtimeFrame();
        return;
      }

      if (pathTracer.isCompiling) {
        effectivePathTracing = true;
        if (lastReportedSample !== -2) {
          lastReportedSample = -2;
          emitStatus("COMPILING…", { isCompiling: true });
        }
        renderRealtimeFrame();
        return;
      }

      effectivePathTracing = true;
      // Hard-cap accumulation at MAX_PT_SAMPLES so GPU drops to 0% idle once converged
      if (currentSamples >= MAX_PT_SAMPLES) {
        if (lastReportedSample !== -3) {
          lastReportedSample = -3;
          emitStatus(`CONVERGED • ${MAX_PT_SAMPLES} SPP`, { converged: true });
        }
        return;
      }
      try {
        pathTracer.renderSample();
        const rawSamples = Number(pathTracer.samples);
        currentSamples = Number.isFinite(rawSamples) ? Math.floor(rawSamples) : currentSamples + 1;
        if (currentSamples >= MAX_PT_SAMPLES) {
          currentSamples = MAX_PT_SAMPLES;
          if (lastReportedSample !== -3) {
            lastReportedSample = -3;
            emitStatus(`CONVERGED • ${MAX_PT_SAMPLES} SPP`, { converged: true });
          }
        } else if (currentSamples !== lastReportedSample) {
          lastReportedSample = currentSamples;
          emitStatus(`PT ${currentSamples} SPP`);
        }
      } catch (err) {
        console.error("[RTX] pathTracer.renderSample() failed:", err);
        effectivePathTracing = false;
        ptFailed = true;
        emitStatus(`Path-trace error: ${err?.message || "fallback to realtime"}`);
        renderRealtimeFrame();
      }
      return;
    }

    // Active motion or realtime mode — crisp 60-120 FPS raster
    if (effectivePathTracing) {
      effectivePathTracing = false;
      currentSamples = 0;
      lastReportedSample = -1;
      emitStatus(requestedMode === "pathtrace" ? "Orbiting (Realtime)" : "Realtime RTX");
    }
    renderRealtimeFrame();
  }

  function captureScreenshot(filename) {
    const modeTag = requestedMode === "fast"
      ? "fast"
      : (effectivePathTracing ? `pt-${currentSamples}spp` : "rtx");
    const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    const outName = filename || `necroclaw-${modeTag}-${stamp}.png`;

    // Render synchronously right before grabbing WebGL backbuffer in the same tick
    try {
      if (requestedMode === "fast") {
        renderer.render(scene, camera);
      } else if (effectivePathTracing && pathTracer && !pathTracer.isCompiling) {
        pathTracer.renderSample();
        const rawSamples = Number(pathTracer.samples);
        if (Number.isFinite(rawSamples)) currentSamples = Math.floor(rawSamples);
      } else {
        renderRealtimeFrame();
      }
    } catch (err) {
      console.warn("[RTX] Screenshot synchronous render error:", err);
    }

    const canvas = renderer.domElement;
    if (!canvas) return false;

    try {
      if (typeof canvas.toBlob === "function") {
        canvas.toBlob((blob) => {
          if (blob) {
            triggerPngDownload(blob, outName);
            emitStatus(`Saved ${outName}`);
          }
        }, "image/png");
        return true;
      }
    } catch (err) {
      console.warn("[RTX] toBlob failed, trying toDataURL:", err);
    }

    try {
      const dataUrl = canvas.toDataURL("image/png");
      triggerPngDownload(dataUrlToBlob(dataUrl), outName);
      emitStatus(`Saved ${outName}`);
      return true;
    } catch (err) {
      console.error("[RTX] Screenshot capture failed:", err);
      emitStatus("Screenshot failed");
      return false;
    }
  }

  function dispose() {
    if (disposed) return;
    disposed = true;

    if (interactTarget && typeof interactTarget.removeEventListener === "function") {
      interactTarget.removeEventListener("pointerdown", onUserInteract);
      interactTarget.removeEventListener("wheel", onUserInteract);
      interactTarget.removeEventListener("touchstart", onUserInteract);
    }

    if (pathTracer) {
      try {
        if (typeof pathTracer.dispose === "function") pathTracer.dispose();
      } catch {
        // three-gpu-pathtracer@0.0.23 can throw on internal quad dispose
      }
      pathTracer = null;
    }

    try {
      ssrPass?.dispose?.();
    } catch {
      // Ignore
    }
    try {
      gtaoPass?.dispose?.();
    } catch {
      // Ignore
    }
    try {
      sanitizePass?.dispose?.();
    } catch {
      // Ignore
    }
    try {
      bloomPass?.dispose?.();
    } catch {
      // Ignore
    }
    try {
      smaaPass?.dispose?.();
    } catch {
      // Ignore
    }
    try {
      outputPass?.dispose?.();
    } catch {
      // Ignore
    }
    try {
      composerTarget?.dispose?.();
    } catch {
      // Ignore
    }
    try {
      composer?.dispose?.();
    } catch {
      // Ignore
    }
  }

  // Kick off immediately if URL requested `?mode=pathtrace`
  if (requestedMode === "pathtrace") {
    lastMotionTime = performance.now() - MOTION_SETTLE_MS;
    initPathTracer();
  } else if (requestedMode === "fast") {
    emitStatus("RTX OFF (Turbo)");
  } else {
    emitStatus(gpuInfo.isSoftwareGl ? "Software GL (lite post)" : "Realtime RTX ready");
  }

  return {
    getMode: () => requestedMode,
    setMode,
    toggleRtx,
    togglePathTrace,
    isRtxEnabled: () => requestedMode !== "fast",
    setAutoPt,
    isAutoPt: () => autoPt,
    isPathTracing: () => effectivePathTracing,
    getSamples: () => currentSamples,
    getMaxSamples: () => MAX_PT_SAMPLES,
    getGpuName: () => gpuInfo.gpuName,
    getGpuInfo: () => ({
      ...gpuInfo,
      hasGtao,
      hasSsr,
      hasBloom,
      hasSmaa,
      hasPathTracer: Boolean(pathTracer),
    }),
    setSsrSelects,
    setNonPhysicalHelpers,
    markDirty,
    initPathTracer,
    resize,
    render,
    captureScreenshot,
    dispose,
  };
}
