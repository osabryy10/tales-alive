"""Tales Alive free video engine (Kaggle free GPU): turns each scene picture into a moving 720p clip with Wan 2.2."""
import os; os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
import gc, glob, json, subprocess, sys, time
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "diffusers", "transformers", "accelerate",
                "sentencepiece", "ftfy", "imageio", "imageio-ffmpeg"], check=False)
import torch
from diffusers import AutoencoderKLWan, WanImageToVideoPipeline
from diffusers.utils import export_to_video, load_image

src = os.path.dirname(glob.glob("/kaggle/input/**/jobs.json", recursive=True)[0])
jobs = json.load(open(os.path.join(src, "jobs.json")))
print("GPU:", torch.cuda.get_device_name(0), "x", torch.cuda.device_count(), "jobs:", len(jobs), flush=True)
NEG = ("static, frozen, blurry, low quality, jpeg artifacts, deformed face, extra fingers, distorted hands, "
       "morphing, text, subtitles, watermark, cartoon, painting")
W, H = int(os.environ.get("TW", 1280)), int(os.environ.get("TH", 704))
MID = "Wan-AI/Wan2.2-TI2V-5B-Diffusers"
t = time.time()
# Step 1: read all the prompts with the (11 GB) text model, then remove it completely to free the graphics memory
enc = WanImageToVideoPipeline.from_pretrained(MID, transformer=None, vae=None, torch_dtype=torch.float16).to("cuda:0")
emb = {}
with torch.no_grad():
    for j in jobs:
        p, n = enc.encode_prompt(prompt=j["prompt"], negative_prompt=NEG, do_classifier_free_guidance=True, device="cuda:0")
        emb[j["id"]] = (p.cpu(), n.cpu())
del enc, p, n
gc.collect(); torch.cuda.empty_cache()
print("prompts read in", round(time.time() - t), "s", flush=True)
# Step 2: the video model
vae = AutoencoderKLWan.from_pretrained(MID, subfolder="vae", torch_dtype=torch.float32)
pipe = WanImageToVideoPipeline.from_pretrained(MID, vae=vae, text_encoder=None, tokenizer=None, torch_dtype=torch.float16)
pipe.transformer.enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=torch.float16)
pipe.enable_model_cpu_offload()
pipe.vae.enable_tiling()
print("loaded in", round(time.time() - t), "s", flush=True)
os.makedirs("/kaggle/working/clips", exist_ok=True)
for j in jobs:
    t = time.time()
    img = load_image(os.path.join(src, j["id"] + ".jpg")).resize((W, H))
    p, n = (e.to("cuda:0", torch.float16) for e in emb[j["id"]])
    frames = pipe(image=img, prompt_embeds=p, negative_prompt_embeds=n, width=W, height=H, num_frames=97,
                  num_inference_steps=int(j.get("steps", 30)), guidance_scale=5.0).frames[0]
    export_to_video(frames, f"/kaggle/working/clips/{j['id']}.mp4", fps=24, quality=9)
    print("clip", j["id"], round(time.time() - t), "s", "peak GB", round(torch.cuda.max_memory_allocated() / 1e9, 1), flush=True)
print("DONE")
