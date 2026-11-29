# ---- paste into the Kaggle notebook simoncreaty/episode-images-qwen -------------
# Nothing else in the kernel has to change except where the reference images of a
# shot are collected (see USAGE at the bottom). Shots without `ref_b64` behave
# exactly as before.
import base64, os

REAL_DIR = "/kaggle/working/real_refs"
os.makedirs(REAL_DIR, exist_ok=True)


def real_item_ref(shot):
    """Path of the real-item reference (cutout on light gray) for this shot, or None."""
    b64 = shot.get("ref_b64")
    if not b64:
        return None
    try:
        path = os.path.join(REAL_DIR, "item_%s.%s" % (shot["n"], shot.get("ref_ext", "jpg")))
        with open(path, "wb") as f:
            f.write(base64.b64decode(b64))
        return path
    except Exception as e:  # never break the shot because of the item
        print("real item ref failed for shot", shot.get("n"), e, flush=True)
        return None


# USAGE -------------------------------------------------------------------------
# 1) wherever the notebook builds the list of reference images for a shot
#    (the character image picked by shot["who"], passed to sd-cli as -r <file> /
#    to sd-server as a reference/edit image), append the item AFTER the character:
#
#        refs = [char_path_for(shot["who"])]          # existing line(s), unchanged
#        item = real_item_ref(shot)
#        if item: refs.append(item)                   # <-- new: the "last reference image"
#
#    The prompt is already adapted by the workflow ("...object shown in the last
#    reference image..."), do not touch shot["p"].
#
# 2) retry without the item if the render with it fails or produces no file:
#
#        ok = render(shot, refs)                      # your existing render call
#        if not ok and item:
#            render(shot, refs[:-1], prompt=shot.get("p0", shot["p"]))   # normal image
#
# 3) keep the output name exactly as today (the workflow pastes the cutout over it).
# ------------------------------------------------------------------------------
