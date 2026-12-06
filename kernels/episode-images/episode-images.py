import os, sys, subprocess, time, glob, json, base64
SHOTS = json.loads(base64.b64decode('W3sibiI6MSwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIHdpdGggaHVnZSBzaG9ja2VkIGV5ZXMgY2x1dGNoaW5nIGEgYnJpZ2h0IHNob3BwaW5nIGJhZywgY2VudGVyIGZyYW1lLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzYsInN0eWxlIjoiLCBoYW5kLWRyYXduIGRvb2RsZSBpbGx1c3RyYXRpb24sIHRoaWNrIGJsYWNrIG1hcmtlciBvdXRsaW5lcywgZmxhdCBtdXRlZCBjb2xvcnMsIHNpbXBsZSBtaW5pbWFsaXN0IGV4cGxhaW5lciBjYXJ0b29uLCBvbmUgbGFyZ2Ugc3ViamVjdCwgc2ltcGxlIHN0aWNrIGZpZ3VyZSBjaGFyYWN0ZXJzIHdpdGggcm91bmQgd2hpdGUgaGVhZHMgYW5kIHR3byBiaWcgcm91bmQgZXllcywgbm8gdGV4dCIsIm5lZyI6ImJsdXJyeSwgbG93IHF1YWxpdHksIHRleHQsIGxldHRlcnMsIHdvcmRzLCBudW1iZXJzLCB3cml0aW5nLCBzaWduLCBsYWJlbCwgbG9nbywgd2F0ZXJtYXJrLCBwaG90bywgcmVhbGlzdGljLCAzZCByZW5kZXIsIGdyYWRpZW50LCBnbG9zc3ksIGFuaW1lLCBjb2xsYWdlLCBtdWx0aXBsZSBwYW5lbHMsIGV4dHJhIGxpbWJzLCBleHRyYSBmaW5nZXJzLCBkZWZvcm1lZCwgdGhyZWUgZXllcywgZXh0cmEgZXllcywgdHdvIGhlYWRzIn0seyJuIjoyLCJ3aG8iOiIiLCJwIjoiQSBnaWFudCByZWQgZG9sbGFyIGljb24gb2JqZWN0IGhvdmVyaW5nIGFib3ZlIGEgY3Jvd2RlZCBzaGVsZiwgY2VudGVyZWQsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjozLCJ3aG8iOiIiLCJwIjoiQSBzdGljayBmaWd1cmUgd2l0aCBleWVzIHdpZGUsIGFybSByZWFjaGluZyB0b3dhcmQgYSBnbG93aW5nIHByaWNlIHRhZywgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6NCwid2hvIjoiIiwicCI6IkEgYXJtIGhvbGRpbmcgYSBmb2xkZWQgaWNvbiB3aXRoIG5vIHdyaXRpbmcsIGhvdmVyaW5nIG92ZXIgYSBicmlnaHQgbGlnaHQgYnVsYiwgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6NSwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIHdpdGggZWFnZXIgZXllcyBzdGFyaW5nIGF0IGEgZmxhc2hpbmcgJ05PVycgYnV0dG9uLCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjo2LCJ3aG8iOiIiLCJwIjoiQSB2aW50YWdlIG9iamVjdCBwYWdlIHR1cm5lZCB0byAxOTQ4LCBsYXJnZSBvYmplY3QsIGNlbnRlciwgcGxhaW4gbGlnaHQgZ3JleSBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjcsIndobyI6IiIsInAiOiJBIHNpbXBsZSBmYWN0b3J5IHNpbGhvdWV0dGUgd2l0aCBzbW9rZSwgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6OCwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIHdpdGggYSBwdXp6bGVkIGV4cHJlc3Npb24gaG9sZGluZyBhIHRob3VnaHQgYnViYmxlIGNvbnRhaW5pbmcgYSB0aW55IHByb2R1Y3QsIGNlbnRlciwgcGxhaW4gbGlnaHQgZ3JleSBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjksIndobyI6IiIsInAiOiJBIHN0aWNrIGZpZ3VyZSB3aXRoIGV5ZXMgY2xvc2VkLCBoZWFkIHRpbHRlZCwgaW5kaWNhdGluZyBhIGRlY2lzaW9uIHdpdGhvdXQgdGhvdWdodCwgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MTAsIndobyI6IiIsInAiOiJBIHN0aWNrIGZpZ3VyZSB3aXRoIGEgc3Ryb25nIHVyZ2UgZXhwcmVzc2lvbiwgYXJtIHJlYWNoaW5nIHRvd2FyZCBhIGdsb3dpbmcgb2JqZWN0LCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjoxMSwid2hvIjoiIiwicCI6IkEgYnJpZ2h0IHJlZCAnQlVZIE5PVycgYnV0dG9uIHB1bHNpbmcsIGNlbnRlcmVkLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MTIsIndobyI6IiIsInAiOiJBIHN0aWNrIGZpZ3VyZSB0dXJuaW5nIGF3YXkgZnJvbSBhIHByb2R1Y3QsIGV5ZXMgZG93bmNhc3QsIGNlbnRlciwgcGxhaW4gbGlnaHQgZ3JleSBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjEzLCJ3aG8iOiIiLCJwIjoiQSBsYXJnZSBoZWFydC1zaGFwZWQgdGhvdWdodCBidWJibGUgYWJvdmUgYSBzdGljayBmaWd1cmUsIGNlbnRlciwgcGxhaW4gbGlnaHQgZ3JleSBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjE0LCJ3aG8iOiIiLCJwIjoiQSBzdGljayBmaWd1cmUgd2l0aCBjb25mbGljdGVkIGV5ZWJyb3dzLCBhIHRob3VnaHQgYnViYmxlIHNob3dpbmcgYSBjYW5keSBiYXIgYW5kIGEgd2FsbGV0LCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjoxNSwid2hvIjoiIiwicCI6IkZvdXIgZGlzdGluY3QgaWNvbnMgcGxhaW4gMS00IGZsb2F0aW5nIGFyb3VuZCBhIHN0aWNrIGZpZ3VyZSwgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MTYsIndobyI6IiIsInAiOiJBIHN0aWNrIGZpZ3VyZSBicmVha2luZyBhIGNoYWluLCBleGFnZ2VyYXRlZCBtb3Rpb24sIGNlbnRlciwgcGxhaW4gbGlnaHQgZ3JleSBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjE3LCJ3aG8iOiIiLCJwIjoiQSBzdGljayBmaWd1cmUgd2l0aCBhIGxpZ2h0YnVsYiBhYm92ZSBoZWFkLCByZW1lbWJlcmluZyBhbiBpdGVtLCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjoxOCwid2hvIjoiIiwicCI6IkEgc2ltcGxlIGdyb2NlcnkgaXRlbSAoYnJlYWQpIHBsYWNlZCBvbiBhIHNoZWxmLCBsYXJnZSwgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MTksIndobyI6IiIsInAiOiJBIHN0aWNrIGZpZ3VyZSBnYXppbmcgYXQgYSBzaGlueSBuZXcgZ2FkZ2V0IG9uIGEgcGVkZXN0YWwsIGNlbnRlciwgcGxhaW4gbGlnaHQgZ3JleSBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjIwLCJ3aG8iOiIiLCJwIjoiQSBsYXJnZSBwbGFpbiBob3ZlcmluZyBvdmVyIHRoZSBuZXcgZ2FkZ2V0LCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjoyMSwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIHdpdGggYSBzbHkgZ3JpbiBob2xkaW5nIGEgY2xpcGJvYXJkIHBsYWluICdwbGFubmVkIGltcHVsc2UnLCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjoyMiwid2hvIjoiIiwicCI6IkEgd2lkZSB2aWV3IG9mIGEgc3RvcmUgYWlzbGUsIHN0aWNrIGZpZ3VyZSBlbnRlcmluZyB3aXRoIGEgbGlzdCwgY2VudGVyLCBicmlnaHQgc2hvcCBpbnRlcmlvciBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjIzLCJ3aG8iOiIiLCJwIjoiQSBzdGljayBmaWd1cmUgc3RhbmRpbmcgc3RpbGwsIGV5ZXMgc2Nhbm5pbmcgc2hlbHZlcywgd2FpdGluZywgY2VudGVyLCBicmlnaHQgc2hvcCBpbnRlcmlvciBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjI0LCJ3aG8iOiIiLCJwIjoiQSBzdGljayBmaWd1cmUgd2l0aCBhIG5hbWUgdGFnICdIYXdraW5zIFN0ZXJuJyBwb2ludGluZyBhdCBhIGljb24gb2YgaW1wdWxzZSB0eXBlcywgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MjUsIndobyI6IiIsInAiOiJBIHNpbXBsZSBzdG9yZSBjYXNoIHJlZ2lzdGVyIHdpdGggY29pbnMgc3BpbGxpbmcgb3V0LCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjoyNiwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIHdpdGggYSB3b3JyaWVkIGV4cHJlc3Npb24gaG9sZGluZyBhIGNsb3NlZCBib29rc3RvcmUgaWNvbiwgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MjcsIndobyI6IiIsInAiOiJBIHN0YWNrIG9mIGVtcHR5IHNoZWx2ZXMsIG5vIGJvb2tzLCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjoyOCwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIGFycmFuZ2luZyBzbWFsbCBpdGVtcyBvbiBhIHNoZWxmLCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjoyOSwid2hvIjoiIiwicCI6IkEgYnJpZ2h0IGNhbmR5IGJhciBwbGFjZWQgb24gYSBzbWFsbCBzdGFuZCBuZWFyIGNoZWNrb3V0LCBsYXJnZSwgY2VudGVyLCBicmlnaHQgc2hvcCBpbnRlcmlvciBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjMwLCJ3aG8iOiIiLCJwIjoiQSBzdGljayBmaWd1cmUgb2JzZXJ2aW5nIHRoZSBjYW5keSBiYXIsIGV5ZXMgd2lkZSwgY2VudGVyLCBicmlnaHQgc2hvcCBpbnRlcmlvciBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjMxLCJ3aG8iOiIiLCJwIjoiQSByZXRybyAxOTYwcyBzdG9yZWZyb250IHdpdGggYSBpY29uICdCb29rc3RvcmUnLCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjozMiwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIG93bmVyIGxvb2tpbmcgYXQgYSBsZWRnZXIgd2l0aCBsb3cgb2JqZWN0LCBzbHVtcGVkIHNob3VsZGVycywgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MzMsIndobyI6IiIsInAiOiJBIHN0aWNrIGZpZ3VyZSB0aGlua2luZywgdGhvdWdodCBidWJibGUgc2hvd2luZyBhIGNsb3NlZCBzaG9wLCBjZW50ZXIsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjozNCwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIHdpdGggYSB3b3JyaWVkIGZhY2UgaG9sZGluZyBhIGljb24gJ09ubHkgZXNzZW50aWFscycsIGNlbnRlciwgcGxhaW4gbGlnaHQgZ3JleSBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjM1LCJ3aG8iOiIiLCJwIjoiQSBhcm0gcGxhY2luZyBjYW5keSBiYXJzIG9uIGEgY2hlY2tvdXQgY291bnRlciwgbGFyZ2UsIGNlbnRlciwgYnJpZ2h0IHNob3AgaW50ZXJpb3IgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjozNiwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIHJlYWNoaW5nIGZvciBhIGNhbmR5IGJhciBhdCBjaGVja291dCwgZXllcyBnbGVlZnVsLCBjZW50ZXIsIGJyaWdodCBzaG9wIGludGVyaW9yIGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MzcsIndobyI6IiIsInAiOiJBIG1hc3NpdmUgcGlsZSBvZiBjb2lucyBzcGlsbGluZyBmcm9tIGEgYmFnLCBjZW50ZXIsIHdhcm0geWVsbG93IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6MzgsIndobyI6IiIsInAiOiJBIHN0aWNrIGZpZ3VyZSB3aXRoIGFybXMgcmFpc2VkLCBzbWlsaW5nLCBzdXJyb3VuZGVkIGJ5IGZsb2F0aW5nIGRvbGxhciBvYmplY3QsIGNlbnRlciwgd2FybSB5ZWxsb3cgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn0seyJuIjozOSwid2hvIjoiIiwicCI6IkEgc3RpY2sgZmlndXJlIGNvdmVyaW5nIGVhcnMgd2hpbGUgYSBvYmplY3Qgd2hpc3BlcnMsIGNlbnRlciwgcGxhaW4gbGlnaHQgZ3JleSBiYWNrZ3JvdW5kIiwidyI6MTAyNCwiaCI6NTc2fSx7Im4iOjQwLCJ3aG8iOiIiLCJwIjoiQSBzdGljayBmaWd1cmUgd2l0aCBhIG1hZ25pZnlpbmcgZ2xhc3MgZXhhbWluaW5nIGEgdGlueSBpbXB1bHNlIHRhZywgY2VudGVyLCBwbGFpbiBsaWdodCBncmV5IGJhY2tncm91bmQiLCJ3IjoxMDI0LCJoIjo1NzZ9LHsibiI6NDEsIndobyI6IiIsInAiOiJBIHN0aWNrIGZpZ3VyZSBzdGFuZGluZyBjYWxtbHksIGFybSByYWlzZWQsIHBsYWluIGFib3ZlIGhlYWQsIHBsYWluIGxpZ2h0IGdyZXkgYmFja2dyb3VuZCIsInciOjEwMjQsImgiOjU3Nn1d').decode())
W = '/kaggle/working'
MODEL = os.environ.get('WAN_MODEL', '')
STYLE = ', clean-line cartoon illustration, bold black outlines, flat vibrant colors, extreme caricature, exaggerated expressive cartoon character, big head with two simple round eyes, one masculine man with short hair, simple full body pose, comic book energy, white background, no text'
NEG = 'blurry, low quality, text, letters, words, numbers, writing, sign, label, logo, watermark, deformed, mutated, disfigured, photo, realistic, feminine, woman, girl, anime, collage, multiple panels, extra limbs, extra arms, extra hands, extra fingers, six fingers, deformed hands, three eyes, extra eyes, two heads, merged bodies, fused bodies, duplicate, clone, crowd, group'
NEG = SHOTS[0].get('neg') or NEG
STYLE = SHOTS[0].get('style') or STYLE
if len(sys.argv) > 1:
    # ---- worker: one per GPU ----
    g = int(sys.argv[1])
    import torch, gc
    from diffusers import AutoencoderKLWan, WanPipeline
    from transformers import UMT5EncoderModel, AutoTokenizer
    mine = SHOTS[g::2]
    t0 = time.time()
    te = UMT5EncoderModel.from_pretrained(MODEL, subfolder='text_encoder', torch_dtype=torch.float16, device_map='cuda')
    tok = AutoTokenizer.from_pretrained(MODEL, subfolder='tokenizer')
    vae = AutoencoderKLWan.from_pretrained(MODEL, subfolder='vae', torch_dtype=torch.float32)
    pipe = WanPipeline.from_pretrained(MODEL, text_encoder=te, tokenizer=tok, vae=vae, torch_dtype=torch.float16)
    # encode every prompt once, then drop the 11 GB text encoder so the transformer runs fully on the GPU
    emb = {}
    ne = None
    with torch.no_grad():
        for s in mine:
            pe, ne = pipe.encode_prompt(prompt=s['p'] + STYLE, negative_prompt=NEG, do_classifier_free_guidance=True, device='cuda')
            emb[int(s['n'])] = pe.cpu()
        ne = ne.cpu() if ne is not None else None
    pipe.text_encoder = None
    del te; gc.collect(); torch.cuda.empty_cache()
    pipe.transformer.to('cuda'); pipe.vae.to('cuda')
    print('GPU%d READY %.0f s, %d shots' % (g, time.time() - t0, len(mine)), flush=True)
    for s in mine:
        n = int(s['n']); t = time.time()
        w, h = int(s.get('w', 1024)), int(s.get('h', 576))
        ok = False
        for attempt in (1, 2):
            try:
                r = pipe(prompt_embeds=emb[n].to('cuda', torch.float16), negative_prompt_embeds=ne.to('cuda', torch.float16),
                         height=h, width=w, num_frames=1, num_inference_steps=32, guidance_scale=5.0,
                         generator=torch.Generator('cuda').manual_seed(1000 + n + attempt), output_type='pil')
                r.frames[0][0].convert('RGB').save('%s/out/%02d.jpg' % (W, n), quality=92)
                ok = True; break
            except Exception as e:
                print('FAILED', n, repr(e)[:300], flush=True)
        print('RENDER %02d gpu %d %.1f s ok=%s' % (n, g, time.time() - t, ok), flush=True)
    sys.exit(0)
# ---- main ----
START = time.time()
import threading
LIMIT = 900 + 60 * len(SHOTS)
def watchdog():
    while True:
        time.sleep(5)
        if time.time() - START > LIMIT:
            print('WATCHDOG: exceeded %d s, aborting to protect the GPU quota' % LIMIT, flush=True)
            os._exit(2)
threading.Thread(target=watchdog, daemon=True).start()
os.makedirs(W + '/out', exist_ok=True)
subprocess.run('nvidia-smi -L', shell=True)
t = time.time()
subprocess.run('pip install -q -U diffusers transformers accelerate sentencepiece ftfy hf_transfer', shell=True)
print('PIP SECONDS', int(time.time() - t), flush=True)
t = time.time()
# the HF download is far faster than reading the mounted dataset (~130 s vs ~500 s)
try:
    os.environ['HF_HUB_ENABLE_HF_TRANSFER'] = '1'
    from huggingface_hub import snapshot_download
    os.environ['WAN_MODEL'] = snapshot_download('Wan-AI/Wan2.1-T2V-1.3B-Diffusers')
    print('HF DOWNLOAD SECONDS', int(time.time() - t), flush=True)
except Exception as e:
    print('HF download failed, falling back to dataset', repr(e)[:200], flush=True)
    _mc = glob.glob('/kaggle/input/**/model_index.json', recursive=True)
    if not _mc:
        subprocess.run('ls -laR /kaggle/input | head -60', shell=True)
        sys.exit(1)
    os.environ['WAN_MODEL'] = os.path.dirname(_mc[0])
me = os.path.abspath(__file__)
ps = [subprocess.Popen([sys.executable, me, str(g)], env=dict(os.environ, CUDA_VISIBLE_DEVICES=str(g))) for g in (0, 1)]
for p in ps: p.wait()
print('TOTAL', int(time.time() - START), 's', flush=True)
subprocess.run('ls -la %s/out | head -60' % W, shell=True)
