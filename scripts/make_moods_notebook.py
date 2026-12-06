"""Write notebooks/acestep_moods.ipynb from pipeline.music.MOODS (so the two never drift).

    py scripts/make_moods_notebook.py

The notebook reuses the verified ACE-Step setup cell of notebooks/acestep_score.ipynb
(F-25) and needs no dataset: the moods are written into its first cell.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pipeline import music  # noqa: E402

SCORE_NB = ROOT / "notebooks" / "acestep_score.ipynb"
OUT_NB = ROOT / "notebooks" / "acestep_moods.ipynb"

INTRO = f"""# Geter: the mood music library (ACE-Step 1.5, run ONCE)

Makes the ready-made tracks in `music_library/`: {len(music.MOODS)} moods x 2 versions, {music.MOOD_SECONDS} s each.
People making their own film never run this: they just write `"mood": "happy"` in their storyboard.

**How to run:** Settings -> Accelerator **GPU T4**, Internet **on**. Then **Run all**. About 25-30 minutes
(setup 5-10, then about 1.5 min per track). Nothing to attach.

**Then:** download `moods_results.zip` from the Output panel, and import both versions of every mood:
`py scripts/import_moods.py moods_results.zip`"""

SETUP = f'''# 1. The moods (written from pipeline/music.py by scripts/make_moods_notebook.py), folders, helpers
import json, os, subprocess, sys, shutil
from pathlib import Path
os.environ["MPLBACKEND"] = "Agg"   # subprocesses inherit the notebook's inline backend otherwise (F-25)

MOODS = {json.dumps(music.MOODS, indent=1)}
SECONDS = {music.MOOD_SECONDS}
SEEDS = [1, 2]                      # two versions of each mood; both are shipped
OUT = Path("/kaggle/working/moods"); OUT.mkdir(parents=True, exist_ok=True)

def run(cmd, **kw):                 # stream a command; raise on failure
    print("$", cmd if isinstance(cmd, str) else " ".join(map(str, cmd)), flush=True)
    subprocess.run(cmd, shell=isinstance(cmd, str), check=True, **kw)

run("nvidia-smi --query-gpu=index,name,memory.total --format=csv")
run(f"{{sys.executable}} -m pip install -q uv")
JOB = Path("/kaggle/working/moods_job.json")
JOB.write_text(json.dumps({{"moods": MOODS, "seconds": SECONDS, "seeds": SEEDS}}))
print(len(MOODS), "moods x", len(SEEDS), "versions")'''

GENERATE = r'''# 3. Generate every mood x version (Python API, as in notebooks/acestep_score.ipynb)
RUNNER = r"""
import sys, os, json, time, glob, shutil, datetime
from pathlib import Path
ACE = "/kaggle/working/ACE-Step-1.5"; sys.path.insert(0, ACE); os.chdir(ACE)
CK = os.path.join(ACE, "checkpoints")
job = json.loads(Path(sys.argv[1]).read_text()); out = Path(sys.argv[2])
def log(mood, seed, params, status, latency, output=None, error=None):
    rec = {"ts": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "run_id": "kaggle-moods", "stage": "music", "shot": f"mood:{mood}", "provider": "kaggle",
           "model": "ACE-Step-1.5", "params": params, "seed": seed, "input_hash": None, "status": status,
           "attempt": 1, "latency_s": round(latency, 3), "gpu_s": round(latency, 3), "cost_usd_list": None,
           "output": output, "error": str(error)[-500:] if error else None}
    with open(out / "runs_fragment.jsonl", "a") as f: f.write(json.dumps(rec, ensure_ascii=False) + "\n")

import torch
from acestep.handler import AceStepHandler
from acestep.llm_inference import LLMHandler
from acestep.inference import GenerationParams, GenerationConfig, generate_music
dit = AceStepHandler()
msg, ok = dit.initialize_service(project_root=ACE, config_path="acestep-v15-turbo", device="cuda", offload_to_cpu=False)
print("DiT:", ok, msg, flush=True)
if not ok: sys.exit(1)
llm = LLMHandler()
lm_name = next((d for d in ("acestep-5Hz-lm-0.6B", "acestep-5Hz-lm-1.7B") if os.path.isdir(os.path.join(CK, d))), None)
use_lm = False
if lm_name:
    msg, ok = llm.initialize(checkpoint_dir=CK, lm_model_path=lm_name, backend="pt",
                             device="cuda", offload_to_cpu=True, dtype=None)
    print("LM:", ok, msg, flush=True); use_lm = bool(ok)

todo = [(m, s) for m in job["moods"] for s in job["seeds"]]; tmp = out / "_tmp"
for i, (mood, seed) in enumerate(todo, 1):
    m = job["moods"][mood]; name = f"{mood}_v{seed}.wav"; target = out / name
    params = {"duration_s": job["seconds"], "bpm": m["bpm"], "key": m["key"], "caption": m["caption"]}
    if target.exists() or target.with_suffix(".mp3").exists():
        print(f"[{i}/{len(todo)}] {name} exists, skipped", flush=True); continue
    t0 = time.time()
    try:
        shutil.rmtree(tmp, ignore_errors=True); tmp.mkdir(parents=True)
        p = GenerationParams(task_type="text2music", caption=m["caption"], lyrics="[Instrumental]", instrumental=True,
                             bpm=m["bpm"], keyscale=m["key"], timesignature="4", vocal_language="unknown",
                             duration=float(job["seconds"]), inference_steps=8, guidance_scale=1.0,
                             seed=seed, thinking=use_lm)
        cfg = GenerationConfig(batch_size=1, use_random_seed=False, seeds=[seed], audio_format="wav")
        r = generate_music(dit, llm if use_lm else None, params=p, config=cfg, save_dir=str(tmp))
        if not r.success: raise RuntimeError(r.error or r.status_message)
        paths = [a.get("path") for a in r.audios if a.get("path")] or glob.glob(str(tmp / "**" / "*.wav"), recursive=True)
        if not paths: raise RuntimeError("no audio written")
        shutil.move(paths[0], target)
        log(mood, seed, params, "ok", time.time() - t0, name)
        print(f"[{i}/{len(todo)}] {name} ok  {time.time()-t0:.0f}s", flush=True)
    except Exception as e:
        log(mood, seed, params, "error", time.time() - t0, None, e)
        print(f"[{i}/{len(todo)}] {name} FAILED: {str(e)[-800:]}", flush=True)
    finally:
        torch.cuda.empty_cache()
shutil.rmtree(tmp, ignore_errors=True)
"""
Path("/kaggle/working/run_moods.py").write_text(RUNNER)
subprocess.run([ACE_PY, "/kaggle/working/run_moods.py", str(JOB), str(OUT)],
               env={**os.environ, "CUDA_VISIBLE_DEVICES": "0"})'''

PACK = '''# 4. mp3 (small download), then zip. Locally: py scripts/import_moods.py moods_results.zip
for wav in sorted(OUT.glob("*.wav")) if shutil.which("ffmpeg") else []:   # no ffmpeg: zip the wavs
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav), "-b:a", "192k", str(wav.with_suffix(".mp3"))])
    wav.unlink()
run(f"ls -la {OUT}")
shutil.make_archive("/kaggle/working/moods_results", "zip", OUT)
print("Download /kaggle/working/moods_results.zip from the Output panel")'''


def cell(kind: str, text: str) -> dict:
    c = {"cell_type": kind, "metadata": {}, "source": text.splitlines(keepends=True)}
    if kind == "code":
        c |= {"execution_count": None, "outputs": []}
    return c


def main() -> None:
    score = json.loads(SCORE_NB.read_text(encoding="utf-8"))
    install = "".join(score["cells"][2]["source"])          # the verified venv + checkpoints cell
    assert "uv venv" in install and "acestep-download" in install, "setup cell moved in acestep_score.ipynb"
    nb = {"cells": [cell("markdown", INTRO), cell("code", SETUP), cell("code", install),
                    cell("code", GENERATE), cell("code", PACK)],
          "metadata": score.get("metadata", {}), "nbformat": 4, "nbformat_minor": 5}
    OUT_NB.write_text(json.dumps(nb, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {OUT_NB.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
