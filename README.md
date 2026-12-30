# Propsmith

Describe a prop. Get a painted, game-ready 3D model.

![A worn oil barrel made with Propsmith](docs/barrel.png)

You type "200 litre steel oil barrel, dark blue paint, two raised ribs". An AI plans the parts, writes Blender scripts, looks at its own renders and fixes its mistakes. Then Propsmith adds wear, rust and dirt, bakes everything into textures, and saves a `.glb` that Godot, Unity, Unreal and Three.js can use.

It runs on your own computer. You only need a DeepSeek API key, and a typical prop costs a few cents.

## Set it up

1. **Download** this project (green **Code** button > **Download ZIP**) and extract it.
2. **Start it.** On Windows, double-click `start.bat`. On Mac or Linux, run `sh start.sh` in the folder.
3. **Paste your API key** on the page that opens. Make one at [platform.deepseek.com](https://platform.deepseek.com) and add a little credit.

You don't need to install Blender or Python. The first start fetches both (about 250 to 400 MB) and keeps them away from anything you already have.

**Needs:** Windows 10 or newer, a Mac with Apple silicon, or 64-bit Linux, with 8 GB of memory. A graphics card (NVIDIA, AMD, Intel or Apple) makes it faster but isn't required.

## Use it

![The Propsmith page](docs/page.png)

1. Say what you want. Add the real size in metres if you know it, and up to 4 photos or a blueprint.
2. Click **Make it** and watch the model grow, part by part.
3. Pick a condition, from new to rusted wreck, and click **Paint it**.

Finished props land in `my-assets`, each in its own folder:

```
my-assets/
  oil_barrel_blue_worn/
    oil_barrel_blue_worn.glb     the model, with textures inside
    oil_barrel_blue_worn.png     a small picture
    oil_barrel_blue_worn.txt     what it is, its size and where it belongs
```

The text file is short and plain, so you or another tool can sort and place props without opening them:

```
name: oil_barrel_blue_worn
what: Blue 200 litre steel barrel with rusted rims
size: 0.58 x 0.58 x 0.88 m (length, depth, height)
places: garage, fuel store, roadside
group: 2-6
stands: free
can_tip: yes
triangles: 3072
```

**In Godot:** copy the prop's folder into your project and drag the `.glb` into a scene.

## Tips

- **Give a real size.** AI is poor at guessing sizes from pictures.
- **Name the parts.** "Hinged lid, two latches, rope handles" works better than "detailed crate".
- **Round things:** add "use 32 sides on every round part" so the rims match the body.
- **Start on Low.** It's a quick, cheap check that the idea works.

## What it costs

You pay your AI service directly. Propsmith adds nothing. The page shows the cost while it works, and each job stops at about $1. One medium oil barrel cost about $0.08 to model and $0.001 to paint.

## Privacy and safety

- Your description, pictures, and renders of the model go to the AI service. Nothing else does.
- Your key is saved on your computer, in `data/api.key`.
- The page only works on your own computer.
- The AI writes code that runs on your computer. Every script is checked first, and anything that isn't modelling is refused. [SECURITY.md](SECURITY.md) explains what that covers and what it doesn't.

## Settings

Set these as environment variables before you start it. All are optional.

| Name | What it does | Default |
|---|---|---|
| `PROPSMITH_MAX_COST` | Dollars at which a job stops | `1` |
| `PROPSMITH_LIBRARY` | Where finished props go, such as a folder in your game project | `my-assets` |
| `PROPSMITH_PORT` | Port for the page | `8765` |
| `PROPSMITH_CPU` | Set to `1` to ignore the graphics card | |
| `PROPSMITH_URL`, `PROPSMITH_MODEL` | Another service with an OpenAI-style API and a model that can see pictures. The cost isn't tracked there | DeepSeek |

**On another machine:** the page is only open to the computer it runs on. To use a server, start Propsmith there and connect with `ssh -L 8765:127.0.0.1:8765 you@your-server`, then open `http://localhost:8765`.

## If something goes wrong

- **Blender could not start (Linux):** the window prints the packages to install.
- **"The AI service didn't accept your key":** click **Change API key** at the bottom of the page.
- **Painting is slow:** without a supported graphics card, baking can take several minutes. Try a 1024 texture.
- **Something else:** `data/last-job.log` shows what the last job did.

## How it works

| File | What it does |
|---|---|
| `propsmith/app.py` | The page and the job queue |
| `propsmith/designer.py` | Plans the parts, asks for scripts, measures the result, asks for fixes |
| `propsmith/guard.py` | Checks every AI-written script |
| `propsmith/blender/harness.py` | Builds, measures and renders the model |
| `propsmith/blender/shapes.py` | Clean building blocks the AI can use |
| `propsmith/blender/paint.py` | The wear, rust, wood and dirt recipes, and the baking |

The AI never picks pixels. It says what each material is and how worn it should be, and fixed recipes do the painting.

To change the 3D viewer, edit `dev/viewer.js` and run `npm install && npm run build` in `dev`.

## Status

New. The full flow is tested on Linux. The Windows and Mac starters haven't been tried on many computers yet, so please open an issue if one gives you trouble.

## Credits

Built on [Blender](https://www.blender.org) and [Three.js](https://threejs.org), with [uv](https://docs.astral.sh/uv/) for setup. Written with help from Claude. MIT licence.
