"""播放器端到端测试（只用合成测试用例）：
1. 跨域 iframe：宿主页面和播放器分别在两个端口，用 postMessage 控制；
2. 同页 JS：window.unppt；
3. 原生 App WebView：模拟 Android 注入的 window.UnpptNative。

用法：python tools/check-player.py [chromium|firefox|webkit]
"""
from __future__ import annotations

import functools
import http.server
import json
import shutil
import subprocess
import sys
import threading
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CACHE, ROOT  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

OUT = CACHE / "player-test"
BROWSER = sys.argv[1] if len(sys.argv) > 1 else "chromium"


def serve(directory: Path):
    class Quiet(http.server.SimpleHTTPRequestHandler):
        """支持 Range 请求：Chromium 在不支持 Range 的服务器上拖不动视频进度（真实的 Web 服务器都支持）"""
        def log_message(self, *a):
            pass

        def send_head(self):
            rng = self.headers.get("Range", "")
            path = Path(self.translate_path(self.path))
            if not rng.startswith("bytes=") or not path.is_file():
                return super().send_head()
            size = path.stat().st_size
            a, _, b = rng[6:].split(",")[0].partition("-")
            start = int(a) if a else max(0, size - int(b))
            end = min(size - 1, int(b)) if a and b else size - 1
            f = open(path, "rb")
            f.seek(start)
            self.send_response(206)
            self.send_header("Content-Type", self.guess_type(str(path)))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            self.range_left = end - start + 1
            return f

        def copyfile(self, src, dst):
            left = getattr(self, "range_left", None)
            if left is None:
                return super().copyfile(src, dst)
            while left > 0:
                buf = src.read(min(65536, left))
                if not buf:
                    break
                dst.write(buf)
                left -= len(buf)
    handler = functools.partial(Quiet, directory=str(directory))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def check(cond, msg):
    print(("通过  " if cond else "失败  ") + msg)
    if not cond:
        check.failed += 1


check.failed = 0


def main():
    subprocess.run(["node", "scripts/build.mjs"], cwd=ROOT, check=True, capture_output=True)
    player_dir = OUT / "player"
    host_dir = OUT / "host"
    for d in (player_dir, host_dir):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-basic.pptx", "--output", "single", "-o", str(player_dir / "index.html"), "-q", "--system-fonts"], cwd=ROOT, check=True)
    shutil.copy(ROOT / "examples/iframe-host.html", host_dir / "index.html")
    shutil.copy(ROOT / "packages/player/dist/host.js", host_dir / "host.js")
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-iterate.pptx", "--output", "single", "-o", str(player_dir / "iterate.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-path.pptx", "--output", "single", "-o", str(player_dir / "path.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-emphasis.pptx", "--output", "single", "-o", str(player_dir / "emph.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/transitions.pptx", "--output", "single", "-o", str(player_dir / "trans.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/transitions-more.pptx", "--output", "single", "-o", str(player_dir / "trans2.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-entrance.pptx", "--output", "single", "-o", str(player_dir / "entr.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/hidden-slides.pptx", "--output", "single", "-o", str(player_dir / "hidden.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/media-background.pptx", "--output", "single", "-o", str(player_dir / "bgm.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/transition-morph.pptx", "--output", "single", "-o", str(player_dir / "morph.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/text-embedded-fonts.pptx", "--output", "single", "-o", str(player_dir / "embfont.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-repeat.pptx", "--output", "single", "-o", str(player_dir / "repeat.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/slide-timings.pptx", "--output", "single", "-o", str(player_dir / "timing.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-sound.pptx", "--output", "single", "-o", str(player_dir / "sound.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-build.pptx", "--output", "single", "-o", str(player_dir / "build.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-after.pptx", "--output", "single", "-o", str(player_dir / "after.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/anim-text-emphasis.pptx", "--output", "single", "-o", str(player_dir / "textemph.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/media-video.pptx", "--output", "single", "-o", str(player_dir / "video.html"), "-q"], cwd=ROOT, check=True)
    # 全屏播放：把 media-video 第 1 页的视频改成"全屏播放"（p:video fullScrn="1"）再转换
    full = OUT / "video-full.pptx"
    with zipfile.ZipFile(ROOT / "testcases/media-video.pptx") as zin, zipfile.ZipFile(full, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "ppt/slides/slide1.xml":
                data = data.replace(b"<p:video>", b'<p:video fullScrn="1">')
            zout.writestr(item, data)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", str(full), "--output", "single", "-o", str(player_dir / "videofull.html"), "-q"], cwd=ROOT, check=True)
    subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", "testcases/media-volume.pptx", "--output", "single", "-o", str(player_dir / "volume.html"), "-q"], cwd=ROOT, check=True)
    s1, player_url = serve(player_dir)
    s2, host_url = serve(host_dir)

    with sync_playwright() as p:
        # 静音：测试会播放动画声音和切换声音（其中有循环的），不能吵到人
        mute = {"args": ["--mute-audio"]} if BROWSER == "chromium" else {"firefox_user_prefs": {"media.volume_scale": "0.0"}}
        b = getattr(p, BROWSER).launch(**mute)
        print(f"浏览器：{BROWSER}")
        # ---------------- 1. 跨域 iframe
        page = b.new_page()
        page.goto(f"{host_url}/index.html?src={player_url}/index.html")
        page.wait_for_function("window.deck !== undefined")
        st = page.evaluate("window.deck.ready")
        check(st["slideCount"] == 1 and st["stepCount"] == 5, f"跨域 iframe 收到 ready：{st}")
        st = page.evaluate("window.deck.next()")
        check(st["step"] == 1, f"next 之后到第 1 步：{st}")
        frame = page.frame_locator("iframe")
        hidden = frame.locator("[data-uid].unppt-hide").count()
        check(hidden == 3, f"第 1 步后还有 3 个形状处于隐藏：{hidden}")
        st = page.evaluate("window.deck.goto(0, 4)")
        check(st["step"] == 4, f"goto(0,4)：{st}")
        page.wait_for_timeout(100)
        hidden = frame.locator("[data-uid].unppt-hide").count()
        check(hidden == 0, f"第 4 步全部出现：{hidden}")
        st = page.evaluate("window.deck.next()")
        page.wait_for_timeout(1200)
        hidden = frame.locator("[data-uid].unppt-hide").count()
        check(st["step"] == 5 and hidden == 1, f"第 5 步是退出动画，结束后 1 个隐藏：{st} {hidden}")
        events = page.evaluate("document.getElementById('log').textContent")
        check("change" in events, "宿主收到了 change 事件")
        page.evaluate("window.deck.next()")
        page.wait_for_timeout(200)
        events = page.evaluate("document.getElementById('log').textContent")
        check("end" in events, "最后一步之后 next 收到 end 事件")

        # ---------------- 2. 同页 JS + 3. 原生 WebView
        page2 = b.new_page()
        page2.add_init_script("window.__native = []; window.UnpptNative = { postMessage: (m) => window.__native.push(m) };")
        page2.goto(f"{player_url}/index.html?slide=0&step=2")
        page2.wait_for_function("window.unppt !== undefined")
        st = page2.evaluate("window.unppt.getState()")
        check(st["step"] == 2, f"URL 参数打开到第 2 步：{st}")
        st = page2.evaluate("window.unppt.prev()")
        check(st["step"] == 1, f"同页 JS prev：{st}")
        reply = json.loads(page2.evaluate("""window.unppt.handle('{"cmd":"goto","args":{"slide":0,"step":3}}')"""))
        check(reply["ok"] and reply["result"]["step"] == 3, f"原生 handle 指令：{reply}")
        native = page2.evaluate("window.__native")
        kinds = [json.loads(m).get("event", "reply") for m in native]
        check("ready" in kinds and "change" in kinds and "reply" in kinds, f"原生端收到消息：{kinds}")
        bad = json.loads(page2.evaluate("window.unppt.handle('not json')"))
        check(not bad["ok"], "非法指令返回错误而不是崩溃")

        # ---------------- 4. 文字逐字动画
        page4 = b.new_page()
        page4.goto(f"{player_url}/iterate.html")
        page4.wait_for_function("window.unppt !== undefined")
        page4.evaluate("window.unppt.next()")
        page4.wait_for_timeout(200)
        js = """(() => { const el = document.querySelector('.unppt-slide [data-uid]:not(.unppt-hide) text')?.closest('[data-uid]');
          const ts = Array.from(el ? el.querySelectorAll('tspan') : []).filter(t => t.textContent.trim());
          const op = ts.map(t => Number(getComputedStyle(t).fillOpacity));
          return [ts.length, op.filter(o => o > 0.01).length, op.filter(o => o < 0.01).length]; })()"""
        n, shown, hidden_ = page4.evaluate(js)
        check(n > 10 and shown > 0 and hidden_ > 0, f"逐字淡入播到一半：{n} 个字，已开始出现 {shown}，未出现 {hidden_}")
        page4.wait_for_timeout(3000)
        n, shown, hidden_ = page4.evaluate(js)
        check(n > 10 and shown == n, f"逐字淡入播完全部出现：{n} 个字，已出现 {shown}")
        # 逐字飞入：每个字拆成单独的 text，中途有的在路上，播完全部落回原位
        page4.evaluate("window.unppt.goto(0, 2)")
        page4.evaluate("window.unppt.next()")
        page4.wait_for_timeout(250)
        js4 = r"""(() => { const us = Array.from(document.querySelectorAll('div.unppt-slide .unppt-unit'));
          return [us.length, us.filter(u => getComputedStyle(u).transform !== 'none' && !/^matrix\(1, 0, 0, 1, 0, 0\)$/.test(getComputedStyle(u).transform)).length]; })()"""
        mid4 = page4.evaluate(js4)
        page4.wait_for_timeout(2500)
        end4 = page4.evaluate(js4)
        check(mid4[0] > 10 and mid4[1] > 0 and end4[1] == 0, f"逐字飞入中途有字在路上、播完落回原位：{mid4} -> {end4}")
        page4.evaluate("window.unppt.goto(0, 3)")
        page4.evaluate("window.unppt.next()")
        page4.wait_for_timeout(4000)
        hidden = page4.locator("[data-uid].unppt-hide").count()
        check(hidden == 1, f"逐字退出播完后整个形状隐藏：{hidden}")
        st = page4.evaluate("window.unppt.prev()")
        page4.wait_for_timeout(100)
        hidden = page4.locator("[data-uid].unppt-hide").count()
        check(hidden == 0, f"退回上一步后全部可见：{hidden}")

        # ---------------- 5. 路径动画沿路径移动（第一个是闭合的圆形路径，终点回到原处）
        page5 = b.new_page()
        page5.goto(f"{player_url}/path.html")
        page5.wait_for_function("window.unppt !== undefined")
        page5.evaluate("window.unppt.next()")
        page5.wait_for_timeout(700)
        mid = page5.evaluate("""(() => { const el = document.querySelector('.unppt-slide [data-uid]');
          const m = new DOMMatrix(getComputedStyle(el).transform); return [m.e, m.f]; })()""")
        page5.wait_for_timeout(2500)
        end = page5.evaluate("""(() => { const el = document.querySelector('.unppt-slide [data-uid]');
          const m = new DOMMatrix(getComputedStyle(el).transform); return [m.e, m.f]; })()""")
        check(abs(mid[0]) + abs(mid[1]) > 20, f"圆形路径播放中途离开了原位：{[round(v) for v in mid]}")
        check(abs(end[0]) + abs(end[1]) < 2, f"圆形路径播完回到原位：{[round(v) for v in end]}")

        # ---------------- 6. 脉冲（放大再复原）：中途放大，播完复原
        page6 = b.new_page()
        page6.goto(f"{player_url}/emph.html?slide=0&step=1")
        page6.wait_for_function("window.unppt !== undefined")
        page6.evaluate("window.unppt.next()")
        page6.wait_for_timeout(250)
        js6 = """(() => { const el = Array.from(document.querySelectorAll('.unppt-slide [data-uid]')).filter(e => /^s[0-9]+$/.test(e.getAttribute('data-uid')))[1];
          const m = new DOMMatrix(getComputedStyle(el).transform); return m.a; })()"""
        mid = page6.evaluate(js6)
        page6.wait_for_timeout(1000)
        end = page6.evaluate(js6)
        check(mid > 1.01 and abs(end - 1) < 0.001, f"脉冲中途放大、播完复原：{mid:.3f} -> {end:.3f}")

        # ---------------- 7. 各种页面切换：翻页播完后只剩新的一页，没有脚本错误
        # 播完后旧页移除、新页上没有残留的遮罩、裁剪、滤镜
        errors = []
        bad = []
        total = 0
        for deck, wait in (("trans.html", 2300), ("trans2.html", 1300)):
            page7 = b.new_page()
            page7.on("pageerror", lambda e: errors.append(str(e)))
            page7.goto(f"{player_url}/{deck}?timings=0")
            page7.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
            n = page7.evaluate("window.unppt.getState()")["slideCount"]
            total += n - 1
            for k in range(1, n):
                page7.evaluate("window.unppt.next()")
                page7.wait_for_timeout(wait)
                st = page7.evaluate("window.unppt.getState()")["slide"]
                left = page7.evaluate("[document.querySelectorAll('div.unppt-slide').length, (() => { const s = document.querySelector('div.unppt-slide').style; return [s.clipPath, s.maskImage, s.webkitMaskImage, s.filter, s.opacity, s.transform].map((v) => v || '').join(''); })()]")
                if st != k or left != [1, ""]:
                    bad.append((deck, k, st, left))
            page7.close()
        check(total > 40 and not bad and not errors, f"{total} 种切换都正常结束：{bad[:3]} {errors[:2]}")

        # ---------------- 8. 进入效果（形状、轮子、百叶窗……）：播放中途有裁剪，播完完整显示
        page8 = b.new_page()
        errors8 = []
        page8.on("pageerror", lambda e: errors8.append(str(e)))
        page8.goto(f"{player_url}/entr.html")
        page8.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        js8 = """(k) => { const el = Array.from(document.querySelectorAll('div.unppt-slide [data-uid]')).filter(e => /^s[0-9]+$/.test(e.getAttribute('data-uid')))[k];
          return getComputedStyle(el).clipPath; }"""
        bad8 = []
        for k in (0, 6, 7):   # 方框向内、轮子、百叶窗
            page8.evaluate(f"window.unppt.goto(0, {k})")
            page8.evaluate("window.unppt.next()")
            page8.wait_for_timeout(200)
            mid = page8.evaluate(js8, k)
            page8.wait_for_timeout(2200)
            end = page8.evaluate(js8, k)
            if mid in ("none", "") or end not in ("none", ""):
                bad8.append((k, mid[:30], end[:30]))
        check(not bad8 and not errors8, f"进入效果播放中途有裁剪、播完完整显示：{bad8} {errors8[:1]}")

        # ---------------- 9. 隐藏的幻灯片：顺序翻页跳过，超链接可以跳过去，从隐藏页继续往后
        page9 = b.new_page()
        page9.goto(f"{player_url}/hidden.html")
        page9.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        seq = [page9.evaluate("window.unppt.getState()")["slide"]]
        seq.append(page9.evaluate("window.unppt.next()")["slide"])
        page9.evaluate("window.unppt.goto(0, 0)")
        page9.wait_for_timeout(100)
        page9.click("div.unppt-slide [data-link]")
        page9.wait_for_timeout(200)
        seq.append(page9.evaluate("window.unppt.getState()")["slide"])
        seq.append(page9.evaluate("window.unppt.next()")["slide"])
        check(seq == [0, 2, 1, 2], f"隐藏页：顺序翻页跳过、链接能跳过去、之后继续往后：{seq}")

        # ---------------- 10. 背景音乐跨 3 页播放：翻页不停，超出范围停止
        page10 = b.new_page()
        page10.goto(f"{player_url}/bgm.html")
        page10.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        outside = """Array.from(document.querySelectorAll('audio')).filter(a => !a.closest('div.unppt-slide')).map(a => a.loop)"""
        page10.evaluate("window.unppt.next()")
        r10 = [page10.evaluate(outside)]
        for k in (1, 2, 3):
            page10.evaluate(f"window.unppt.goto({k}, 0)")
            r10.append(page10.evaluate(outside))
        check(r10 == [[True], [True], [True], []], f"背景音乐跨页、循环、超出范围停止：{r10}")
        page10.evaluate("window.unppt.goto(0, 0)")
        page10.evaluate("window.unppt.next()")
        t10 = page10.evaluate("(() => { const a = document.querySelector('audio'); return [a.dataset.trimStart, a.dataset.trimEnd, Math.round(a.currentTime * 100) / 100]; })()")
        check(t10 == ['0.3', '0.2', 0.3], f"剪裁过的音频从剪裁起点开始：{t10}")

        # ---------------- 11. 平滑切换：同名对象中途在旧位置和新位置之间（新旧两份交叉淡化），播完只剩新页
        page11 = b.new_page()
        errors11 = []
        page11.on("pageerror", lambda e: errors11.append(str(e)))
        page11.goto(f"{player_url}/morph.html")
        page11.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        js11 = """(() => { const s = document.querySelectorAll('div.unppt-slide'); const cur = s[s.length - 1];
          const els = Array.from(cur.querySelectorAll('[data-name="圆"]'));
          return [s.length, els.length, els.every(e => getComputedStyle(e).transform !== 'none')]; })()"""
        page11.evaluate("window.unppt.next()")
        page11.wait_for_timeout(1000)
        mid11 = page11.evaluate(js11)
        page11.wait_for_timeout(1500)
        end11 = page11.evaluate(js11)
        check(mid11 == [2, 2, True] and end11 == [1, 1, False] and not errors11, f"平滑切换中途变形、播完复原：{mid11} -> {end11} {errors11[:1]}")

        # ---------------- 12. 演示文稿里嵌入的字体（MicroType Express 解压后再子集化）：浏览器能正常加载
        page12 = b.new_page()
        page12.goto(f"{player_url}/embfont.html")
        page12.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        st12 = page12.evaluate("""(async () => { await document.fonts.ready; const fs = Array.from(document.fonts).filter(f => f.family.includes('unppt-f'));
          await Promise.all(fs.map(f => f.load().catch(() => null))); return fs.map(f => f.status); })()""")
        check(len(st12) == 2 and all(s == "loaded" for s in st12), f"嵌入字体加载成功：{st12}")

        # ---------------- 13. 动画重复和自动翻转：重复次数、播完翻回原样、"直到下一次单击"被点击打断
        page13 = b.new_page()
        errors13 = []
        page13.on("pageerror", lambda e: errors13.append(str(e)))
        page13.goto(f"{player_url}/repeat.html")
        page13.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        iters = "(() => Array.from(document.getAnimations()).map(a => a.effect.getComputedTiming().iterations))()"
        page13.evaluate("window.unppt.next()")
        it1 = page13.evaluate(iters)
        page13.evaluate("window.unppt.next()")
        page13.wait_for_timeout(200)
        it2 = page13.evaluate(iters)
        page13.wait_for_timeout(4500)
        tf2 = page13.evaluate("(() => { const el = Array.from(document.querySelectorAll('div.unppt-slide [data-uid]')).filter(e => /^s[0-9]+$/.test(e.getAttribute('data-uid')))[1]; return getComputedStyle(el).transform; })()")
        page13.evaluate("window.unppt.goto(0, 3)")
        page13.evaluate("window.unppt.next()")
        page13.wait_for_timeout(300)
        it4 = page13.evaluate(iters)
        st13 = page13.evaluate("window.unppt.next()")
        page13.wait_for_timeout(100)
        left = page13.evaluate("document.getAnimations().length")
        check(2 in it1 and 2 in it2 and tf2 in ("none", "matrix(1, 0, 0, 1, 0, 0)") and None in [None if x != x or x == float("inf") else 0 for x in it4] and left == 0 and not errors13,
              f"重复 2 次 {it1}、自动翻转 {it2} 播完复原 {tf2}、一直重复 {it4} 点击后停止 {left} {errors13[:1]}")

        # ---------------- 14. 按计时自动放映：3 秒换片、单击动画自动依次播放、等动画播完再换片、单击不换片、循环放映
        page14 = b.new_page()
        page14.goto(f"{player_url}/timing.html")
        page14.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        seq14 = []
        for t in (1000, 2600, 2000, 2600):   # 约 1s、3.6s、5.6s、8.2s
            page14.wait_for_timeout(t)
            st = page14.evaluate("window.unppt.getState()")
            seq14.append((st["slide"], st["step"]))
        page14.mouse.click(300, 300)
        page14.wait_for_timeout(300)
        after_click = page14.evaluate("window.unppt.getState()")["slide"]
        looped = page14.evaluate("window.unppt.next()")["slide"]
        check(seq14[0] == (0, 0) and seq14[1][0] == 1 and seq14[1][1] >= 1 and seq14[2][0] == 2 and seq14[3][0] == 3 and after_click == 3 and looped == 0,
              f"自动放映的时间线 {seq14}、单击不换片 {after_click}、循环回到 {looped}")
        page14b = b.new_page()
        page14b.goto(f"{player_url}/timing.html?slide=0")
        page14b.wait_for_function("window.unppt !== undefined")
        page14b.wait_for_timeout(3500)
        check(page14b.evaluate("window.unppt.getState()")["slide"] == 0, "用 slide 参数打开到某页时不自动放映（截图、预览用）")

        # ---------------- 15. 动画声音、切换声音：点击动画时出声，切换到带声音的页时换成循环的切换声音，"停止前一声音"的页停掉
        page15 = b.new_page()
        page15.goto(f"{player_url}/sound.html")
        page15.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        js15 = "(() => { const a = document.querySelectorAll('audio[data-unppt-sound]'); return [a.length, a.length ? a[0].getAttribute('src') : '', a.length ? a[0].loop : null]; })()"
        before15 = page15.evaluate(js15)
        page15.evaluate("window.unppt.next()")
        s1_15 = page15.evaluate(js15)
        page15.evaluate("window.unppt.next()")
        s2_15 = page15.evaluate(js15)
        page15.evaluate("window.unppt.next()")
        s3_15 = page15.evaluate(js15)
        check(before15[0] == 0 and s1_15[0] == 1 and s1_15[1].endswith(".wav") and not s1_15[2] and s2_15[0] == 1 and s2_15[2] is True and s3_15[0] == 0,
              f"动画声音 {s1_15}、循环的切换声音 {s2_15}、停止前一声音 {s3_15}")

        # ---------------- 16. SmartArt 逐个动画：每点一次多出现一个形状
        page16 = b.new_page()
        page16.goto(f"{player_url}/build.html")
        page16.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        js16 = "Array.from(document.querySelectorAll('div.unppt-slide [data-uid*=\"d\"]')).filter((e) => !e.closest('.unppt-hide')).length"
        seen16 = [page16.evaluate(js16)]
        for _ in range(5):
            page16.evaluate("window.unppt.next()")
            page16.wait_for_timeout(700)
            seen16.append(page16.evaluate(js16))
        check(seen16 == [0, 1, 2, 3, 4, 5], f"SmartArt 逐个出现：{seen16}")
        # 图表按系列、按类别：先出现背景（坐标轴、网格、图例，两段），再逐个系列（每个 4 根柱）或逐个分类（每个 3 根柱）
        jsc = "Array.from(document.querySelectorAll('div.unppt-slide [data-uid*=\"c\"]')).filter((e) => !e.closest('.unppt-hide')).length"
        charts16 = []
        for slide, clicks in ((1, 4), (2, 5)):
            page16.evaluate(f"window.unppt.goto({slide}, 0)")
            page16.wait_for_timeout(200)
            seq = [page16.evaluate(jsc)]
            for _ in range(clicks):
                page16.evaluate("window.unppt.next()")
                page16.wait_for_timeout(700)
                seq.append(page16.evaluate(jsc))
            charts16.append(seq)
        check(charts16 == [[0, 2, 6, 10, 14], [0, 2, 5, 8, 11, 14]], f"图表按系列 {charts16[0]}、按类别 {charts16[1]} 逐个出现")

        # ---------------- 17. 动画播放后：下次单击时变暗；播放后隐藏；下次单击后隐藏
        page17 = b.new_page()
        page17.goto(f"{player_url}/after.html")
        page17.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        jsdim = "['s2p0','s2p1','s2p2'].map((u) => { const t = document.querySelector('[data-uid=\"' + u + '\"] text'); return t ? getComputedStyle(t).fill : ''; })"
        dims = []
        for _ in range(3):
            page17.evaluate("window.unppt.next()")
            page17.wait_for_timeout(800)
            dims.append([c == "rgb(166, 166, 166)" for c in page17.evaluate(jsdim)])
        page17.evaluate("window.unppt.goto(1, 0)")
        vis = []
        for _ in range(3):
            page17.evaluate("window.unppt.next()")
            page17.wait_for_timeout(900)
            vis.append(page17.evaluate("['s2','s3','s4'].filter((u) => { const e = document.querySelector('[data-uid=\"' + u + '\"]'); return e && !e.closest('.unppt-hide'); })"))
        check(dims == [[False, False, False], [True, False, False], [True, True, False]] and vis == [[], ["s3"], ["s4"]],
              f"播放后变暗 {dims}、播放后隐藏 / 下次单击后隐藏 {vis}")

        # ---------------- 18. 文字强调：颜色保留；更改字形、加粗闪烁、样式强调只在效果过程中；下划线保留；字号放大保留
        page18 = b.new_page()
        page18.goto(f"{player_url}/textemph.html")
        page18.wait_for_function("window.unppt !== undefined && !!document.querySelector('div.unppt-slide')")
        js18 = """(u) => { const g = document.querySelector('[data-uid="' + u + '"]'); const t = g.querySelector('text'); const s = getComputedStyle(t);
                  return [s.fill, s.fontWeight, s.textDecorationLine || s.textDecoration, getComputedStyle(g).transform]; }"""
        mid18, end18 = [], []
        for k in range(6):
            page18.evaluate("window.unppt.next()")
            page18.wait_for_timeout(300)
            mid18.append(page18.evaluate(js18, f"s{k + 2}"))
            page18.wait_for_timeout(1000)
            end18.append(page18.evaluate(js18, f"s{k + 2}"))
        ok18 = (end18[0][0] == "rgb(233, 113, 50)" and mid18[1][1] in ("700", "bold") and end18[1][1] in ("400", "normal")
                and end18[2][1] in ("400", "normal") and mid18[3][0] == "rgb(233, 113, 50)" and end18[3][0] == "rgb(0, 0, 0)"
                and "underline" in end18[4][2] and end18[5][3].startswith("matrix(1.5"))
        check(ok18, f"文字强调 中途 {mid18} 结束 {end18}")

        # ---------------- 19. 视频：鼠标移上去出现控制条；点视频播放、不翻页；拖进度；进度条上按方向键不翻页
        page19 = b.new_page(viewport={"width": 960, "height": 540})
        page19.goto(f"{player_url}/video.html?timings=0")
        page19.wait_for_function("window.unppt !== undefined && !!document.querySelector('video')")
        vb = page19.evaluate("(() => { const r = document.querySelector('video').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        page19.mouse.move(vb[0], vb[1])
        page19.wait_for_timeout(300)
        bar19 = page19.evaluate("getComputedStyle(document.querySelector('.unppt-mbar')).display")
        page19.mouse.click(vb[0], vb[1])
        page19.wait_for_timeout(1200)
        play19 = [page19.evaluate("!document.querySelector('video').paused"), page19.evaluate("window.unppt.getState()")["slide"]]
        sb = page19.evaluate("(() => { const r = document.querySelector('.unppt-mbar input').getBoundingClientRect(); return [r.x + r.width * 0.75, r.y + r.height / 2]; })()")
        page19.mouse.click(sb[0], sb[1])
        page19.wait_for_timeout(200)
        t19 = page19.evaluate("document.querySelector('video').currentTime")
        page19.keyboard.press("ArrowRight")
        page19.wait_for_timeout(200)
        slide19 = page19.evaluate("window.unppt.getState()")["slide"]
        check(bar19 == "flex" and play19 == [True, 0] and t19 > 2 and slide19 == 0,
              f"视频控制条 {bar19}、点击播放 {play19}、拖进度到 {t19:.1f} 秒、进度条上按方向键不翻页 {slide19}")

        # ---------------- 20. 媒体淡入：播放开头音量从 0 慢慢升到 1（淡入时长在元素的 data-fade-in 上）
        page20 = b.new_page(viewport={"width": 960, "height": 540})
        page20.goto(f"{player_url}/video.html?timings=0")
        page20.wait_for_function("window.unppt !== undefined && !!document.querySelector('video')")
        page20.evaluate("document.querySelector('video').dataset.fadeIn = '3'")
        vb20 = page20.evaluate("(() => { const r = document.querySelector('video').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        page20.mouse.click(vb20[0], vb20[1])
        page20.wait_for_timeout(900)
        v20 = page20.evaluate("[document.querySelector('video').volume, document.querySelector('video').currentTime]")
        check(0 < v20[0] < 0.6 and v20[1] > 0.3, f"视频淡入：播放 {v20[1]:.1f} 秒时音量 {v20[0]:.2f}")

        # ---------------- 21. 全屏播放的视频：点击后整页盖上视频播放、不翻页；点它暂停；翻页后去掉
        page21 = b.new_page(viewport={"width": 960, "height": 540})
        page21.goto(f"{player_url}/videofull.html?timings=0")
        page21.wait_for_function("window.unppt !== undefined && !!document.querySelector('video')")
        vb21 = page21.evaluate("(() => { const r = document.querySelector('video').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        page21.mouse.click(vb21[0], vb21[1])
        page21.wait_for_timeout(1000)
        f21 = page21.evaluate("""(() => { const v = document.querySelector('video.unppt-full'); if (!v) return null;
            const r = v.getBoundingClientRect(), p = v.parentElement.getBoundingClientRect();
            return [!v.paused, Math.round(r.width - p.width), Math.round(r.height - p.height)]; })()""")
        s21 = page21.evaluate("window.unppt.getState()")["slide"]
        page21.mouse.click(480, 270)
        page21.wait_for_timeout(300)
        p21 = page21.evaluate("document.querySelector('video.unppt-full')?.paused")
        page21.evaluate("window.unppt.goto({slide: 1})")
        page21.wait_for_timeout(300)
        g21 = page21.evaluate("document.querySelectorAll('video.unppt-full').length")
        check(f21 == [True, 0, 0] and s21 == 0 and p21 is True and g21 == 0,
              f"全屏播放：盖满整页并播放 {f21}、不翻页 {s21}、点它暂停 {p21}、翻页后去掉 {g21}")

        # ---------------- 21b. 音量：初始音量和静音按 PowerPoint 的设置；喇叭按钮上弹出竖向滑块，拖它改音量；点喇叭静音；都不翻页
        MV = "(() => { const m = document.querySelector('video,audio'); return [m.volume, m.muted]; })()"
        CENTER = "(sel) => { const r = document.querySelector(sel).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.y, r.height]; }"

        def volume_page(slide):
            pg = b.new_page(viewport={"width": 960, "height": 540})
            pg.goto(f"{player_url}/volume.html?timings=0&slide={slide}")
            pg.wait_for_function("window.unppt !== undefined && !!document.querySelector('video,audio')")
            return pg

        def hover_speaker(pg):
            """鼠标移到媒体上（出现控制条），再移到喇叭按钮上（弹出滑块）；返回喇叭按钮的中心"""
            m = pg.evaluate(CENTER, "[data-link=media]")
            pg.mouse.move(m[0], m[1])
            pg.wait_for_timeout(300)
            sp = pg.evaluate(CENTER, ".unppt-vol button")
            pg.mouse.move(sp[0], sp[1], steps=8)
            pg.wait_for_timeout(200)
            return sp

        pv0 = volume_page(0)
        init0 = pv0.evaluate(MV)
        pv1 = volume_page(1)
        init1 = pv1.evaluate(MV)
        pv2 = volume_page(2)
        init2 = pv2.evaluate(MV) + [pv2.evaluate("document.querySelector('audio').dataset.volume")]
        check(init0 == [0.5, False] and init1 == [0.25, False] and init2 == [0.8, True, "0.8"],
              f"初始音量按 PowerPoint 的设置：不写 vol 的音频 {init0}、25% 的视频 {init1}、静音的音频 {init2}")
        sp = hover_speaker(pv1)
        pop = pv1.evaluate("[getComputedStyle(document.querySelector('.unppt-vpop')).display, document.querySelector('.unppt-vpop input').value]")
        popr = pv1.evaluate(CENTER, ".unppt-vpop")
        rng = pv1.evaluate(CENTER, ".unppt-vpop input")
        # 滑块是竖的（高大于宽），在喇叭按钮上方；点靠上的位置 = 调大
        vertical = rng[3] > 60 and popr[2] + popr[3] <= sp[1]
        pv1.mouse.move(rng[0], rng[2] + rng[3] * 0.1, steps=5)
        pv1.mouse.down()
        pv1.mouse.up()
        up = pv1.evaluate(MV)
        pv1.mouse.move(rng[0], rng[2] + rng[3] * 0.1)
        pv1.mouse.down()
        pv1.mouse.move(rng[0], rng[2] + rng[3] * 0.7, steps=6)
        pv1.mouse.up()
        down = pv1.evaluate(MV)
        check(pop == ["block", "25"] and vertical and up[0] > 0.8 and 0.1 < down[0] < 0.5 and pv1.evaluate("window.unppt.getState()")["slide"] == 1,
              f"音量滑块：弹出 {pop}、竖向且在按钮上方 {vertical}、点上端后音量 {up[0]}、往下拖后 {down[0]}，不翻页")
        pv1.mouse.click(sp[0], sp[1])
        muted = pv1.evaluate(MV) + [pv1.evaluate("document.querySelector('.unppt-vol button').classList.contains('unppt-muted')")]
        pv1.mouse.click(sp[0], sp[1])
        unmuted = pv1.evaluate(MV)
        check(muted == [down[0], True, True] and unmuted == [down[0], False] and pv1.evaluate("window.unppt.getState()")["slide"] == 1,
              f"点喇叭静音 {muted}、再点恢复 {unmuted}，音量不变、不翻页")
        hover_speaker(pv2)
        rng2 = pv2.evaluate(CENTER, ".unppt-vpop input")
        shown2 = pv2.evaluate("document.querySelector('.unppt-vpop input').value")
        pv2.mouse.click(rng2[0], rng2[2] + rng2[3] * 0.5)
        drag2 = pv2.evaluate(MV)
        check(shown2 == "0" and not drag2[1] and 0.3 < drag2[0] < 0.7, f"静音时滑块在 {shown2}，往上拖恢复出声 {drag2}")
        # 音量和淡入相乘：25% 的视频淡入 3 秒，播放不到 1 秒时音量在 0 和 0.25×0.6 之间
        pv1.evaluate("(() => { const v = document.querySelector('video'); v.dataset.volume = '0.25'; v.dataset.fadeIn = '3'; })()")
        vc = pv1.evaluate(CENTER, "video")
        pv1.mouse.click(vc[0], vc[1])
        pv1.wait_for_timeout(900)
        fade = pv1.evaluate("[document.querySelector('video').volume, document.querySelector('video').currentTime]")
        check(0 < fade[0] < 0.15 and fade[1] > 0.3, f"音量和淡入相乘：播放 {fade[1]:.1f} 秒时音量 {fade[0]:.3f}")
        for pg in (pv0, pv1, pv2):
            pg.close()

        # ---------------- 22. 放映习惯：B 黑屏、任意键回来（不翻页）、W 白屏、点击回来、输入页码回车跳页
        page22 = b.new_page(viewport={"width": 960, "height": 540})
        page22.goto(f"{player_url}/trans.html?timings=0")
        page22.wait_for_function("window.unppt !== undefined")
        page22.mouse.click(480, 270)
        page22.wait_for_timeout(1500)
        s0 = page22.evaluate("window.unppt.getState()")["slide"]
        blank = "(() => { const b = document.querySelector('.unppt-blank'); return b && getComputedStyle(b).display !== 'none' ? getComputedStyle(b).backgroundColor : null; })()"
        page22.keyboard.press("b")
        k1 = page22.evaluate(blank)
        page22.keyboard.press("ArrowRight")
        page22.wait_for_timeout(200)
        k2 = [page22.evaluate(blank), page22.evaluate("window.unppt.getState()")["slide"]]
        page22.keyboard.press("w")
        k3 = page22.evaluate(blank)
        page22.mouse.click(480, 270)
        page22.wait_for_timeout(200)
        k4 = [page22.evaluate(blank), page22.evaluate("window.unppt.getState()")["slide"]]
        page22.keyboard.press("5")
        page22.keyboard.press("Enter")
        page22.wait_for_timeout(300)
        k5 = page22.evaluate("window.unppt.getState()")["slide"]
        check(k1 == "rgb(0, 0, 0)" and k2 == [None, s0] and k3 == "rgb(255, 255, 255)" and k4 == [None, s0] and k5 == 4,
              f"黑屏 {k1}、按键回来不翻页 {k2}、白屏 {k3}、点击回来不翻页 {k4}、输入 5 回车跳到第 {k5 + 1} 页")

        # ---------------- 移动端视口
        mobile = {"is_mobile": True} if BROWSER != "firefox" else {}
        page3 = b.new_page(viewport={"width": 390, "height": 844}, has_touch=True, **mobile)
        page3.goto(f"{player_url}/index.html")
        page3.wait_for_function("window.unppt !== undefined")
        box = page3.evaluate("(() => { const r = document.querySelector('.unppt-slide').getBoundingClientRect(); return [r.width, r.height]; })()")
        check(abs(box[0] - 390) < 1, f"手机竖屏宽度撑满、按比例缩放：{box}")
        b.close()
    s1.shutdown()
    s2.shutdown()
    print("\n全部通过" if not check.failed else f"\n{check.failed} 项失败")
    sys.exit(1 if check.failed else 0)


if __name__ == "__main__":
    main()
