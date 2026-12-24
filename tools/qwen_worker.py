import json
import os
import re
import time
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
SENT_SPLIT = re.compile(
    r"(?<=[.!?\u2026])[\"\u201d\u2019')\]]*\s+(?=[\"\u201c\u2018'(\[]?[A-Z0-9\u00c0-\u00de\u00bf\u00a1])"
)
CJK_SPLIT = re.compile(r"(?<=[\u3002\uff01\uff1f!?])")


def split_sentences(par, lang):
    par = par.strip()
    if not par:
        return []
    if lang in ("ja", "zh"):
        parts = [p.strip() for p in CJK_SPLIT.split(par) if p.strip()]
    else:
        parts = [p.strip() for p in SENT_SPLIT.split(par) if p.strip()]
    return parts or [par]


def parse_numbered(text, n):
    out = {}
    for line in text.splitlines():
        m = re.match(r"^\s*(\d{1,3})\s*[.)\]:\-]\s*(.*)$", line)
        if m:
            out[int(m.group(1))] = m.group(2).strip()
        elif out and line.strip():
            last = max(out)
            out[last] = (out[last] + " " + line.strip()).strip()
    if sorted(out) != list(range(1, n + 1)):
        return None
    if any(not out[i] for i in out):
        return None
    return [out[i] for i in range(1, n + 1)]


def line_ok(src, out, lang):
    if not out.strip() or CJK.search(out):
        return False
    cjk = lang in ("ja", "zh")
    sn = len(src) if cjk else len(src.split())
    on = len(out.split())
    if sn < 4:
        return on >= 1
    ratio = on / sn
    lo, hi = (0.25, 2.8) if cjk else (0.55, 2.3)
    return lo <= ratio <= hi


def pack(sents, start, lang):
    cjk = lang in ("ja", "zh")
    cap = 420 if cjk else 150
    batch, size = [], 0
    for s in sents[start:]:
        n = len(s) if cjk else len(s.split())
        if batch and (size + n > cap or len(batch) >= 6):
            break
        batch.append(s)
        size += n
    return batch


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
        inputs = self.tok(prompt, return_tensors="pt").to("cuda:0")
        kw = dict(max_new_tokens=max_new, repetition_penalty=1.05)
        if temperature > 0:
            kw.update(do_sample=True, temperature=temperature, top_p=0.8, top_k=20)
        else:
            kw.update(do_sample=False, temperature=None, top_p=None, top_k=None)
        torch.cuda.reset_peak_memory_stats(0)
        torch.cuda.synchronize(0)
        start = time.time()
        with torch.no_grad():
            out = self.model.generate(**inputs, **kw)
        torch.cuda.synchronize(0)
        gen = out[0][inputs["input_ids"].shape[1]:]
        stats.add(time.time() - start, int(len(gen)))
        text = self.tok.decode(gen, skip_special_tokens=True)
        return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()

    def translate_batch(self, batch, lang, title, context, temperature, stats):
        system = (
            "You are a verbatim literary translator. Translate EVERY numbered line into English, giving exactly one "
            "English line per input line with the same number. Never merge, skip, shorten, summarise, reorder or add "
            "lines. Translate every detail completely and keep all names and numbers. Output only the numbered English lines."
        )
        user = "Story title: " + title + "\nSource language: " + LANG_NAMES.get(lang, lang) + "\n"
        if context:
            user += "\nFor continuity only, the end of the previous translated text (do not repeat it):\n" + context + "\n"
        user += "\nLines to translate:\n" + "\n".join("%d. %s" % (i + 1, s) for i, s in enumerate(batch))
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        n_in = sum(len(self.tok(s)["input_ids"]) for s in batch)
        return self.generate(messages, min(int(n_in * 1.7) + 60 * len(batch), 2200), temperature, stats)

    def translate_sentences(self, sents, lang, title, context, stats, report):
        out = []
        i = 0
        while i < len(sents):
            batch = pack(sents, i, lang)
            res = None
            for temperature in (0.0, 0.3):
                raw = self.translate_batch(batch, lang, title, context, temperature, stats)
                parsed = parse_numbered(raw, len(batch))
                if parsed and all(line_ok(s, t, lang) for s, t in zip(batch, parsed)):
                    res = parsed
                    break
                report["retries"] += 1
            if res is None:
                res = []
                for s in batch:
                    best = None
                    for temperature in (0.0, 0.3):
                        raw = self.translate_batch([s], lang, title, context, temperature, stats)
                        parsed = parse_numbered(raw, 1)
                        cand = parsed[0] if parsed else raw.strip()
                        if parsed and line_ok(s, cand, lang):
                            best = cand
                            break
                        best = best or cand
                    if not best or not line_ok(s, best, lang):
                        report["bad"].append(s[:40])
                    res.append(best or "")
            out.extend(res)
            i += len(batch)
        return out

    def translate_job(self, job, stats):
        lang = job["lang"]
        paras = [p for p in re.split(r"\n\s*\n", job["text"]) if p.strip()]
        report = {"retries": 0, "bad": []}
        result_paras, src_total, out_total, context = [], 0, 0, ""
        for p in paras:
            sents = split_sentences(p, lang)
            src_total += len(sents)
            en = self.translate_sentences(sents, lang, job["title"], context, stats, report)
            out_total += len([e for e in en if e.strip()])
            result_paras.append(" ".join(en).strip())
            context = result_paras[-1][-500:]
        joined = "\n\n".join(result_paras)
        flags = []
        if out_total != src_total:
            flags.append("sentence-count %d/%d" % (out_total, src_total))
        if report["bad"]:
            flags.append("weak lines: " + "; ".join(report["bad"][:5]))
        if BANNED.search(joined):
            flags.append("banned-term")
        qa = "ok sentences=%d retries=%d" % (src_total, report["retries"])
        if flags:
            qa = "review " + " | ".join(flags) + " | sentences=%d retries=%d" % (src_total, report["retries"])
        return joined, qa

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


if __name__ == "__main__" or os.environ.get("LANE"):
    LANE = os.environ.get("LANE", "strong")
    if LANE == "fast":
        lane = Lane("fast", FAST_MODEL)
    else:
        lane = Lane("strong", STRONG_MODEL)
    lane.run()
    print("Lane finished.", flush=True)
