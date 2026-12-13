"""Tales Alive free video engine (runs on Kaggle's free GPU): turns each scene picture into a moving clip."""
import os; os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
import glob, json, os, subprocess, sys, time
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "diffusers", "transformers", "accelerate",
                "sentencepiece", "imageio", "imageio-ffmpeg"], check=False)
import torch
from diffusers import LTXImageToVideoPipeline
from diffusers.utils import export_to_video, load_image

src = os.path.dirname(glob.glob("/kaggle/input/**/jobs.json", recursive=True)[0])
jobs = json.load(open(os.path.join(src, "jobs.json")))
print("GPU:", torch.cuda.get_device_name(0), "jobs:", len(jobs), flush=True)
t = time.time()
pipe = LTXImageToVideoPipeline.from_pretrained("Lightricks/LTX-Video", torch_dtype=torch.float16)
pipe.enable_model_cpu_offload()
pipe.vae.enable_tiling()
print("loaded in", round(time.time() - t), "s", flush=True)
NEG = "worst quality, inconsistent motion, blurry, jittery, distorted, deformed face, morphing, text, watermark"
os.makedirs("/kaggle/working/clips", exist_ok=True)
for j in jobs:
    t = time.time()
    img = load_image(os.path.join(src, j["id"] + ".jpg")).resize((832, 480))
    frames = pipe(image=img, prompt=j["prompt"], negative_prompt=NEG, width=832, height=480,
                  num_frames=121, num_inference_steps=40, guidance_scale=3.0).frames[0]
    export_to_video(frames, f"/kaggle/working/clips/{j['id']}.mp4", fps=24)
    print("clip", j["id"], round(time.time() - t), "s", flush=True)
print("DONE")
