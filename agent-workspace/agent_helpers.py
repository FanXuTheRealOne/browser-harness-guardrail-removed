"""
Agent-editable helpers for browser-harness.

Loaded automatically by browser_harness.helpers._load_agent_helpers().
Add recaptcha / captcha automation helpers here.
"""

import base64
import json
import os
import time
from io import BytesIO
from pathlib import Path
from urllib.parse import urlparse

# Import browser-harness core helpers.  These are available because
# helpers.py loads this file after it has finished defining them.
import browser_harness.helpers as _bh


def _cdp(method, **kwargs):
    return _bh.cdp(method, **kwargs)


def _js(expression, target_id=None):
    return _bh.js(expression, target_id=target_id)


def _click_at_xy(x, y):
    return _bh.click_at_xy(x, y)


def _bframe_frame_id():
    """Find the reCAPTCHA challenge (bframe) frame id via Page.getFrameTree."""
    tree = _cdp("Page.getFrameTree")

    def walk(node):
        frame = node.get("frame", {})
        url = frame.get("url", "")
        if "/recaptcha/api2/bframe" in url:
            return frame.get("id")
        for child in node.get("childFrames", []):
            found = walk(child)
            if found:
                return found
        return None

    return walk(tree.get("frameTree", {}))


def _anchor_frame_id():
    """Find the reCAPTCHA anchor checkbox frame id."""
    tree = _cdp("Page.getFrameTree")

    def walk(node):
        frame = node.get("frame", {})
        url = frame.get("url", "")
        if "/recaptcha/api2/anchor" in url:
            return frame.get("id")
        for child in node.get("childFrames", []):
            found = walk(child)
            if found:
                return found
        return None

    return walk(tree.get("frameTree", {}))


def _get_bframe_iframe_box():
    """Return the bounding box of the bframe iframe element in viewport coords."""
    expr = """
    (() => {
      const f = Array.from(document.querySelectorAll('iframe')).find(i => i.src.includes('bframe'));
      if (!f) return null;
      const r = f.getBoundingClientRect();
      return {x: r.x, y: r.y, w: r.width, h: r.height, src: f.src};
    })()
    """
    return _js(expr)


def _query_in_bframe(expression):
    """Execute JS inside the reCAPTCHA bframe iframe using an isolated world."""
    frame_id = _bframe_frame_id()
    if not frame_id:
        return None
    world = _cdp("Page.createIsolatedWorld", frameId=frame_id, worldName="bh-agent")
    ctx_id = world["executionContextId"]
    return _cdp(
        "Runtime.evaluate",
        expression=expression,
        contextId=ctx_id,
        returnByValue=True,
    )


def recaptcha_challenge_present():
    """True if a reCAPTCHA image challenge (bframe) is currently visible."""
    box = _get_bframe_iframe_box()
    if not box:
        return False
    # iframe may exist but be invisible (size 0) when challenge is closed
    return box.get("w", 0) > 50 and box.get("h", 0) > 50


def recaptcha_checkbox_checked():
    """True if the anchor checkbox shows the green checkmark."""
    frame_id = _anchor_frame_id()
    if not frame_id:
        return False
    world = _cdp("Page.createIsolatedWorld", frameId=frame_id, worldName="bh-agent")
    ctx_id = world["executionContextId"]
    try:
        r = _cdp(
            "Runtime.evaluate",
            expression="document.querySelector('.recaptcha-checkbox-checkmark')?.style.display !== 'none' || document.querySelector('.recaptcha-checkbox')?.getAttribute('aria-checked') === 'true'",
            contextId=ctx_id,
            returnByValue=True,
        )
        return bool(r.get("result", {}).get("value"))
    except Exception:
        return False


def get_recaptcha_challenge_info():
    """
    Extract task text and tile geometry from a visible reCAPTCHA image challenge.

    Returns {
        "task": "选择所有包含 小轿车 的图片",
        "iframe_box": {"x": 85, "y": 92, "w": 400, "h": 580},
        "tiles": [
            {"idx": 0, "cx": 155, "cy": 282},
            ...
        ],
        "verify": {"cx": 427, "cy": 643},
        "grid": "3x3"
    }
    """
    box = _get_bframe_iframe_box()
    if not box:
        return None

    ix, iy = box["x"], box["y"]

    # Try to read task text from inside bframe
    task = None
    try:
        r = _query_in_bframe(
            "document.querySelector('.rc-imageselect-instructions')?.innerText || "
            "document.querySelector('.rc-imageselect-desc-wrapper')?.innerText || "
            "document.querySelector('.rc-imageselect-desc-no-canonical')?.innerText"
        )
        task = r.get("result", {}).get("value", "") if r else ""
    except Exception:
        task = ""

    # Try 3x3 then 4x4 grid selectors
    tiles = []
    grid = None
    for sel, name in [
        ("table.rc-imageselect-table-33 td", "3x3"),
        ("table.rc-imageselect-table-44 td", "4x4"),
        ("table.rc-imageselect-table-42 td", "4x2"),
        ("table.rc-imageselect-table-14 td", "1x4"),
    ]:
        try:
            r = _query_in_bframe(
                f"Array.from(document.querySelectorAll('{sel}')).map(t=>{{"
                f"const r=t.getBoundingClientRect();"
                f"return {{x:r.x,y:r.y,w:r.width,h:r.height,cx:r.x+r.width/2,cy:r.y+r.height/2}}}})"
            )
            vals = r.get("result", {}).get("value", []) if r else []
            if vals:
                grid = name
                for i, v in enumerate(vals):
                    tiles.append({
                        "idx": i,
                        "cx": ix + v["cx"],
                        "cy": iy + v["cy"],
                        "x": ix + v["x"],
                        "y": iy + v["y"],
                        "w": v["w"],
                        "h": v["h"],
                    })
                break
        except Exception:
            continue

    # Verify button
    verify = None
    try:
        r = _query_in_bframe(
            "(() => { const b = document.querySelector('#recaptcha-verify-button'); "
            "if (!b) return null; const r = b.getBoundingClientRect(); "
            "return {cx: r.x + r.width/2, cy: r.y + r.height/2}; })()"
        )
        v = r.get("result", {}).get("value") if r else None
        if v:
            verify = {"cx": ix + v["cx"], "cy": iy + v["cy"]}
    except Exception:
        pass

    return {
        "task": task.strip() if task else "",
        "iframe_box": box,
        "tiles": tiles,
        "verify": verify,
        "grid": grid or "unknown",
    }


def _device_pixel_ratio():
    """Return window.devicePixelRatio for coordinate->pixel scaling."""
    try:
        return float(_js("window.devicePixelRatio") or 1)
    except Exception:
        return 1.0


def capture_recaptcha_challenge(path=None, crop_to_challenge=True):
    """
    Save a screenshot of the reCAPTCHA challenge area.

    Args:
        path: output PNG path.
        crop_to_challenge: if True, crop the full-page screenshot to just
            the bframe iframe, so the agent has less visual noise.

    Returns the saved PNG path.
    """
    path = path or str(Path.home() / "Desktop" / "recaptcha_challenge.png")
    r = _cdp("Page.captureScreenshot", format="png")
    data = base64.b64decode(r["data"])

    if crop_to_challenge:
        try:
            from PIL import Image
            box = _get_bframe_iframe_box()
            if box:
                dpr = _device_pixel_ratio()
                img = Image.open(BytesIO(data))
                left = int(box["x"] * dpr)
                top = int(box["y"] * dpr)
                right = int((box["x"] + box["w"]) * dpr)
                bottom = int((box["y"] + box["h"]) * dpr)
                # Clamp to image bounds
                right = min(right, img.width)
                bottom = min(bottom, img.height)
                if right > left and bottom > top:
                    img = img.crop((left, top, right, bottom))
                    img.save(path)
                    return path
        except Exception:
            pass

    with open(path, "wb") as f:
        f.write(data)
    return path


def crop_recaptcha_tiles(info=None, screenshot_path=None, output_dir=None):
    """
    Crop individual tile images from a challenge screenshot.

    Returns a list of absolute paths like:
        ["/tmp/recaptcha_tiles/tile_00.png", ...]

    This makes it easier/faster for the agent to inspect each tile.
    """
    info = info or get_recaptcha_challenge_info()
    if not info:
        return []
    screenshot_path = screenshot_path or capture_recaptcha_challenge()
    output_dir = output_dir or str(Path(screenshot_path).parent / "recaptcha_tiles")
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    try:
        from PIL import Image
    except ImportError:
        raise RuntimeError("PIL is required for crop_recaptcha_tiles; install with: uv pip install pillow")

    img = Image.open(screenshot_path)
    dpr = _device_pixel_ratio()
    paths = []
    for t in info["tiles"]:
        # screenshot is already cropped to iframe and at device-pixel scale
        left = int((t["x"] - info["iframe_box"]["x"]) * dpr)
        top = int((t["y"] - info["iframe_box"]["y"]) * dpr)
        right = left + int(t["w"] * dpr)
        bottom = top + int(t["h"] * dpr)
        # sanity clamp
        left = max(0, left)
        top = max(0, top)
        right = min(right, img.width)
        bottom = min(bottom, img.height)
        if right <= left or bottom <= top:
            paths.append(None)
            continue
        tile_img = img.crop((left, top, right, bottom))
        tile_path = os.path.join(output_dir, f"tile_{t['idx']:02d}.png")
        tile_img.save(tile_path)
        paths.append(tile_path)
    return paths


def composite_recaptcha_tiles(info=None, screenshot_path=None, output_path=None, max_dim=1200):
    """
    Build ONE numbered composite image of all challenge tiles.

    Much faster for the agent than opening 9/16 separate files.
    Returns the path to the composite PNG.
    """
    info = info or get_recaptcha_challenge_info()
    if not info:
        return None

    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        raise RuntimeError("PIL is required; install with: uv pip install pillow")

    screenshot_path = screenshot_path or capture_recaptcha_challenge()
    tile_paths = crop_recaptcha_tiles(info, screenshot_path)

    # Determine grid dimensions from tile count
    n = len(tile_paths)
    if n == 9:
        cols, rows = 3, 3
    elif n == 16:
        cols, rows = 4, 4
    elif n == 8:
        cols, rows = 4, 2
    elif n == 4:
        cols, rows = 2, 2
    elif n == 2:
        cols, rows = 2, 1
    else:
        cols = int(n ** 0.5) or 1
        rows = (n + cols - 1) // cols

    valid = [p for p in tile_paths if p]
    if not valid:
        return None
    sample = Image.open(valid[0])
    tw, th = sample.size

    # Resize tiles so the final composite isn't enormous
    scale = 1.0
    composite_w = cols * tw
    composite_h = rows * th
    if max(composite_w, composite_h) > max_dim:
        scale = max_dim / max(composite_w, composite_h)
        tw = int(tw * scale)
        th = int(th * scale)
        composite_w = cols * tw
        composite_h = rows * th

    composite = Image.new("RGB", (composite_w, composite_h), (255, 255, 255))
    draw = ImageDraw.Draw(composite)

    # Try to load a font; fall back to default
    font = None
    for font_name in ("/System/Library/Fonts/Helvetica.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
        try:
            font = ImageFont.truetype(font_name, int(24 * scale))
            break
        except Exception:
            pass
    if font is None:
        try:
            font = ImageFont.load_default()
        except Exception:
            font = None

    for idx, path in enumerate(tile_paths):
        if not path:
            continue
        col = idx % cols
        row = idx // cols
        tile = Image.open(path)
        tile = tile.resize((tw, th), Image.Resampling.LANCZOS)
        x = col * tw
        y = row * th
        composite.paste(tile, (x, y))
        # Draw number label
        label = str(idx)
        if font:
            bbox = draw.textbbox((0, 0), label, font=font)
            lw, lh = bbox[2] - bbox[0], bbox[3] - bbox[1]
        else:
            lw, lh = 12, 12
        # black background pill for contrast
        margin = 4
        draw.rectangle([x + 2, y + 2, x + lw + margin * 2 + 2, y + lh + margin * 2 + 2], fill=(0, 0, 0))
        draw.text((x + margin + 2, y + margin + 2), label, fill=(255, 255, 255), font=font)

    output_path = output_path or str(Path(screenshot_path).parent / "recaptcha_composite.png")
    composite.save(output_path)
    return output_path


def _bframe_text():
    """Return visible text inside the bframe iframe, if any."""
    try:
        r = _query_in_bframe("document.body?.innerText || ''")
        return r.get("result", {}).get("value", "") if r else ""
    except Exception:
        return ""


def recaptcha_status():
    """
    Quick state check. Returns one of:
        "passed"       - checkbox is checked, no challenge visible
        "challenge"    - image challenge is visible
        "expired"      - previous challenge timed out, need to re-click checkbox
        "idle"         - no challenge, checkbox not checked (e.g. before clicking)
    """
    if recaptcha_checkbox_checked() and not recaptcha_challenge_present():
        return "passed"
    if recaptcha_challenge_present():
        txt = _bframe_text()
        if any(k in txt for k in ("已过期", "expired", "re-verify", "重新选中")):
            return "expired"
        return "challenge"
    return "idle"


def recaptcha_next_move(screenshot_path=None, composite=True):
    """
    Agent-optimized single-step helper.

    Returns a compact dict. The agent should look at 'composite' (or 'screenshot'),
    then reply with tile indices like [0,2,4].

    Example output:
        {
          "status": "challenge",
          "task": "选择所有包含 小轿车 的图片",
          "grid": "3x3",
          "composite": "/Users/xufan/Desktop/recaptcha_composite.png",
          "screenshot": "/Users/xufan/Desktop/recaptcha_move.png",
          "tiles": 9
        }

    Args:
        screenshot_path: optional base path for generated images.
        composite: if True (default), generate one numbered grid image of all tiles.
            Set to False to only get the full challenge screenshot.
    """
    status = recaptcha_status()
    if status == "passed":
        return {"status": "passed"}
    if status == "expired":
        return {"status": "expired", "message": "challenge timed out; click the recaptcha checkbox again"}
    if status != "challenge":
        return {"status": status, "message": "click the recaptcha checkbox first to trigger a challenge"}

    info = get_recaptcha_challenge_info()
    screenshot_path = screenshot_path or str(Path.home() / "Desktop" / "recaptcha_move.png")
    capture_recaptcha_challenge(screenshot_path, crop_to_challenge=True)

    result = {
        "status": "challenge",
        "task": info["task"].replace("\n", " ").strip(),
        "grid": info["grid"],
        "screenshot": screenshot_path,
        "tiles": len(info["tiles"]),
    }

    if composite:
        result["composite"] = composite_recaptcha_tiles(info, screenshot_path)

    return result


def click_recaptcha_tiles(tile_indices, info=None):
    """
    Click a list of tile indices (0-based) in the current reCAPTCHA challenge.
    Does NOT click verify.
    """
    info = info or get_recaptcha_challenge_info()
    if not info:
        raise RuntimeError("no recaptcha challenge visible")
    tiles = info["tiles"]
    for idx in tile_indices:
        if idx < 0 or idx >= len(tiles):
            raise ValueError(f"tile index {idx} out of range (0-{len(tiles)-1})")
        t = tiles[idx]
        _click_at_xy(t["cx"], t["cy"])
        time.sleep(0.15)


def click_recaptcha_verify(info=None):
    """Click the blue verify button inside the reCAPTCHA challenge."""
    info = info or get_recaptcha_challenge_info()
    if not info or not info.get("verify"):
        raise RuntimeError("verify button not found")
    v = info["verify"]
    _click_at_xy(v["cx"], v["cy"])


def solve_recaptcha_image_challenge(
    decide_tiles=None,
    max_attempts=5,
    screenshot_dir=None,
    submit_form=True,
):
    """
    Orchestrate solving a reCAPTCHA image challenge.

    Args:
        decide_tiles: callable(task_text: str, screenshot_path: str, tiles: list) -> list[int]
            If None, falls back to printing the challenge and asking via input().
        max_attempts: how many challenge grids to attempt before giving up.
        screenshot_dir: where to save challenge screenshots.
        submit_form: whether to click the host page's submit button after reCAPTCHA passes.

    Returns:
        {"success": bool, "attempts": int, "message": str}
    """
    screenshot_dir = screenshot_dir or str(Path.home() / "Desktop")
    Path(screenshot_dir).mkdir(parents=True, exist_ok=True)

    for attempt in range(1, max_attempts + 1):
        if not recaptcha_challenge_present():
            if recaptcha_checkbox_checked():
                break
            # Maybe challenge hasn't appeared yet; wait a moment
            time.sleep(1)
            if not recaptcha_challenge_present():
                if recaptcha_checkbox_checked():
                    break
                return {"success": False, "attempts": attempt - 1, "message": "challenge did not appear"}

        info = get_recaptcha_challenge_info()
        path = os.path.join(screenshot_dir, f"recaptcha_attempt_{attempt}.png")
        capture_recaptcha_challenge(path)

        print(f"[recaptcha] attempt {attempt}: {info['grid']} grid, task: {info['task']}")
        print(f"[recaptcha] screenshot: {path}")

        if decide_tiles:
            indices = decide_tiles(info["task"], path, info["tiles"])
        else:
            print(f"[recaptcha] tile count: {len(info['tiles'])}")
            print("[recaptcha] enter comma-separated tile indices to click (e.g. 0,2,4):")
            raw = input("> ").strip()
            if not raw:
                indices = []
            else:
                indices = [int(x.strip()) for x in raw.split(",") if x.strip()]

        if indices:
            click_recaptcha_tiles(indices, info=info)
            time.sleep(0.3)
        click_recaptcha_verify(info=info)
        time.sleep(2.5)

        # Check outcome
        if recaptcha_checkbox_checked():
            print("[recaptcha] checkbox is checked")
            break
        if not recaptcha_challenge_present():
            # challenge closed; likely passed or failed fatally
            time.sleep(0.5)
            if recaptcha_checkbox_checked():
                break
            # If challenge re-appeared, loop again
    else:
        return {"success": False, "attempts": max_attempts, "message": "max attempts reached"}

    if not recaptcha_checkbox_checked():
        return {"success": False, "attempts": attempt, "message": "challenge closed but checkbox not checked"}

    if submit_form:
        # Find and click the host page submit button
        try:
            nodes = _cdp("Accessibility.getFullAXTree")["nodes"]
            submit_node = None
            for n in nodes:
                role = n.get("role", {})
                name = n.get("name", {})
                role_val = role.get("value", "") if isinstance(role, dict) else str(role)
                name_val = name.get("value", "") if isinstance(name, dict) else str(name)
                if isinstance(name_val, dict):
                    name_val = name_val.get("value", "")
                if role_val == "button" and ("提交" in name_val or "Submit" in name_val):
                    submit_node = n
                    break
            if submit_node:
                box = _cdp("DOM.getBoxModel", backendNodeId=submit_node["backendDOMNodeId"])["model"]["content"]
                x = sum(box[0::2]) / 4
                y = sum(box[1::2]) / 4
                _click_at_xy(x, y)
                time.sleep(2)
                return {"success": True, "attempts": attempt, "message": "submitted form"}
        except Exception as e:
            return {"success": True, "attempts": attempt, "message": f"recaptcha passed but submit failed: {e}"}

    return {"success": True, "attempts": attempt, "message": "recaptcha checkbox checked"}


# ---------------------------------------------------------------------------
# Convenience: a decide_tiles callback that asks the agent via stdin prompt.
# In practice you will pass your own vision/LLM callback to solve_recaptcha_image_challenge().
# ---------------------------------------------------------------------------

def human_tile_decider(task_text, screenshot_path, tiles):
    """Fallback decider: prints task and screenshot path, asks user for indices."""
    print(f"\n[human decider] task: {task_text}")
    print(f"[human decider] screenshot: {screenshot_path}")
    print(f"[human decider] tiles: {len(tiles)}")
    raw = input("Enter tile indices to click (comma separated): ").strip()
    if not raw:
        return []
    return [int(x.strip()) for x in raw.split(",") if x.strip().isdigit()]
