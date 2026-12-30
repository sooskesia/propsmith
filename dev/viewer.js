import * as T from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
const box = document.getElementById("view"), empty = document.getElementById("empty");
try {
  const r = new T.WebGLRenderer({ antialias: true });
  r.setPixelRatio(Math.min(devicePixelRatio, 2));
  r.toneMapping = T.ACESFilmicToneMapping; r.shadowMap.enabled = true;
  box.prepend(r.domElement);
  const scene = new T.Scene(); scene.background = new T.Color(0x24272b);
  scene.environment = new T.PMREMGenerator(r).fromScene(new RoomEnvironment(), 0.04).texture;
  scene.environmentIntensity = 0.45;
  const sun = new T.DirectionalLight(0xffffff, 1.8); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); scene.add(sun, sun.target);
  const ground = new T.Mesh(new T.PlaneGeometry(1, 1).rotateX(-Math.PI / 2), new T.ShadowMaterial({ opacity: 0.35 })); ground.receiveShadow = true; scene.add(ground);
  const cam = new T.PerspectiveCamera(35, 1, 0.001, 1000), ctl = new OrbitControls(cam, r.domElement); ctl.enableDamping = true;
  let model, project = "", wire = false, turn = 0;
  const paint = () => model?.traverse(o => { if (o.isMesh) for (const m of [].concat(o.material)) m.wireframe = wire; });
  window.setWire = v => { wire = v; paint(); };
  const drop = () => { if (!model) return; scene.remove(model); model.traverse(o => { if (o.isMesh) { o.geometry.dispose(); [].concat(o.material).forEach(m => { for (const k in m) if (m[k]?.isTexture) m[k].dispose(); m.dispose(); }); } }); model = null; };
  window.showModel = async (url, name) => {
    const me = ++turn;
    if (!url) { drop(); return; }
    try {
      const g = await new GLTFLoader().loadAsync(url);
      if (me !== turn) return;
      drop(); model = g.scene; model.traverse(o => { if (o.isMesh) o.castShadow = o.receiveShadow = true; }); scene.add(model); paint();
      const b = new T.Box3().setFromObject(model), c = b.getCenter(new T.Vector3()), s = b.getSize(new T.Vector3()).length();
      ground.position.y = b.min.y; ground.scale.setScalar(s * 20);
      sun.target.position.copy(c); sun.position.copy(c).add(new T.Vector3(1, 2, 1.4).multiplyScalar(s));
      Object.assign(sun.shadow.camera, { left: -s, right: s, top: s, bottom: -s, near: s / 100, far: s * 6 }); sun.shadow.camera.updateProjectionMatrix(); sun.shadow.normalBias = s / 1000;
      if (name !== project) { project = name; cam.near = s / 200; cam.far = s * 50; cam.updateProjectionMatrix(); ctl.target.copy(c); cam.position.copy(c).add(new T.Vector3(1, 0.7, 1.4).normalize().multiplyScalar(s * 1.7)); }
      box.dataset.loaded = name;
    } catch (e) { console.error(e); }
  };
  const size = () => { r.setSize(box.clientWidth, box.clientHeight); cam.aspect = box.clientWidth / box.clientHeight; cam.updateProjectionMatrix(); };
  new ResizeObserver(size).observe(box); size();
  r.setAnimationLoop(() => { ctl.update(); r.render(scene, cam); });
} catch (e) { console.error(e); empty.textContent = "This browser can't show 3D. The pictures below still work."; }
