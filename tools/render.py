# /// script
# requires-python = ">=3.10"
# dependencies = ["playwright==1.58.0"]
# ///
"""index.html のアニメーションを 1 コマずつ書き出して MP4 にする。

準備:   Google Chrome と ffmpeg を入れておく
使い方: uv run tools/render.py landscape
        uv run tools/render.py portrait --seconds 20 --workers 4
"""
import argparse
import subprocess
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
FPS = 60
# (CSS 上の幅, 高さ, 拡大率)。縦はスマホの画面幅で組んで 3 倍で撮る
SIZES = {"landscape": (1920, 1080, 1), "portrait": (360, 640, 3)}

# ブラウザの時計・描画ループ・乱数を差し替え、__step() を呼んだ分だけ時間が進むようにする
FAKE_CLOCK = """(() => {
  let now = 0, queue = [], id = 0, seed = 20270101;
  performance.now = () => now;
  Date.now = () => 1.8e12 + now;
  window.requestAnimationFrame = f => { queue.push([++id, f]); return id; };
  window.cancelAnimationFrame = i => { queue = queue.filter(q => q[0] !== i); };
  Math.random = () => {
    seed = seed + 0x6D2B79F5 | 0;
    let t = Math.imul(seed ^ seed >>> 15, 1 | seed);
    t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
    return ((t ^ t >>> 14) >>> 0) / 4294967296;
  };
  window.__step = n => {
    for (let i = 0; i < n; i++) {
      now += 1000 / FPS;
      const run = queue; queue = [];
      run.forEach(q => q[1](now));
    }
  };
})()""".replace("FPS", str(FPS))


def capture(size, start, end, out):
    """start コマ目まで早送りしてから end の手前までを撮る。乱数の種が同じなので区間どうしがつながる。"""
    w, h, scale = SIZES[size]
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=scale)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.add_init_script(FAKE_CLOCK)
        page.goto((ROOT / "index.html").as_uri() + "?log=0")
        page.add_style_tag(content="#replay { display: none !important; }")
        page.wait_for_function("document.querySelector('#stage').style.visibility === 'visible'", polling=50)
        page.evaluate("n => __step(n)", start + 1)
        for i in range(start, end):
            page.screenshot(path=f"{out}/{i:05d}.jpg", type="jpeg", quality=95)
            page.evaluate("__step(1)")
        browser.close()
    if errors:
        raise RuntimeError("\n".join(errors))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("size", choices=SIZES)
    ap.add_argument("--seconds", type=float, default=20)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--output", type=Path)
    a = ap.parse_args()
    output = a.output or ROOT / "video" / f"newyear2027-{a.size}.mp4"
    output.parent.mkdir(parents=True, exist_ok=True)
    total = round(a.seconds * FPS)
    cuts = [total * i // a.workers for i in range(a.workers + 1)]
    with tempfile.TemporaryDirectory() as tmp:
        with ProcessPoolExecutor(a.workers) as pool:
            jobs = [pool.submit(capture, a.size, s, e, tmp) for s, e in zip(cuts, cuts[1:]) if e > s]
            for j in jobs:
                j.result()
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-y", "-framerate", str(FPS), "-i", f"{tmp}/%05d.jpg",
            "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-c:v", "libx264", "-crf", "18", "-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709", "-movflags", "+faststart", str(output),
        ], check=True)
    print(f"{output} ({total} コマ)")


if __name__ == "__main__":
    main()
