"""Tales Alive film engine (Kaggle free GPUs). jobs.json -> reference photo of each person -> one film still per scene
with the same person -> a moving 5-second 720p clip per scene. Free open models: FLUX.2 klein 4B + FastWan 2.2 5B."""
import glob, json, os, subprocess, sys, time
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "diffusers", "transformers", "accelerate",
                "sentencepiece", "ftfy", "imageio", "imageio-ffmpeg"], check=False)
STAGES = r'''
import gc, json, os, sys, time, torch
os.environ["PYTORCH_CUDA_ALLOC_CONF"] = "expandable_segments:True"
OUT = "/kaggle/working"
data = json.load(open("/tmp/jobs.json")); cast, jobs = data["cast"], data["jobs"]
WAN, FAST = "Wan-AI/Wan2.2-TI2V-5B-Diffusers", "FastVideo/FastWan2.2-TI2V-5B-FullAttn-Diffusers"
FILM = ("Cinematic film still from a prestige period drama, 35mm, natural skin texture, motivated soft light, shallow depth "
        "of field, muted natural colours, soft contrast, candid, nobody looks at the camera. Every object, building and piece of "
        "clothing must belong to the time period, nothing modern. No text, no letters, no logos, no symbols.")
stage, t0 = sys.argv[1], time.time()
def log(*a): print(*a, round(time.time() - t0), "s", flush=True)

if stage == "stills":
    from diffusers import Flux2KleinPipeline
    pipe = Flux2KleinPipeline.from_pretrained("black-forest-labs/FLUX.2-klein-4B", torch_dtype=torch.bfloat16)
    # half the memory for the picture model, so a scene with two reference people still fits
    pipe.transformer.enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=torch.bfloat16)
    pipe.enable_model_cpu_offload()
    log("picture model loaded")
    def make(prompt, w, h, seed, image=None):
        return pipe(prompt=prompt, image=image, width=w, height=h, guidance_scale=1.0, num_inference_steps=4,
                    generator=torch.Generator("cpu").manual_seed(seed)).images[0]
    refs = {}
    for name, look in cast.items():
        refs[name] = make(f"Casting photo of one person: {look}. Neutral expression, plain grey background, head and "
                          "shoulders, facing the camera, photorealistic, natural skin.", 768, 768, 11)
        refs[name].save(f"{OUT}/ref_{name}.jpg", quality=95)
        refs[name] = refs[name].resize((512, 512))
    for n, j in enumerate(jobs):
        who = [w for w in j.get("who", []) if w in refs][:3]
        same = " ".join(f"The person in reference image {i + 1} is {w} ({cast[w]}): keep exactly the same face and hair."
                        for i, w in enumerate(who))
        img = make(f"{j['picture']} {same} {FILM}", 1280, 704, 100 + n, [refs[w] for w in who] or None)
        img.save(f"{OUT}/stills/{j['id']}.jpg", quality=95)
        log("still", j["id"])

elif stage == "text":
    from diffusers import WanImageToVideoPipeline
    enc = WanImageToVideoPipeline.from_pretrained(WAN, transformer=None, vae=None, torch_dtype=torch.float16).to("cuda")
    with torch.no_grad():
        torch.save({j["id"]: enc.encode_prompt(prompt=j["motion"], do_classifier_free_guidance=False, device="cuda")[0].cpu()
                    for j in jobs}, "/tmp/emb.pt")
    log("movement descriptions read")

else:
    me, of = int(sys.argv[2]), int(sys.argv[3])
    from diffusers import AutoencoderKLWan, FlowMatchEulerDiscreteScheduler, WanImageToVideoPipeline, WanTransformer3DModel
    from diffusers.utils import export_to_video, load_image
    class FewSteps(FlowMatchEulerDiscreteScheduler):
        """3-step sampling the fast model was trained for: predict the clean clip, add less noise, repeat."""
        def set_timesteps(self, n=None, device=None, **k):
            self.timesteps = torch.tensor([1000.0, 757.0, 522.0], device=device); self.i = 0
        def step(self, v, t, x, return_dict=False, **k):
            s = float(self.timesteps[self.i]) / 1000
            clean = x.float() - s * v.float(); self.i += 1
            if self.i < len(self.timesteps):
                s2 = float(self.timesteps[self.i]) / 1000
                clean = (1 - s2) * clean + s2 * torch.randn_like(clean)
            return (clean.to(x.dtype),)
    tr = WanTransformer3DModel.from_pretrained(FAST, subfolder="transformer", torch_dtype=torch.float16)
    vae = AutoencoderKLWan.from_pretrained(WAN, subfolder="vae", torch_dtype=torch.float16)
    pipe = WanImageToVideoPipeline.from_pretrained(WAN, transformer=tr, vae=vae, text_encoder=None, tokenizer=None,
                                                   torch_dtype=torch.float16)
    pipe.scheduler = FewSteps()
    pipe.transformer.enable_layerwise_casting(storage_dtype=torch.float8_e4m3fn, compute_dtype=torch.float16)
    pipe.enable_model_cpu_offload()
    # bigger tiles with less overlap: far less repeated work when turning the result into pictures
    pipe.vae.enable_tiling(tile_sample_min_height=384, tile_sample_min_width=384,
                           tile_sample_stride_height=320, tile_sample_stride_width=320)
    def timed(name, f):
        def g(*a, **k):
            torch.cuda.synchronize(); s = time.time(); r = f(*a, **k); torch.cuda.synchronize()
            print("  ", name, round(time.time() - s), "s", flush=True); return r
        return g
    pipe.vae.encode, pipe.vae.decode = timed("encode", pipe.vae.encode), timed("decode", pipe.vae.decode)
    emb = torch.load("/tmp/emb.pt")
    log("video model loaded on card", me)
    for n, j in enumerate(jobs):
        if n % of != me or not os.path.exists(f"{OUT}/stills/{j['id']}.jpg"): continue
        t = time.time()
        try:
            torch.manual_seed(7 + n)
            fr = pipe(image=load_image(f"{OUT}/stills/{j['id']}.jpg"), prompt_embeds=emb[j["id"]].to("cuda", torch.float16),
                      width=1280, height=704, num_frames=121, num_inference_steps=3, guidance_scale=1.0).frames[0]
            export_to_video(fr, f"{OUT}/clips/{j['id']}.mp4", fps=24, quality=8)
            print("clip", j["id"], "took", round(time.time() - t), "s, peak GB",
                  round(torch.cuda.max_memory_allocated() / 1e9, 1), flush=True)
        except Exception as e:
            print("clip FAILED", j["id"], type(e).__name__, str(e)[:300], flush=True)
        gc.collect(); torch.cuda.empty_cache()
'''
open("/tmp/stages.py", "w").write(STAGES)
src = glob.glob("/kaggle/input/**/jobs.json", recursive=True)[0]
open("/tmp/jobs.json", "w").write(open(src).read())
for d in ("stills", "clips"):
    os.makedirs(f"/kaggle/working/{d}", exist_ok=True)
run = lambda gpu, *a: subprocess.Popen([sys.executable, "/tmp/stages.py", *a], env={**os.environ, "CUDA_VISIBLE_DEVICES": str(gpu)})
assert run(0, "stills").wait() == 0, "stills failed"
assert run(0, "text").wait() == 0, "text failed"
first = run(0, "video", "0", "2"); time.sleep(150)      # second card starts later so both don't fill the memory at once
second = run(1, "video", "1", "2")
first.wait(); second.wait()
print("DONE", len(os.listdir("/kaggle/working/clips")), "clips")
