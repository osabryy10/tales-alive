"""Tales Alive free video engine (Kaggle free GPU): turns each scene picture into a moving 720p clip with Wan 2.2."""
import os; os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
import glob, json, subprocess, sys, time
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "diffusers", "transformers", "accelerate",
                "sentencepiece", "ftfy", "imageio", "imageio-ffmpeg"], check=False)
import torch
from diffusers import AutoencoderKLWan, WanImageToVideoPipeline
from diffusers.utils import export_to_video, load_image

src = os.path.dirname(glob.glob("/kaggle/input/**/jobs.json", recursive=True)[0])
jobs = json.load(open(os.path.join(src, "jobs.json")))
print("GPU:", torch.cuda.get_device_name(0), "x", torch.cuda.device_count(), "jobs:", len(jobs), flush=True)
t = time.time()
MID = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
vae = AutoencoderKLWan.from_pretrained(MID, subfolder="vae", torch_dtype=torch.float32)
pipe = WanImageToVideoPipeline.from_pretrained(MID, vae=vae, torch_dtype=torch.float16)
pipe.enable_model_cpu_offload()
pipe.vae.enable_tiling()
print("loaded in", round(time.time() - t), "s", flush=True)
NEG = ("static, frozen, blurry, low quality, jpeg artifacts, deformed face, extra fingers, distorted hands, "
       "morphing, text, subtitles, watermark, cartoon, painting")
W, H = int(os.environ.get("TW", 1280)), int(os.environ.get("TH", 704))
os.makedirs("/kaggle/working/clips", exist_ok=True)
for j in jobs:
    t = time.time()
    img = load_image(os.path.join(src, j["id"] + ".jpg")).resize((W, H))
    frames = pipe(image=img, prompt=j["prompt"], negative_prompt=NEG, width=W, height=H, num_frames=121,
                  num_inference_steps=int(j.get("steps", 30)), guidance_scale=5.0).frames[0]
    export_to_video(frames, f"/kaggle/working/clips/{j['id']}.mp4", fps=24, quality=9)
    print("clip", j["id"], round(time.time() - t), "s", flush=True)
print("DONE")
