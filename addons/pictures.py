"""Pictures: stable-diffusion.cpp, by leejet, and the best models it runs.

A better engine is one more file like this one: an engine with the same kinds and
instead=True stands beside this one, and without it takes its place. A better model
is one more kite.media(), with its rank among the others."""

import asyncio
import base64

from kite.addons import MediaSize, Release, Way

GIB = 1 << 30
WORK = 5 * GIB // 2       # what it takes of the card besides the files for a picture of a million pixels, and what it leaves free
FILES = {"model": "--diffusion-model", "words": "--llm", "eyes": "--llm_vision", "decoder": "--vae", "tokens": "--tokenizer"}


def setup(kite):
    kinds = ["flux3-klein", "qwen-image-21-turbo", "ming-image", "z-image-turbo", "flux2-klein", "minimax-h3-image"]
    kite.engine("sd", "stable-diffusion.cpp", Release("leejet/stable-diffusion.cpp", "master-1352-400a530", ["sd-master-*-bin-Linux-Ubuntu-24.04-x86_64-cuda12.zip"], program="sd-server", whole=True,
                                                     windows=["sd-master-*-bin-win-cuda12-x64.zip", "cudart-sd-bin-win-cu12-x64.zip"]),
                kinds=kinds, llama=False, makes="image", command=command, make=make, ready="/sdcpp/v1/capabilities", size="1.0 GB")

    small, large = "Qwen/Qwen3-VL-4B-Instruct-GGUF/Qwen3VL-4B-Instruct-", "Qwen/Qwen3-VL-8B-Instruct-GGUF/Qwen3VL-8B-Instruct-"
    shapes = ["1024x1024", "1216x832", "832x1216", "1344x768", "768x1344"]

    # The ranks are their Elo among open models at Artificial Analysis, at the end of 2026.
    kite.media("ming-image", "Ming-Image 0.2", "image", "ming-image", by="Ant Group", rank=1094, licence="MIT", address="https://huggingface.co/inclusionAI/Ming-Image-0.2-Design",
               about="The best open one at design: posters, layouts and text in pictures. Its part that reads the prompt is large",
               likes=shapes, step=16, most=2048 * 2048, facts={"steps": 12, "guidance": 1.0}, sizes=[
        size("Q8", "Best", model=("Xylolabs/Ming-Image-0.2-Design-GGUF/Ming-Image-0.2-Design-Q8_0.gguf", 6664343680), words=("Xylolabs/Ming-Image-0.2-Design-GGUF/Ming-Image-0.2-Design-TE-Q8_0.gguf", 19305645056),
             decoder=("Comfy-Org/Ming-Image/vae/ming_image_vae_bf16.safetensors", 253816696), tokens=("Xylolabs/Ming-Image-0.2-Design-GGUF/tokenizer.json", 12210709), note="Practically the original"),
        size("Q4", "Smaller", model=("Xylolabs/Ming-Image-0.2-Design-GGUF/Ming-Image-0.2-Design-Q4_K_M.gguf", 4130650240), words=("Xylolabs/Ming-Image-0.2-Design-GGUF/Ming-Image-0.2-Design-TE-Q4_K_M.gguf", 11824608256),
             decoder=("Comfy-Org/Ming-Image/vae/ming_image_vae_bf16.safetensors", 253816696), tokens=("Xylolabs/Ming-Image-0.2-Design-GGUF/tokenizer.json", 12210709), note="Close to the original")])

    kite.media("minimax-h3-image", "MiniMax H3 Image", "image", "minimax-h3-image", by="MiniMax", rank=1064, licence="MiniMax Community License", address="https://huggingface.co/MiniMaxAI/MiniMax-H3-Image", edits=4, advise=False,
               terms="Its licence isn't for the USA, the EU, the United Kingdom and South Korea, and has limits for companies. Read it first.", about="Very large and very good, up to four million pixels. It is for a card of 24 GB or more",
               likes=["2048x2048", "1024x1024", "2432x1664", "1664x2432"], step=32, most=2432 * 2048,
               facts={"steps": 6, "guidance": 1.0, "sigmas": [1.0, 0.9675236940383911, 0.8875485062599182, 0.75, 0.5327739119529724, 0.23200887441635132, 0.0]}, sizes=[
        size("Q8", "Best", model=("unsloth/MiniMax-H3-Image-GGUF/minimax_h3_image_pruned-Q8_0.gguf", 22026760928), words=("Comfy-Org/MiniMax-H3-Image/text_encoders/qwen3vl_32b_minimax_h3_int8_convrot.safetensors", 27141342152),
             decoder=("Comfy-Org/MiniMax-H3-Image/vae/minimax_h3_image_vae_fp16.safetensors", 1168505312), note="Practically the original", work=6 * GIB),
        size("Q4", "Smaller", model=("unsloth/MiniMax-H3-Image-GGUF/minimax_h3_image_pruned-UD-Q4_K_XL.gguf", 13607428832), words=("Comfy-Org/MiniMax-H3-Image/text_encoders/qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", 15687142551),
             decoder=("Comfy-Org/MiniMax-H3-Image/vae/minimax_h3_image_vae_fp16.safetensors", 1168505312), note="Close to the original", work=6 * GIB)])

    eyes, decoder = ("Qwen/Qwen3-VL-8B-Instruct-GGUF/mmproj-Qwen3VL-8B-Instruct-Q8_0.gguf", 752289728), ("Comfy-Org/Qwen-Image-2.1/vae/qwen_image_2.1_vae_bf16.safetensors", 675509688)
    kite.media("qwen-image-2.1", "Qwen-Image 2.1 Turbo", "image", "qwen-image-21-turbo", by="Alibaba", rank=1046, licence="Qwen Research License", address="https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo", edits=3,
               terms="Not for commercial use.", about="The best open one that also changes pictures: new ones, edits, and text in many languages",
               likes=["1024x1024", "1216x832", "832x1216", "1344x768", "768x1344"], step=32, most=2048 * 2048,
               facts={"steps": 8, "guidance": 1.0, "sigmas": [1.0, 0.978453, 0.95418, 0.926626, 0.89508, 0.845148, 0.704534, 0.414568, 0.0]}, sizes=[
        size("Q8", "Best", model=("unsloth/Qwen-Image-2.1-Turbo-GGUF/qwen-image-2.1-turbo-Q8_0.gguf", 7640860480), words=(large + "Q8_0.gguf", 8709519456), eyes=eyes, decoder=decoder, note="Practically the original"),
        size("Q4", "Smaller", model=("unsloth/Qwen-Image-2.1-Turbo-GGUF/qwen-image-2.1-turbo-Q4_K_M.gguf", 4199565120), words=(large + "Q4_K_M.gguf", 5027784800), eyes=eyes, decoder=decoder, note="Close to the original")])

    decoder = flux = ("Comfy-Org/Flux-2-Klein-4B/split_files/vae/flux2-vae.safetensors", 336211292)
    kite.media("flux-3-klein", "FLUX.3 Klein", "image", "flux3-klein", by="Black Forest Labs", rank=1037, licence="FLUX Kommunity License", address="https://huggingface.co/black-forest-labs/FLUX.3-Image-Klein", edits=10,
               terms="Its licence has limits for companies. Read it before you sell what it makes.", about="Quick, good at photos, and it changes pictures too, with up to ten to go by",
               likes=shapes, step=16, most=2048 * 2048, facts={"steps": 16, "guidance": 1.0}, sizes=[
        size("Q8", "Best", model=("unsloth/flux-3-image-klein-GGUF/flux-3-image-klein-Q8_0.gguf", 6092755872), words=(small + "Q8_0.gguf", 4280406144), decoder=decoder, note="Practically the original"),
        size("Q4", "Smaller", model=("unsloth/flux-3-image-klein-GGUF/flux-3-image-klein-UD-Q4_K_XL.gguf", 3929944992), words=(small + "Q4_K_M.gguf", 2497281664), decoder=decoder, note="Close to the original")])

    decoder = ("Comfy-Org/Z-Image-Turbo/split_files/vae/ae.safetensors", 335304388)
    kite.media("z-image", "Z-Image Turbo", "image", "z-image-turbo", by="Alibaba", rank=935, licence="Apache 2.0", address="https://huggingface.co/Tongyi-MAI/Z-Image-Turbo",
               about="The smallest and quickest, free to use for anything", likes=shapes, step=16, most=2048 * 2048, facts={"steps": 9, "guidance": 1.0}, sizes=[
        size("Q8", "Best", model=("unsloth/Z-Image-Turbo-GGUF/z-image-turbo-Q8_0.gguf", 7224707136), words=("unsloth/Qwen3-4B-GGUF/Qwen3-4B-Q8_0.gguf", 4280405792), decoder=decoder, note="Practically the original"),
        size("Q4", "Smaller", model=("unsloth/Z-Image-Turbo-GGUF/z-image-turbo-Q4_K_M.gguf", 3850130496), words=("unsloth/Qwen3-4B-GGUF/Qwen3-4B-Q4_K_M.gguf", 2497281312), decoder=decoder, note="Close to the original"),
        size("Q3", "Smallest", model=("unsloth/Z-Image-Turbo-GGUF/z-image-turbo-Q3_K_M.gguf", 2696294976), words=("unsloth/Qwen3-4B-GGUF/Qwen3-4B-Q3_K_M.gguf", 2075618592), decoder=decoder, note="Noticeably weaker pictures")])
    kite.media("flux-2-klein-4b", "FLUX.2 Klein 4B", "image", "flux2-klein", by="Black Forest Labs", rank=835, licence="Apache 2.0", address="https://huggingface.co/black-forest-labs/FLUX.2-klein-4B", edits=4,
               about="For small cards: a picture in seconds, and it changes pictures too. Free to use for anything", likes=shapes, step=16, most=2048 * 2048, facts={"steps": 4, "guidance": 1.0}, sizes=[
        size("Q4", "Small", model=("leejet/FLUX.2-klein-4B-GGUF/flux-2-klein-4b-Q4_0.gguf", 2460378560), words=("unsloth/Qwen3-4B-GGUF/Qwen3-4B-Q4_K_M.gguf", 2497281312), decoder=flux, note="Close to the original")])


def size(label, title, note, work=WORK, **files):
    """Its parts stay on the card when there is room. If not they take turns there, which costs a second or two
    for each picture, and one that is too large even for that runs piece by piece."""
    parts = [count for _, count in files.values()]
    total, largest = sum(parts), max(parts)
    return MediaSize(label, title, files, note=note, ways=[
        Way(total + work), Way(largest + work, total - largest, "Its parts take turns on the card."),
        Way(largest + work, 3 * GIB, "Its parts take turns on the card and are read from the disk again each time, so a picture takes a little longer.", {"map": True}),
        Way(4 * GIB, 4 * GIB, "Most of it waits outside the card, so each picture takes much longer.", {"map": True}, slow=True)])


def command(files, socket, facts):
    line = [word for role, file in files.items() for word in (FILES[role], file)]
    # It works out by itself what stays on the card. Without that reserve the last step found the card full.
    return [*line, "--listen-ip", socket, "--eager-load", "--max-vram", "-1", "--no-media-view", "--disable-image-metadata", "--completed-ttl-seconds", "60", *(["--mmap"] if facts.get("map") else [])]


async def make(job, link):
    wish, facts = job.wish, job.facts
    steps, guidance = wish.steps or facts["steps"], facts["guidance"] if wish.guidance is None else wish.guidance
    body = {"prompt": wish.prompt, "negative_prompt": wish.negative, "width": wish.width, "height": wish.height, "seed": wish.seed, "batch_count": wish.n,
            "sample_params": {"sample_method": "euler", "sample_steps": steps, "guidance": {"txt_cfg": guidance}},
            "output_format": wish.format, "output_compression": 100 if wish.quality is None else wish.quality, "embed_image_metadata": False, "preview": "proj"}
    if facts.get("sigmas") and steps == facts["steps"]:       # its own steps, which aren't even
        body["sample_params"]["custom_sigmas"] = facts["sigmas"]
    pictures = [base64.b64encode(one).decode() for one in wish.images]
    if wish.mask:
        body |= {"init_image": pictures[0], "mask_image": base64.b64encode(wish.mask).decode(), "strength": 1.0}
    if pictures:
        body["ref_images"] = pictures
    status, said = await link.ask("POST", "/sdcpp/v1/img_gen", body)
    if status >= 400:
        raise link.refused(said)
    place = f"/sdcpp/v1/jobs/{said['id']}"
    try:
        while True:
            status, now = await link.ask("GET", place)
            if status >= 400 or now["status"] in ("failed", "cancelled"):
                raise link.refused(now)
            if now["status"] == "completed":
                return [(base64.b64decode(one["b64_json"]), f"image/{now['result'].get('output_format', wish.format)}") for one in now["result"]["images"]]
            at, preview = now.get("progress") or {}, (now.get("preview") or {}).get("b64_json")
            if at.get("stage") == "sampling" and at.get("total"):
                job.tell(0.05 + 0.85 * (at["pass"] - 1 + at["completed"] / at["total"]) / max(wish.n, at["pass"]), preview)
            elif at.get("stage") in ("vae_decode", "encoding"):
                job.tell(0.92, preview)
            await asyncio.sleep(0.2)
    except asyncio.CancelledError:
        await link.ask("POST", place + "/cancel")
        raise
