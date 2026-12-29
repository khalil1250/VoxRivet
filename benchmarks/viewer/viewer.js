"use strict";
const $ = (s) => document.querySelector(s),
  modes = ["Textured", "Wireframe", "Clay", "Normals", "Defects", "Blender"];
let selected,
  mode = 0,
  yaw = 0,
  pitch = 0,
  drag;
const zoom = $("#zoom"),
  view = $("#view"),
  subject = $("#subject");
const number = (n, d = 0) => (n == null ? "—" : n.toLocaleString("en-US", { maximumFractionDigits: d }));
const pct = (x) => (x == null ? "—" : number(x * 100, 4) + " %");
function options(el, items) {
  el.replaceChildren(...items.map(([id, text]) => new Option(text, id)));
}
const loads = new Map();
window.registerGLB = (key, b64, edges) =>
  loads.get(key)?.resolve({ buffer: Uint8Array.from(atob(b64), (c) => c.charCodeAt(0)).buffer, edges });
function loadBinary(key) {
  if (loads.has(key)) return loads.get(key).promise;
  // Classic local scripts work under file:// without a server or external modules.
  const item = {};
  item.promise = new Promise((resolve, reject) => {
    item.resolve = resolve;
    const script = document.createElement("script");
    script.src = key + "/payload.js";
    script.onerror = () => {
      reject(Error("Missing 3D file"));
      script.remove();
      loads.delete(key);
    };
    script.onload = () => {
      script.remove();
      loads.delete(key);
    };
    document.head.append(script);
  });
  loads.set(key, item);
  return item.promise;
}
const vertex = `#version 300 es
layout(location=0) in vec3 p;
layout(location=1) in vec3 n;
layout(location=2) in vec2 uv;
layout(location=3) in vec4 t;
uniform vec4 angles;
uniform vec2 scale;
out vec3 N,T;
out float signT;
out vec2 v;
vec3 rotate(vec3 a){
  float cx=angles.x,sx=angles.y,cy=angles.z,sy=angles.w;
  vec3 b=vec3(cy*a.x+sy*a.z,a.y,-sy*a.x+cy*a.z);
  return vec3(b.x,cx*b.y-sx*b.z,sx*b.y+cx*b.z);
}
void main(){
  vec3 q=rotate(p);
  gl_Position=vec4(q.xy*scale,-.8*q.z,1.);
  N=rotate(n);T=rotate(t.xyz);signT=t.w;v=uv;
}`;
const fragment = `#version 300 es
precision highp float;
in vec3 N,T;in float signT;in vec2 v;
out vec4 outColor;
uniform int mode;
uniform sampler2D albedo,orm,normals;
void main(){
  if(mode==5){outColor=vec4(.02,.17,.19,1);return;}
  if(mode==6){outColor=vec4(.96,.15,.035,1);return;}
  vec3 n=normalize(N);
  if(mode==3){outColor=vec4(n*.5+.5,1.);return;}
  vec3 c=vec3(.55,.59,.56);
  float occlusion=1.,rough=.75,metal=0.;
  if(mode==0){
    vec3 t=normalize(T-n*dot(T,n));
    n=normalize(mat3(t,cross(n,t)*signT,n)*(texture(normals,v).xyz*2.-1.));
    c=pow(texture(albedo,v).rgb,vec3(2.2));
    vec3 m=texture(orm,v).rgb;occlusion=m.r;rough=m.g;metal=m.b;
  }
  if(!gl_FrontFacing)n=-n;
  vec3 light=normalize(vec3(-.6,.85,.85));
  float diffuse=max(0.,dot(n,light));
  float spec=pow(max(0.,dot(n,normalize(light+vec3(0,0,1)))),mix(90.,4.,rough));
  vec3 lit=c*(.48+.65*diffuse)*mix(.65,1.,occlusion)+mix(vec3(.05),c,metal)*spec*(1.-rough);
  outColor=vec4(pow(lit,vec3(1./2.2)),1.);
}`;
function renderer(canvas) {
  const gl = canvas.getContext("webgl2", { antialias: true, alpha: true });
  if (!gl) throw Error("WebGL 2 unavailable. Select Blender.");
  const program = gl.createProgram();
  for (const [kind, src] of [
    [gl.VERTEX_SHADER, vertex],
    [gl.FRAGMENT_SHADER, fragment],
  ]) {
    const sh = gl.createShader(kind);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(sh));
    gl.attachShader(program, sh);
  }
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  const uniform = (k) => gl.getUniformLocation(program, k);
  gl.enable(gl.DEPTH_TEST);
  const buffers = [],
    textures = [];
  function buffer(data, target = gl.ARRAY_BUFFER) {
    let b = gl.createBuffer();
    buffers.push(b);
    gl.bindBuffer(target, b);
    gl.bufferData(target, data, gl.STATIC_DRAW);
    return b;
  }
  function attribute(i, b, width) {
    gl.bindBuffer(gl.ARRAY_BUFFER, b);
    gl.vertexAttribPointer(i, width, gl.FLOAT, false, 0, 0);
    gl.enableVertexAttribArray(i);
  }
  let draw = () => {};
  function clear() {
    buffers.forEach((b) => gl.deleteBuffer(b));
    textures.forEach((t) => gl.deleteTexture(t));
    buffers.length = textures.length = 0;
    draw = () => {};
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
  }
  async function prepare({ buffer: bin, edges }, valid) {
    const dv = new DataView(bin),
      len = dv.getUint32(12, true);
    const doc = JSON.parse(new TextDecoder().decode(new Uint8Array(bin, 20, len)));
    const prim = doc.meshes[0].primitives[0],
      attr = prim.attributes;
    const start = (v) => 28 + len + (v.byteOffset || 0);
    function access(i, w) {
      const a = doc.accessors[i],
        v = doc.bufferViews[a.bufferView];
      const Type = { 5126: Float32Array, 5125: Uint32Array, 5123: Uint16Array, 5121: Uint8Array }[
        a.componentType
      ];
      return new Type(bin, start(v) + (a.byteOffset || 0), w * a.count);
    }
    const mat = doc.materials[prim.material],
      pbr = mat.pbrMetallicRoughness;
    const images = await Promise.all(
      [pbr.baseColorTexture, pbr.metallicRoughnessTexture, mat.normalTexture].map((slot) => {
        const im = doc.images[doc.textures[slot.index].source],
          v = doc.bufferViews[im.bufferView];
        return createImageBitmap(
          new Blob([new Uint8Array(bin, start(v), v.byteLength)], { type: im.mimeType }),
          { colorSpaceConversion: "none" },
        );
      }),
    );
    if (!valid()) {
      images.forEach((img) => img.close());
      return;
    }
    clear();
    images.forEach((img, i) => {
      const tex = gl.createTexture();
      textures.push(tex);
      gl.activeTexture(gl.TEXTURE0 + i);
      gl.bindTexture(gl.TEXTURE_2D, tex);
      gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, img);
      img.close();
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      gl.generateMipmap(gl.TEXTURE_2D);
      gl.uniform1i(uniform(["albedo", "orm", "normals"][i]), i);
    });
    const pos = buffer(access(attr.POSITION, 3)),
      f = new Uint32Array(access(prim.indices, 1));
    attribute(1, buffer(access(attr.NORMAL, 3)), 3);
    attribute(2, buffer(access(attr.TEXCOORD_0, 2)), 2);
    attribute(3, buffer(access(attr.TANGENT, 4)), 4);
    const lines = new Uint32Array(f.length * 2);
    for (let i = 0; i < f.length; i++) {
      lines[2 * i] = f[i];
      lines[2 * i + 1] = f[i % 3 === 2 ? i - 2 : i + 1];
    }
    const solid = buffer(f, gl.ELEMENT_ARRAY_BUFFER),
      wire = buffer(lines, gl.ELEMENT_ARRAY_BUFFER);
    const bad = buffer(new Float32Array(edges.flat(2)));
    draw = () => {
      if (mode === 5) return;
      const dpr = Math.min(2, devicePixelRatio);
      const w = Math.round(canvas.clientWidth * dpr),
        h = Math.round(canvas.clientHeight * dpr);
      if (!w || !h) return;
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      gl.viewport(0, 0, w, h);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      gl.uniform4f(uniform("angles"), Math.cos(pitch), Math.sin(pitch), Math.cos(yaw), Math.sin(yaw));
      let scale = 1.68 * zoom.value * Math.min(w, h);
      gl.uniform2f(uniform("scale"), scale / w, scale / h);
      attribute(0, pos, 3);
      gl.uniform1i(uniform("mode"), mode);
      gl.enable(gl.POLYGON_OFFSET_FILL);
      gl.polygonOffset(1, 1);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, solid);
      gl.drawElements(gl.TRIANGLES, f.length, gl.UNSIGNED_INT, 0);
      gl.disable(gl.POLYGON_OFFSET_FILL);
      if (mode === 1) {
        gl.uniform1i(uniform("mode"), 5);
        gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, wire);
        gl.drawElements(gl.LINES, lines.length, gl.UNSIGNED_INT, 0);
      }
      if (mode === 4 && edges.length) {
        // Disable the other arrays to keep line endpoints independent of mesh indices.
        for (let i = 1; i <= 3; i++) gl.disableVertexAttribArray(i);
        gl.disable(gl.DEPTH_TEST);
        gl.uniform1i(uniform("mode"), 6);
        attribute(0, bad, 3);
        gl.drawArrays(gl.LINES, 0, edges.length * 2);
        gl.enable(gl.DEPTH_TEST);
        for (let i = 1; i <= 3; i++) gl.enableVertexAttribArray(i);
      }
    };
  }
  return { prepare, clear, draw: () => draw() };
}
const panels = ["I", "II"].map((id) => {
  const el = $("#panel").content.firstElementChild.cloneNode(true);
  $("aside").before(el);
  el.querySelector("strong").textContent = id;
  const canvas = el.querySelector("canvas"),
    sel = el.querySelector("select");
  sel.setAttribute("aria-label", "Configuration " + id);
  sel.onchange = () => refresh();
  canvas.onpointerdown = (e) => {
    canvas.setPointerCapture(e.pointerId);
    drag = [e.clientX, e.clientY, yaw, pitch];
  };
  canvas.onpointermove = (e) => {
    if (!drag || !canvas.hasPointerCapture(e.pointerId)) return;
    yaw = drag[2] + (e.clientX - drag[0]) * 0.009;
    pitch = drag[3] + (e.clientY - drag[1]) * 0.009;
    view.value = "";
    paint();
  };
  canvas.onpointerup = canvas.onpointercancel = () => {
    drag = null;
  };
  canvas.onwheel = (e) => {
    e.preventDefault();
    zoom.value = +zoom.value * Math.exp(-e.deltaY * 0.001);
    paint();
  };
  return { el, canvas, sel };
});
function paint() {
  panels.forEach((p) => p.renderer?.draw());
}
function setMode(m) {
  mode = m;
  document.querySelectorAll("nav button").forEach((el, i) => el.classList.toggle("active", i === m));
  if (m === 5 && !view.value) view.value = "front";
  zoom.disabled = m === 5;
  $("#hint").textContent =
    m === 5
      ? "Six Blender renders under the same lighting."
      : "Drag to rotate both models. Scroll to zoom.";
  $("#legend").textContent =
    m === 4
      ? "Red marks open or non-manifold edges, conflicting orientations and invalid faces. Up to 4,096 segments are shown."
      : m === 0
        ? "WebGL preview with color, normal and ORM maps. Select Blender for reference renders."
        : "";
  refresh();
}
modes.forEach((name, i) => {
  const b = document.createElement("button");
  b.textContent = name;
  b.onclick = () => setMode(i);
  $("#modes").append(b);
});
const metrics = [
  ["Source triangles", (r) => number(r.before?.triangles)],
  ["Triangles after remeshing", (r) => number(r.after?.remeshed.triangles)],
  ["Triangles after decimation", (r) => number(r.after?.triangles)],
  ["Non-manifold edges before UV unwrapping", (r) => number(r.after?.non_manifold_edges)],
  ["Triangles", (r) => number(r.e.triangles)],
  ["Geometric vertices", (r) => number(r.e.geometric_vertices)],
  ["GLB vertices", (r) => number(r.e.vertices)],
  ["Extra seam vertices", (r) => number(r.e.uv?.seam_vertices)],
  ["Components", (r) => number(r.e.components)],
  ["Non-manifold edges (> 2 faces)", (r) => number(r.e.non_manifold_edges)],
  ["Open edges", (r) => number(r.e.open_edges)],
  ["Inconsistent edge winding", (r) => number(r.e.inconsistent_edges)],
  ["Degenerate / duplicate faces", (r) => r.e.degenerate_faces + " / " + r.e.duplicate_faces],
  ["Intersecting pairs · Blender", (r) => number(r.intersections)],
  ["Watertight by edge count", (r) => (r.e.watertight ? "Yes" : "No")],
  [
    "Possible nested shell",
    (r) =>
      r.e.internal_surfaces.detected == null
        ? "—"
        : r.e.internal_surfaces.detected
          ? "Possible"
          : "None detected",
  ],
  ["Silhouette · Mean IoU across six views", (r) => pct(r.silhouette?.mean_iou)],
  ["Silhouette · Minimum IoU", (r) => pct(r.silhouette?.minimum_iou)],
  ["P95 distance, decimated → source (% of cube size)", (r) => pct(r.dev?.final_to_source.p95)],
  ["P95 distance, source → decimated (% of cube size)", (r) => pct(r.dev?.source_to_final.p95)],
  ["Change in X / Y / Z (%)", (r) => r.change?.map((v) => number(v, 2)).join(" / ") || "—"],
  ["UV coverage", (r) => pct(r.e.uv?.coverage)],
  ["UV overlap", (r) => pct(r.e.uv?.overlap)],
  ["Mean seam RGB difference / 255", (r) => number(r.e.uv?.seam_rgb?.mean, 2)],
  ["Seam RGB difference, 8× smaller atlas", (r) => number(r.e.uv?.seam_rgb?.mip3_mean, 2)],
  ["Nearest voxel color difference / 255", (r) => number(r.projection?.base_color, 2)],
  ["Flipped V control / 255", (r) => number(r.projection?.flipped_v_control, 2)],
  [
    "Nearest voxel metallic / roughness difference",
    (r) => number(r.projection?.metallic, 2) + " / " + number(r.projection?.roughness, 2),
  ],
  ["Texture / padding (px)", (r) => r.params.texture + " / " + r.params.padding],
  ["PBR · Valid channels", (r) => Object.values(r.e.textures).filter((t) => t.valid).length + " / 4"],
  ["Knee test · Unweighted vertices", (r) => number(r.weights?.unweighted)],
  [
    "Knee test · Compressed / stretched edges",
    (r) => number(r.weights?.collapsed_edges) + " / " + number(r.weights?.stretched_edges),
  ],
  ["Shared generation (s)", (r) => number(r.source_seconds, 2)],
  ["Shared generation peak VRAM (MiB)", (r) => number(r.source_peak_mib)],
  ["Processing (s) · total for rig6", (r) => number(r.seconds, 2)],
  ["Processing peak VRAM (MiB)", (r) => number(r.gpu_peak_mib)],
];
async function update(p, r) {
  const el = p.el,
    key = selected.id + "/" + r.label,
    still = el.querySelector("img"),
    fail = el.querySelector(".fail");
  el.querySelector(".dl").href = key + "/model.glb";
  el.querySelector(".dl").download = selected.id + "-" + r.label + ".glb";
  el.querySelector(".report").href = key + "/report.json";
  el.querySelector(".bottom span").textContent =
    number(r.e.triangles) + " triangles · " + number(r.e.non_manifold_edges) + " non-manifold edges";
  p.canvas.hidden = mode === 5;
  still.hidden = mode !== 5;
  fail.hidden = true;
  if (mode === 5) {
    if (r.rendered) still.src = key + "/" + (view.value || "front") + ".png";
    else {
      still.hidden = true;
      fail.hidden = false;
      fail.textContent = "Renders unavailable";
    }
    return;
  }
  if (p.key === key) {
    p.renderer?.draw();
    return;
  }
  p.key = key;
  p.ready = null;
  try {
    p.renderer ??= renderer(p.canvas);
    p.renderer.clear();
    const bin = await loadBinary(key);
    if (key !== p.key) return;
    await p.renderer.prepare(bin, () => p.key === key);
    if (key !== p.key) return;
    p.renderer.draw();
    p.ready = key;
  } catch (e) {
    if (p.key === key) {
      p.key = null;
      fail.textContent = e.message;
      fail.hidden = false;
    }
  }
}
function refresh() {
  const pair = panels.map((p) => selected.results.find((r) => r.label === p.sel.value));
  panels.forEach((p, i) => {
    update(p, pair[i]);
    $(i ? "#r" : "#l").textContent = pair[i].title;
  });
  const shared = pair[0].source && pair[0].source === pair[1].source;
  $("#origin").textContent = shared
    ? "Same TRELLIS.2 decode, with identical geometry and PBR voxels."
    : "Historical comparison with separate decodes of the same image and seed.";
  $("#status").textContent = pair
    .map(
      (r) =>
        r.title +
        " · " +
        (r.warnings.length
          ? r.warnings.length + " warning" + (r.warnings.length === 1 ? "" : "s")
          : "no warnings"),
    )
    .join("     /     ");
  $("tbody").replaceChildren(
    ...metrics.map(([key, get]) => {
      let tr = document.createElement("tr");
      for (const value of [key, ...pair.map(get)]) tr.insertCell().textContent = value;
      return tr;
    }),
  );
}
function choose() {
  selected = catalog[subject.selectedIndex];
  $("#counter").textContent = subject.selectedIndex + 1 + " / " + catalog.length;
  $("#ref").src = $("#original").href = selected.id + "/reference.png";
  $("#name").textContent = selected.name;
  $("#details").textContent =
    selected.category + " · seed " + selected.seed + " · " + selected.results.length + " variants";
  panels.forEach((p, i) => {
    const prior = p.sel.value;
    options(
      p.sel,
      selected.results.map((r) => [r.label, r.title]),
    );
    const labels = selected.results.map((r) => r.label);
    const preferred = i ? "C" : "D";
    p.sel.value = labels.includes(prior)
      ? prior
      : labels.includes(preferred)
        ? preferred
        : labels[Math.min(i, labels.length - 1)];
  });
  yaw = pitch = 0;
  zoom.value = 1;
  view.value = mode === 5 ? "front" : "";
  setMode(mode);
}
view.onchange = () => {
  if (!view.value && mode === 5) {
    setMode(0);
    return;
  }
  [yaw, pitch] = {
    front: [0, 0],
    back: [Math.PI, 0],
    left: [Math.PI / 2, 0],
    right: [-Math.PI / 2, 0],
    three_quarter: [-0.637, 0.274],
    top: [Math.PI, Math.PI / 2],
  }[view.value] || [0, 0];
  refresh();
};
$("#reset").onclick = () => {
  view.value = mode === 5 ? "front" : "";
  zoom.value = 1;
  view.onchange();
};
zoom.oninput = paint;
window.onresize = paint;
options(
  subject,
  catalog.map((obj) => [obj.id, obj.name + " · " + obj.category]),
);
subject.onchange = choose;
for (const [id, d] of [
  ["prev", -1],
  ["next", 1],
])
  $("#" + id).onclick = () => {
    subject.selectedIndex = (subject.selectedIndex + d + catalog.length) % catalog.length;
    choose();
  };
choose();
