import json
import os
import re
import time
import gc
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
import requests
import torch
from transformers import AutoTokenizer, AutoModelForCausalLM, BitsAndBytesConfig

N8N = "https://wenlinco-creaty.hf.space/webhook"
SECRET = os.environ.get("TM_SECRET", "")
HEADERS = {"X-TM-Secret": SECRET, "Content-Type": "application/json"}
STRONG_MODEL = "Qwen/Qwen3-14B"
FAST_MODEL = "Qwen/Qwen3-8B"
IDLE_LIMIT_SECONDS = int(os.environ.get("IDLE_LIMIT_SECONDS", "1800"))

LANG_NAMES = {
    "de": "German", "es": "Spanish (medieval Castilian)", "it": "Italian", "tr": "Turkish",
    "ja": "Japanese", "zh": "Chinese", "fr": "French", "ru": "Russian",
}
BANNED = re.compile(
    r"(^|[^\w])(buddha|buddhas|buddhist|demon|demons|devil|devils|satan|lucifer|hell|"
    r"morning[- ]star|idol|idols|jupiter|jove|zeus|christ|jesus|messiah)($|[^\w])",
    re.IGNORECASE,
)
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff]")


class Stats:
    def __init__(self):
        self.seconds = 0.0
        self.out_tokens = 0
        self.peak_gb = 0.0

    def add(self, secs, toks):
        self.seconds += secs
        self.out_tokens += toks
        self.peak_gb = max(self.peak_gb, torch.cuda.max_memory_allocated(0) / 1e9)

    def text(self):
        tps = self.out_tokens / self.seconds if self.seconds else 0
        return "%.0fs %dtok %.1ftok/s peakGPU %.1fGB" % (self.seconds, self.out_tokens, tps, self.peak_gb)


class Lane:
    def __init__(self, name, model_name):
        self.name = name
        self.tag = model_name.split("/")[-1].lower()
        print("Loading", model_name, flush=True)
        self.tok = AutoTokenizer.from_pretrained(model_name)
        self.model = AutoModelForCausalLM.from_pretrained(
            model_name,
            quantization_config=BitsAndBytesConfig(
                load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16, bnb_4bit_quant_type="nf4"
            ),
            device_map={"": 0},
            low_cpu_mem_usage=True,
        )
        self.model.eval()
        print(model_name, "ready, GPU %.1f GB" % (torch.cuda.memory_allocated(0) / 1e9), flush=True)

    def generate(self, messages, max_new, temperature, stats):
        prompt = self.tok.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True, enable_thinking=False
        )
        gc.collect()
        torch.cuda.empty_cache()
        inputs = self.tok(prompt, return_tensors="pt").to("cuda:0")
        kw = dict(max_new_tokens=max_new, repetition_penalty=1.05)
        if temperature > 0:
            kw.update(do_sample=True, temperature=temperature, top_p=0.8, top_k=20)
        else:
            kw.update(do_sample=False, temperature=None, top_p=None, top_k=None)
        torch.cuda.reset_peak_memory_stats(0)
        torch.cuda.synchronize(0)
        start = time.time()
        try:
            with torch.no_grad():
                out = self.model.generate(**inputs, **kw)
        except torch.cuda.OutOfMemoryError:
            print("[%s] out of memory, clearing the cache and retrying once" % self.name, flush=True)
            gc.collect()
            torch.cuda.empty_cache()
            kw["max_new_tokens"] = min(int(max_new), 1800)
            with torch.no_grad():
                out = self.model.generate(**inputs, **kw)
        torch.cuda.synchronize(0)
        gen = out[0][inputs["input_ids"].shape[1]:]
        stats.add(time.time() - start, int(len(gen)))
        text = self.tok.decode(gen, skip_special_tokens=True)
        return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()

    def split_chunks(self, text, lang, limit_words=320, limit_chars=650):
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        cjk = lang in ("ja", "zh")
        chunks, cur, size = [], [], 0
        for p in paras:
            n = len(p) if cjk else len(p.split())
            cap = limit_chars if cjk else limit_words
            if cur and size + n > cap:
                chunks.append("\n\n".join(cur))
                cur, size = [], 0
            cur.append(p)
            size += n
        if cur:
            chunks.append("\n\n".join(cur))
        return chunks

    def translate_chunk(self, chunk, lang, title, context, temperature, stats):
        system = (
            "You are a careful literary translator. Translate the passage faithfully into natural, "
            "clear English that reads well aloud. Keep the paragraph breaks. Keep every name, number "
            "and event. Do not add, remove or explain anything. Output only the English translation."
        )
        user = "Story title: " + title + "\nSource language: " + LANG_NAMES.get(lang, lang) + "\n"
        if context:
            user += "\nFor continuity only, the end of the previous translated part (do not repeat it):\n" + context + "\n"
        user += "\nTranslate this passage:\n\n" + chunk
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        n_in = len(self.tok(chunk)["input_ids"])
        return self.generate(messages, min(int(n_in * 1.4) + 200, 3000), temperature, stats)

    def check_chunk(self, src, out, lang):
        flags = []
        if not out.strip():
            return ["empty"]
        if CJK.search(out):
            flags.append("source-script-left")
        src_n = len(src) if lang in ("ja", "zh") else len(src.split())
        ratio = len(out.split()) / max(src_n, 1)
        lo, hi = (0.15, 1.6) if lang in ("ja", "zh") else (0.6, 1.8)
        if ratio < lo or ratio > hi:
            flags.append("length-ratio-%.2f" % ratio)
        if lang not in ("ja", "zh") and sorted(re.findall(r"\d+", src)) != sorted(re.findall(r"\d+", out)):
            flags.append("numbers-differ")
        if BANNED.search(out):
            flags.append("banned-term")
        return flags

    def translate_job(self, job, stats):
        lang = job["lang"]
        chunks = self.split_chunks(job["text"], lang)
        results, all_flags, context = [], [], ""
        for i, ch in enumerate(chunks):
            best, best_flags = None, None
            for temperature in (0.0, 0.3):
                out = self.translate_chunk(ch, lang, job["title"], context, temperature, stats)
                flags = self.check_chunk(ch, out, lang)
                if best is None or len(flags) < len(best_flags):
                    best, best_flags = out, flags
                if not flags:
                    break
            results.append(best)
            context = best[-600:]
            if best_flags:
                all_flags.append("part%d:%s" % (i + 1, ",".join(best_flags)))
        return "\n\n".join(results), ("ok" if not all_flags else "review " + " | ".join(all_flags))

    def chat_job(self, job, stats):
        req = json.loads(job["text"])
        messages = [
            {"role": "system", "content": req.get("system") or "You are a helpful assistant."},
            {"role": "user", "content": req["prompt"]},
        ]
        out = self.generate(messages, int(req.get("max_tokens", 600)), float(req.get("temperature", 0.7)), stats)
        return out, "ok"

    def run(self):
        idle_since = time.time()
        while True:
            try:
                job = requests.get(N8N + "/qr-next", params={"lane": self.name}, headers=HEADERS, timeout=60).json().get("job")
            except Exception as e:
                print("[%s] queue error: %s" % (self.name, e), flush=True)
                time.sleep(20)
                continue
            if not job:
                if time.time() - idle_since > IDLE_LIMIT_SECONDS:
                    print("[%s] queue empty, stopping." % self.name, flush=True)
                    return
                time.sleep(8)
                continue
            idle_since = time.time()
            stats = Stats()
            print("[%s] %s %s (%s)" % (self.name, job["job_id"], job["title"][:50], job["kind"]), flush=True)
            try:
                if job["kind"] == "chat":
                    result, qa = self.chat_job(job, stats)
                else:
                    result, qa = self.translate_job(job, stats)
            except Exception as e:
                result, qa = "", "error: " + str(e)[:200]
            qa = qa + " | " + stats.text()
            resp = requests.post(
                N8N + "/qr-submit", headers=HEADERS,
                json={"job_id": job["job_id"], "result": result, "qa": qa, "model": self.tag}, timeout=120,
            )
            print("[%s] done %s %s" % (self.name, resp.status_code, qa), flush=True)
            gc.collect()
            torch.cuda.empty_cache()


LANE = os.environ.get("LANE", "strong")
if LANE == "fast":
    lane = Lane("fast", FAST_MODEL)
else:
    lane = Lane("strong", STRONG_MODEL)
lane.run()
print("Lane finished.", flush=True)
