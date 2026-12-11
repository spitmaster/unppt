"""直播课场景的端到端检查（只用合成测试用例）：演绎模式（老师）和观看模式（学生）两个页面，
测试脚本扮演外部程序，把老师端的事件转成学生端的指令，检查两边始终一致。

用法：python tools/check-live.py [chromium|firefox|webkit]
"""
from __future__ import annotations

import functools
import http.server
import math
import shutil
import struct
import subprocess
import sys
import threading
import wave
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CACHE, ROOT  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

OUT = CACHE / "live-test"
BROWSER = sys.argv[1] if len(sys.argv) > 1 else "chromium"
READY = 'window.unppt !== undefined && document.querySelector(".unppt-slide") && !document.querySelector(".unppt-loading")'
STATE = "async () => { const s = await window.unppt.getState(); return [s.slide, s.step] }"
failed = 0


def check(cond, msg):
    global failed
    print(("通过  " if cond else "失败  ") + msg)
    failed += not cond


def convert(case: str, name: str, form: str = "single"):
    out = OUT / name
    args = ["node", "packages/transcoder/dist/cli.js", "convert", f"testcases/{case}.pptx", "-q", "--system-fonts", "--output", form]
    subprocess.run(args + ["-o", str(out if form != "single" else out.with_suffix(".html"))], cwd=ROOT, check=True)
    return (out / "index.html" if form != "single" else out.with_suffix(".html")).resolve().as_uri()


def make_tone(path: Path, seconds: int):
    """一段测试用的正弦音（WAV，8 kHz 单声道）：合成用例里的音视频只有几秒，测追赶要长一点的"""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(3000 * math.sin(i * 2 * math.pi * 440 / 8000))) for i in range(8000 * seconds)))
    return path.resolve().as_uri()


def serve(folder: Path) -> str:
    """在本机起一个只服务这个目录的 HTTP 服务（测 iframe 跨域嵌入用），返回它的地址"""
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(folder)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}"


def relay_changes(t, students):
    """扮演外部程序：把老师端攒下的 change 事件原样交给学生端的 sync；返回转发了几条"""
    q = t.evaluate("(() => { const q = window.__q || []; window.__q = []; return q; })()")
    for s in q:
        for st in students:
            st.evaluate("(x) => window.unppt.sync(x)", s)
    return len(q)


def open_page(b, url: str):
    page = b.new_page(viewport={"width": 960, "height": 540})
    page.goto(url)
    page.wait_for_function(READY, timeout=20000)
    return page


def main():
    subprocess.run(["node", "scripts/build.mjs"], cwd=ROOT, check=True, capture_output=True)
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    hidden = convert("hidden-slides", "hidden")
    with sync_playwright() as p:
        # 静音，并允许没有点击就自动播放（学生端由接口驱动音视频）
        mute = {"args": ["--mute-audio", "--autoplay-policy=no-user-gesture-required"]} if BROWSER == "chromium" else {"firefox_user_prefs": {"media.volume_scale": "0.0", "media.autoplay.default": 0}}
        b = getattr(p, BROWSER).launch(**mute)
        print(f"浏览器：{BROWSER}")

        # ---------------- 观看模式：没有按钮，点击、按键、滑动都不翻页，接口照常
        w = open_page(b, hidden + "?mode=watch")
        check(w.evaluate("!document.querySelector('.unppt-ui')"), "观看模式没有翻页按钮")
        s0 = w.evaluate(STATE)
        w.mouse.click(480, 270)
        w.keyboard.press("ArrowRight")
        w.keyboard.press("End")
        w.keyboard.press("b")
        w.wait_for_timeout(300)
        check(w.evaluate(STATE) == s0 and w.evaluate("!document.querySelector('.unppt-blank.unppt-show')"), f"观看模式点击、按键不翻页、不黑屏：{w.evaluate(STATE)}")
        w.evaluate("window.unppt.next()")
        w.wait_for_function(READY)
        check(w.evaluate(STATE) != s0, f"观看模式接口 next 能翻页：{w.evaluate(STATE)}")
        w.close()

        # ---------------- 演绎模式照旧：有按钮、按键翻页
        t = open_page(b, hidden + "?mode=present")
        check(t.evaluate("!!document.querySelector('.unppt-ui')"), "演绎模式有翻页按钮")
        s0 = t.evaluate(STATE)
        t.keyboard.press("ArrowRight")
        t.wait_for_function(READY)
        check(t.evaluate(STATE) != s0, "演绎模式按键翻页")
        t.close()
        t = open_page(b, hidden + "?mode=present&ui=0")
        s0 = t.evaluate(STATE)
        t.mouse.click(480, 270)
        t.wait_for_function(READY)
        check(t.evaluate("!document.querySelector('.unppt-ui')") and t.evaluate(STATE) != s0, "演绎模式 ui=0：没有按钮，点击照常翻页")
        t.close()

        # ---------------- 同步：老师端一路按键，外部程序把老师的状态用 sync 发给学生（单文件和按需加载两种学生端）
        for case in ("anim-entrance", "transitions"):
            lesson = convert(case, f"{case}-s")
            lesson_paged = convert(case, f"{case}-p", "paged")
            t = open_page(b, lesson + "?mode=present&timings=0")
            students = [open_page(b, lesson + "?mode=watch"), open_page(b, lesson_paged + "?mode=watch")]
            n = t.evaluate("async () => (await window.unppt.getState()).slideCount")
            same, animated, total = True, 0, 0
            for _ in range(min(40, n * 6)):
                t.keyboard.press("ArrowRight")
                ts = t.evaluate(STATE)
                for st in students:
                    st.evaluate("([s, k]) => window.unppt.sync({slide: s, step: k})", ts)
                    # 正好下一步时学生端也在播动画或切换（不是直接跳到结果）
                    animated += st.evaluate("document.getAnimations().length > 0 || document.querySelectorAll('.unppt-slide').length > 1 || !!document.querySelector('.unppt-loading')")
                    total += 1
                t.wait_for_timeout(50)
                for st in students:
                    st.wait_for_function(READY, timeout=20000)
                    same &= st.evaluate(STATE) == ts
            check(same, f"{case}：学生端（单文件、按需加载）每一步都和老师一致")
            check(animated > total * 0.6, f"{case}：大多数步骤学生端是播动画跟上的：{animated}/{total}")
        # 重复收到同一个状态什么都不做；中途进入直接对齐；跳着走（丢消息）也能对齐
        ts = t.evaluate(STATE)
        students[0].wait_for_function("document.getAnimations().length === 0", timeout=20000)
        r = students[0].evaluate("async ([s, k]) => { await window.unppt.sync({slide: s, step: k}); return document.getAnimations().length }", ts)
        check(r == 0, f"重复的同步消息不重播动画：{r}")
        late = open_page(b, lesson + "?mode=watch")
        late.evaluate("([s, k]) => window.unppt.sync({slide: s, step: k})", ts)
        late.wait_for_function(READY)
        check(late.evaluate(STATE) == ts, f"中途进入的学生直接对齐：{late.evaluate(STATE)} {ts}")
        late.evaluate("window.unppt.sync({slide: 0, step: 0})")
        late.evaluate("([s, k]) => window.unppt.sync({slide: s, step: k})", ts)
        late.wait_for_function(READY)
        check(late.evaluate(STATE) == ts, "丢了中间的消息也能对齐")

        # ---------------- 触发器、黑屏、音视频：老师端的 change 事件原样交给学生端的 sync
        # 注意要写成函数：evaluate 的结果是函数时 Playwright 会调用它（on 返回的是取消监听的函数）
        relay = "() => { window.__last = null; window.unppt.on('change', (s) => { window.__last = s; }); }"
        trig = convert("anim-trigger", "trigger")
        t = open_page(b, trig + "?mode=present&timings=0")
        t.evaluate(relay)
        st = open_page(b, trig + "?mode=watch")
        t.mouse.click(160, 235)
        t.wait_for_timeout(100)
        last = t.evaluate("window.__last")
        st.evaluate("(s) => window.unppt.sync(s)", last)
        st.wait_for_timeout(800)
        hidden_t = t.evaluate("document.querySelectorAll('.unppt-hide').length")
        hidden_s = st.evaluate("document.querySelectorAll('.unppt-hide').length")
        check(bool(last and last.get("triggers")) and hidden_t == hidden_s, f"触发器：老师点了按钮，学生端跟着播：{last and last.get('triggers')} 隐藏 {hidden_t}/{hidden_s}")
        t.keyboard.press("b")
        last = t.evaluate("window.__last")
        st.evaluate("(s) => window.unppt.sync(s)", last)
        check(last.get("blank") and st.evaluate("!!document.querySelector('.unppt-blank.unppt-show')"), f"黑屏同步：{last.get('blank')}")
        t.keyboard.press("Escape")
        last = t.evaluate("window.__last")
        st.evaluate("(s) => window.unppt.sync(s)", last)
        check(not last.get("blank") and st.evaluate("!document.querySelector('.unppt-blank.unppt-show')"), "回到幻灯片同步")
        t.close(); st.close()

        video = convert("media-video", "video")
        t = open_page(b, video + "?mode=present&timings=0")
        t.evaluate(relay)
        st = open_page(b, video + "?mode=watch")
        sv_js = "(() => { const v = document.querySelector('video'); return [!v.paused, v.currentTime]; })()"
        t.evaluate("document.querySelector('video').play()")
        t.wait_for_timeout(600)
        last = t.evaluate("window.__last")
        st.evaluate("(s) => window.unppt.sync(s)", last)
        st.wait_for_timeout(300)
        sv = st.evaluate(sv_js)
        check(bool(last and last.get("media")) and sv[0], f"视频播放同步：老师 {last and last.get('media')} 学生 {sv}")
        t.evaluate("(() => { const v = document.querySelector('video'); v.pause(); v.currentTime = 2.5; })()")
        t.wait_for_timeout(400)
        last = t.evaluate("window.__last")
        st.evaluate("(s) => window.unppt.sync(s)", last)
        st.wait_for_timeout(300)
        sv = st.evaluate(sv_js)
        check(not sv[0] and abs(sv[1] - 2.5) < 0.2, f"视频暂停、拖进度同步：老师 {last.get('media')} 学生 {sv}")
        # 课堂音量：老师在控制条上调音量、静音会发 change，学生照着设
        vol_js = "(() => { const v = document.querySelector('video'); return [Number(v.dataset.volume ?? 1), v.muted]; })()"
        center = "(sel) => { const r = document.querySelector(sel).getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2, r.y, r.height]; }"
        queue = "() => { window.__q = []; window.unppt.on('change', (s) => window.__q.push(s)); }"
        t.evaluate("window.__last = null")
        c = t.evaluate(center, "[data-link=media]")
        t.mouse.move(c[0], c[1])
        t.wait_for_timeout(300)
        c = t.evaluate(center, ".unppt-vol button")
        t.mouse.move(c[0], c[1], steps=8)
        t.wait_for_timeout(200)
        r = t.evaluate(center, ".unppt-vpop input")
        t.mouse.click(r[0], r[2] + r[3] * 0.8)
        t.mouse.click(c[0], c[1])
        t.wait_for_timeout(400)
        tv = t.evaluate(vol_js)
        last = t.evaluate("window.__last")
        m0 = (last or {}).get("media", [{}])[0]
        st.evaluate("(s) => window.unppt.sync(s)", last)
        st.wait_for_timeout(200)
        sv1 = st.evaluate(vol_js)
        check(tv[1] and tv[0] < 0.5 and m0.get("volume") == tv[0] and m0.get("muted") is True and sv1 == tv,
              f"课堂音量同步：老师调到 {tv}，状态里 volume={m0.get('volume')} muted={m0.get('muted')}，学生 {sv1}")
        t.mouse.click(c[0], c[1])
        t.wait_for_timeout(400)
        last = t.evaluate("window.__last")
        st.evaluate("(s) => window.unppt.sync(s)", last)
        st.wait_for_timeout(200)
        sv1 = st.evaluate(vol_js)
        check(not sv1[1] and "muted" not in last["media"][0], f"取消静音同步：学生 {sv1}")
        check(abs(m0.get("duration", 0) - 4) < 0.2 and isinstance(last.get("sid"), str) and isinstance(last.get("seq"), int),
              f"状态里有总时长 {m0.get('duration')}、会话编号 {last.get('sid')}、序号 {last.get('seq')}")

        # 序号：同一个会话里更旧的状态丢弃；换了会话（老师刷新了页面）、没带序号的照常应用
        t.mouse.move(5, 5)
        cur = st.evaluate(STATE)
        stale = {"slide": cur[0], "step": cur[1], "sid": last["sid"], "seq": last["seq"] - 1, "blank": "#000000"}
        st.evaluate("(s) => window.unppt.sync(s)", stale)
        dropped = st.evaluate("!document.querySelector('.unppt-blank.unppt-show')")
        st.evaluate("(s) => window.unppt.sync(s)", {**stale, "sid": "another"})
        other = st.evaluate("!!document.querySelector('.unppt-blank.unppt-show')")
        st.evaluate("(s) => window.unppt.sync(s)", {"slide": cur[0], "step": cur[1]})
        bare = st.evaluate("!document.querySelector('.unppt-blank.unppt-show')")
        check(dropped and other and bare, f"序号：旧状态丢弃 {dropped}，别的会话照常应用 {other}，没带序号的照常应用 {bare}")
        st.evaluate("(s) => window.unppt.sync(s)", t.evaluate("window.unppt.getState()"))

        # 拖进度限频：连续拖 20 下（0.6 秒），change 最多每 0.25 秒一条，最后一条是松手时的位置
        t.evaluate(queue)
        t.evaluate("""async () => { const v = document.querySelector('video');
          for (let i = 0; i < 20; i++) { v.currentTime = 0.5 + i * 0.1; await new Promise((r) => setTimeout(r, 30)); } }""")
        t.wait_for_timeout(500)
        q = t.evaluate("window.__q")
        check(1 <= len(q) <= 5 and abs(q[-1]["media"][0]["time"] - 2.4) < 0.05, f"拖进度限频：20 下只发了 {len(q)} 条，最后一条在 {q[-1]['media'][0]['time']} 秒")

        # 心跳：有视频在播时老师端每 3 秒发一次 change；暂停后不发
        t.evaluate("(() => { const v = document.querySelector('video'); v.loop = true; v.play(); })()")
        t.wait_for_timeout(600)
        t.evaluate("window.__q = []")
        t.wait_for_timeout(3400)
        beats = t.evaluate("window.__q")
        t.evaluate("document.querySelector('video').pause()")
        t.wait_for_timeout(600)
        t.evaluate("window.__q = []")
        t.wait_for_timeout(3400)
        quiet = t.evaluate("window.__q.length")
        check(len(beats) >= 1 and beats[-1]["media"][0]["playing"] and quiet == 0, f"心跳：播放时 3.4 秒里发了 {len(beats)} 条，暂停后 {quiet} 条")
        t.close(); st.close()

        # ---------------- 进度同步：时间基准、调速追赶、大偏差才跳（合成用例里的音视频只有几秒，换成一段 60 秒的音频来测）
        tone = make_tone(OUT / "tone60.wav", 60)
        audio = convert("media-audio", "audio")
        swap = "(src) => new Promise((r) => { const a = document.querySelector('audio'); a.addEventListener('loadedmetadata', () => r(a.duration), { once: true }); a.src = src; a.load(); })"
        pos = "(() => { const a = document.querySelector('audio'); return [performance.timeOrigin + performance.now(), a.currentTime, a.playbackRate, a.paused]; })()"

        def gap(a, b):
            """b 比 a 落后多少秒（两个页面取样的时刻不同，按 a 在播换算到同一时刻）"""
            x, y = a.evaluate(pos), b.evaluate(pos)
            return x[1] + (0 if x[3] else (y[0] - x[0]) / 1000) - y[1]

        def set_gap(a, b, want):
            """把 b 摆到比 a 落后 want 秒的位置"""
            b.evaluate("(d) => { document.querySelector('audio').currentTime += d; }", gap(a, b) - want)

        def follow(a, b, ms):
            """等 ms 毫秒，期间像外部程序一样把 a 的 change（含心跳）实时转给 b"""
            for _ in range(max(1, ms // 150)):
                relay_changes(a, [b])
                b.wait_for_timeout(150)

        t = open_page(b, audio + "?mode=present&timings=0")
        st = open_page(b, audio + "?mode=watch")
        st2 = open_page(b, audio + "?mode=watch")
        for pg in (t, st, st2):
            pg.evaluate(swap, tone)
        # 老师和第一个学生对齐了时钟（同一台机器，偏移量是 0），第二个学生没有
        t.evaluate("window.unppt.setClock(0)")
        st.evaluate("window.unppt.setClock(0)")
        t.evaluate(queue)
        t.evaluate("(() => { const a = document.querySelector('audio'); a.currentTime = 10; a.play(); })()")
        # 等老师端真正播起来（起播可能要缓冲一会儿），取下这时的状态，扣 1.5 秒再交给学生：相当于状态在路上走了 1.5 秒
        t.wait_for_function("document.querySelector('audio').currentTime > 10.3", timeout=20000)
        t.wait_for_timeout(300)
        held = t.evaluate("(() => { const q = window.__q; window.__q = []; return q; })()")
        t.wait_for_timeout(1500)
        for s in held:
            for pg in (st, st2):
                pg.evaluate("(x) => window.unppt.sync(x)", s)
        n = len(held)
        st.wait_for_timeout(1200)
        g1, g2 = gap(t, st), gap(t, st2)
        check(n >= 1 and abs(g1) < 0.3 and 1.4 < g2 < 3.5, f"时间基准：状态晚到 1.5 秒以上（起播时发出的状态又被扣了 1.5 秒），对齐了时钟的学生只差 {g1:+.2f} 秒，没对齐的落后 {g2:.2f} 秒")
        st2.close()
        follow(t, st, 3500)  # 等一次心跳：起播那一刻的状态不够准
        # 小偏差不动
        set_gap(t, st, 0.12)
        follow(t, st, 900)
        small = st.evaluate(pos)
        # 中等偏差：调速追，不跳
        set_gap(t, st, 1)
        follow(t, st, 900)
        slow, g_slow = st.evaluate(pos), gap(t, st)
        set_gap(t, st, -0.7)
        follow(t, st, 900)
        fast, g_fast = st.evaluate(pos), gap(t, st)
        check(small[2] == 1 and slow[2] == 1.08 and 0.6 < g_slow < 1.1 and fast[2] == 0.92 and -0.8 < g_fast < -0.3,
              f"观看端校正：差 0.12 秒不动（速度 {small[2]}）；落后 1 秒调快到 {slow[2]}（还差 {g_slow:.2f}）；超前调慢到 {fast[2]}（还差 {g_fast:.2f}）")
        # 大偏差直接跳，跳完恢复原速
        set_gap(t, st, 6)
        follow(t, st, 1500)
        big, g_big = st.evaluate(pos), gap(t, st)
        check(abs(g_big) < 0.3 and big[2] == 1, f"观看端校正：落后 6 秒直接跳过去（还差 {g_big:+.2f}，速度 {big[2]}）")
        # 追赶：落后 0.5 秒，按 8% 调速大约 6 秒追上，追上后恢复原速
        follow(t, st, 1200)
        set_gap(t, st, 0.5)
        follow(t, st, 9000)
        done, g_done = st.evaluate(pos), gap(t, st)
        check(abs(g_done) < 0.15 and done[2] == 1, f"观看端校正：落后 0.5 秒，9 秒后已经追上（还差 {g_done:+.2f}，速度 {done[2]}）")
        # 被浏览器暂停了：自己重新播并追上
        st.evaluate("document.querySelector('audio').pause()")
        follow(t, st, 2500)
        back, g_back = st.evaluate(pos), gap(t, st)
        check(not back[3] and abs(g_back) < 0.3, f"观看端被暂停后自己接着播并对齐（还差 {g_back:+.2f}）")
        # 老师暂停：学生停在同一个位置，速度恢复
        t.evaluate("document.querySelector('audio').pause()")
        t.wait_for_timeout(500)
        relay_changes(t, [st])
        st.wait_for_timeout(300)
        tp, sp = t.evaluate(pos), st.evaluate(pos)
        check(sp[3] and abs(tp[1] - sp[1]) < 0.11 and sp[2] == 1, f"老师暂停：学生停在同一个位置（老师 {tp[1]:.2f}，学生 {sp[1]:.2f}）")
        t.close(); st.close()

        # ---------------- 观看模式的音视频状态显示：只读的进度、暂停图标、转圈、静音图标；学生操作不了
        t = open_page(b, video + "?mode=present&timings=0")
        t.evaluate(queue)
        st = open_page(b, video + "?mode=watch")
        icons = ("(() => Array.from(document.querySelectorAll('.unppt-mstat > i.unppt-show'))"
                 ".map((e) => e.classList.contains('unppt-spin') ? 'spin' : e.innerHTML.includes('M4 3h3') ? 'pause' : 'mute').sort())()")
        check(st.evaluate("!document.querySelector('.unppt-mbar button, .unppt-mbar input')") and st.evaluate(icons) == [],
              "观看模式：没有播放按钮、进度滑块、音量滑块；没播过的视频上不显示图标")
        st.evaluate("document.querySelector('video').loop = true")  # 课件里的循环播放由动画在两端一起设；这里两端都手工设上
        t.evaluate("(() => { const v = document.querySelector('video'); v.loop = true; v.play(); })()")
        t.wait_for_timeout(700)
        relay_changes(t, [st])
        st.wait_for_timeout(600)
        playing_icons = st.evaluate(icons)
        c = st.evaluate(center, "[data-link=media]")
        st.mouse.move(c[0], c[1])
        st.wait_for_timeout(400)
        bar = st.evaluate("""(() => { const b = document.querySelector('.unppt-mbar.unppt-ro'), s = getComputedStyle(b);
          return [s.display, b.querySelector('span').textContent, s.pointerEvents, b.querySelector('.unppt-mline i').getBoundingClientRect().width > 0, getComputedStyle(document.elementFromPoint(%f, %f)).cursor]; })()""" % (c[0], c[1]))
        s0 = st.evaluate(STATE)
        st.mouse.click(c[0], c[1])
        st.keyboard.press("Space")
        st.wait_for_timeout(300)
        check(playing_icons == [] and bar[0] == "flex" and bar[1].endswith("/ 0:04") and bar[2] == "none" and bar[3] and bar[4] != "pointer"
              and st.evaluate(sv_js)[0] and st.evaluate(STATE) == s0,
              f"观看模式：播放时没有图标；鼠标移上去出现只读进度 {bar}；点击、按键不暂停不翻页")
        st.mouse.move(5, 5)
        st.wait_for_timeout(1500)
        gone = st.evaluate("getComputedStyle(document.querySelector('.unppt-mbar.unppt-ro')).display")
        # 老师暂停：暂停图标一直显示
        t.evaluate("document.querySelector('video').pause()")
        t.wait_for_timeout(400)
        relay_changes(t, [st])
        st.wait_for_timeout(1200)
        check(gone == "none" and st.evaluate(icons) == ["pause"], f"观看模式：鼠标移开后进度隐藏（{gone}）；老师暂停后一直显示暂停图标 {st.evaluate(icons)}")
        # 老师静音：静音图标
        c = t.evaluate(center, "[data-link=media]")
        t.mouse.move(c[0], c[1])
        t.wait_for_timeout(300)
        c = t.evaluate(center, ".unppt-vol button")
        t.mouse.move(c[0], c[1], steps=8)
        t.mouse.click(c[0], c[1])
        t.wait_for_timeout(400)
        relay_changes(t, [st])
        st.wait_for_timeout(300)
        check(st.evaluate(icons) == ["mute", "pause"], f"观看模式：老师静音后显示静音图标 {st.evaluate(icons)}")
        t.mouse.click(c[0], c[1])
        t.mouse.move(5, 5)
        # 学生自己缓冲：转圈（把"已缓冲的数据不够"模拟出来），状态里有 buffering；恢复后消失
        t.evaluate("document.querySelector('video').play()")
        t.wait_for_timeout(500)
        relay_changes(t, [st])
        st.wait_for_timeout(500)
        st.evaluate("(() => { const v = document.querySelector('video'); Object.defineProperty(v, 'readyState', { get: () => 1, configurable: true }); v.dispatchEvent(new Event('waiting')); })()")
        st.wait_for_timeout(600)
        spin = st.evaluate(icons)
        buf = st.evaluate("window.unppt.getState()")["media"][0].get("buffering")
        st.evaluate("(() => { const v = document.querySelector('video'); delete v.readyState; v.dispatchEvent(new Event('playing')); })()")
        st.wait_for_timeout(300)
        check(spin == ["spin"] and buf is True and st.evaluate(icons) == [], f"观看模式：自己缓冲时显示转圈 {spin}，状态里 buffering={buf}；恢复后消失 {st.evaluate(icons)}")
        # ui=0：什么都不显示，状态里有宿主自己画需要的东西
        st0 = open_page(b, video + "?mode=watch&ui=0")
        t.evaluate("document.querySelector('video').pause()")
        t.wait_for_timeout(400)
        relay_changes(t, [st0])
        st0.wait_for_timeout(300)
        m = st0.evaluate("window.unppt.getState()")["media"][0]
        check(st0.evaluate("!document.querySelector('.unppt-mstat, .unppt-mbar')") and m.get("duration") == 4 and "volume" in m and m["playing"] is False,
              f"观看模式 ui=0：不显示任何状态，由宿主按状态自己画：{m}")
        t.close(); st.close(); st0.close()

        # ---------------- 全屏播放的视频：同步的是盖在整页上的那一份（把 media-video 第 1 页的视频改成"全屏播放"再转换）
        full_pptx = OUT / "video-full.pptx"
        with zipfile.ZipFile(ROOT / "testcases/media-video.pptx") as zin, zipfile.ZipFile(full_pptx, "w", zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename == "ppt/slides/slide1.xml":
                    data = data.replace(b"<p:video>", b'<p:video fullScrn="1">')
                zout.writestr(item, data)
        subprocess.run(["node", "packages/transcoder/dist/cli.js", "convert", str(full_pptx), "-q", "--system-fonts", "-o", str(OUT / "videofull.html")], cwd=ROOT, check=True)
        full = (OUT / "videofull.html").resolve().as_uri()
        t = open_page(b, full + "?mode=present&timings=0")
        t.evaluate(queue)
        st = open_page(b, full + "?mode=watch")
        full_js = "(() => { const v = document.querySelector('video.unppt-full'); return v ? [!v.paused, Math.round(v.currentTime * 10) / 10] : null; })()"
        c = t.evaluate(center, "[data-link=media]")
        t.mouse.click(c[0], c[1])
        t.wait_for_timeout(900)
        n = relay_changes(t, [st])
        st.wait_for_timeout(700)
        tf, sf = t.evaluate(full_js), st.evaluate(full_js)
        tm = t.evaluate("window.unppt.getState()")["media"][0]
        t.mouse.click(480, 270)  # 点全屏的那一份：暂停
        t.wait_for_timeout(500)
        relay_changes(t, [st])
        st.wait_for_timeout(400)
        tp, sp = t.evaluate(full_js), st.evaluate(full_js)
        check(n >= 1 and tf and sf and tf[0] and sf[0] and tm["playing"] and tp and sp and not tp[0] and not sp[0] and abs(tp[1] - sp[1]) <= 0.1,
              f"全屏播放的视频同步：老师点了以后两边都盖满整页在播（老师 {tf}，学生 {sf}）；老师暂停后停在同一个位置（老师 {tp}，学生 {sp}）")
        t.mouse.click(480, 270)  # 接着播到结尾：两边的全屏副本都去掉
        for _ in range(30):
            t.wait_for_timeout(200)
            relay_changes(t, [st])
        check(t.evaluate(full_js) is None and st.evaluate(full_js) is None, f"全屏播放的视频播完：两边都回到原位置（老师 {t.evaluate(full_js)}，学生 {st.evaluate(full_js)}）")
        t.close(); st.close()

        # ---------------- 外部链接：新标签页打开，播放器页面不跳走；links=0 时只发事件
        links = convert("links", "links")
        ctx = b.new_context(viewport={"width": 960, "height": 540})
        lp = ctx.new_page()
        lp.goto(links + "?timings=0")
        lp.wait_for_function(READY)
        has = lp.evaluate("!!document.querySelector('[data-href]')")
        if not has:
            lp.evaluate("window.unppt.goto({slide: 1})")
            lp.wait_for_function(READY)
        box = lp.evaluate("(() => { const r = document.querySelector('[data-href]').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        before = lp.url
        with ctx.expect_page() as popup:
            lp.mouse.click(*box)
        popup.value.close()
        check(lp.url == before, "外部链接在新标签页打开，播放器页面没有跳走")
        lp.goto(links + "?timings=0&links=0")
        lp.wait_for_function(READY)
        if not has:
            lp.evaluate("window.unppt.goto({slide: 1})")
            lp.wait_for_function(READY)
        lp.evaluate("() => { window.__url = null; window.unppt.on('link', (s) => { window.__url = s.url; }); }")
        lp.mouse.click(*box)
        lp.wait_for_timeout(300)
        check(len(ctx.pages) == 1 and bool(lp.evaluate("window.__url")), f"links=0 不打开、只发 link 事件：{lp.evaluate('window.__url')}")
        ctx.close()
        b.close()

        # ---------------- 声音被浏览器拦截：换一个不允许"没有点击就出声"的浏览器。
        # Playwright 的 evaluate 会被浏览器当成用户操作，所以这一段流程由页面自己完成（预先注入的脚本），之后才读结果
        strict = ({"args": ["--mute-audio", "--autoplay-policy=document-user-activation-required"]} if BROWSER == "chromium"
                  else {"firefox_user_prefs": {"media.volume_scale": "0.0", "media.autoplay.default": 1, "media.autoplay.blocking_policy": 0}})
        b = getattr(p, BROWSER).launch(**strict)
        scenario = """(() => {
          const run = async () => {
            const a = document.querySelector('audio');
            await new Promise((r) => { a.addEventListener('loadedmetadata', r, { once: true }); a.src = new URL('tone60.wav', location.href).href; a.load(); });
            window.__ev = [];
            for (const n of ['soundblocked', 'change']) window.unppt.on(n, (s) => window.__ev.push([n, !!(s.media && s.media[0] && s.media[0].blocked)]));
            window.unppt.sync({ slide: 0, step: 0, media: [{ uid: a.closest('[data-uid]').dataset.uid, playing: true, time: 1, volume: 0.8 }] });
          };
          const wait = setInterval(() => { if (window.unppt && document.querySelector('.unppt-slide audio')) { clearInterval(wait); run(); } }, 50);
        })()"""
        a_js = "(() => { const a = document.querySelector('audio'); return [!a.paused, a.muted, a.dataset.blocked ?? null, a.currentTime >= 1]; })()"
        st = b.new_page(viewport={"width": 960, "height": 540})
        st.add_init_script(scenario)
        st.goto(audio + "?mode=watch")
        st.wait_for_timeout(2500)
        blocked = st.evaluate(a_js)
        ev = st.evaluate("window.__ev")
        m = st.evaluate("window.unppt.getState()")["media"][0]
        # 有的浏览器连静音都不让播（Chrome 里的音频）：先停在该在的位置
        check(blocked in ([True, True, "1", True], [False, True, "2", True]) and ["soundblocked", True] in ev and m.get("blocked") is True and "muted" not in m,
              f"声音被拦截：{'改成静音播放' if blocked[0] else '连静音都不让播，先停着'} {blocked}，发了 soundblocked，状态里 blocked={m.get('blocked')}（不算课堂静音）")
        s0 = st.evaluate(STATE)
        st.evaluate("window.__ev = []")
        # 观看模式不响应任何用户操作：点课件画面、按键都不恢复出声，只有 enableSound 指令可以
        st.mouse.click(480, 270)
        st.keyboard.press("a")
        st.wait_for_timeout(600)
        still = st.evaluate(a_js)
        check(still[1:3] == blocked[1:3] and st.evaluate(STATE) == s0 and st.evaluate("window.__ev") == [],
              f"观看模式下声音被拦截后点课件画面、按键：没有反应，仍然是被拦截的状态 {still}，不翻页，不发事件")
        st.evaluate("window.unppt.enableSound()")
        st.wait_for_timeout(600)
        opened = st.evaluate(a_js)
        ev = st.evaluate("window.__ev")
        check(opened[:3] == [True, False, None] and ["change", False] in ev and not any(e[0] == "soundblocked" for e in ev),
              f"观看模式下发 enableSound：恢复出声 {opened}，发了 change")
        st.close()
        # 演绎模式本来就由观看者自己操作：声音被拦截后在课件画面上点一下就恢复出声
        pr = b.new_page(viewport={"width": 960, "height": 540})
        pr.add_init_script(scenario)
        pr.goto(audio + "?timings=0")
        pr.wait_for_timeout(2500)
        was = pr.evaluate(a_js)
        pr.mouse.click(480, 270)
        pr.wait_for_timeout(600)
        now = pr.evaluate(a_js)
        check(was[1:3] in ([True, "1"], [True, "2"]) and now[1:3] == [False, None], f"演绎模式下声音被拦截后在课件画面上点一下：恢复出声（之前 {was}，之后 {now}）")
        pr.close()
        # 宿主页面里用 iframe 跨域嵌入（allow="autoplay"）：宿主页面上的按钮被点击时立刻发 enableSound
        host = OUT / "host.html"
        host.write_text("""<!doctype html><meta charset="utf-8"><body style="margin:0">
<button id="go" style="display:block;width:300px;height:60px;font-size:20px">点击开启声音</button>
<iframe id="f" src="%s/audio.html?mode=watch" allow="autoplay" style="width:800px;height:450px;border:0"></iframe>
<script>
  window.events = [];
  const f = document.getElementById('f');
  addEventListener('message', (e) => { const d = e.data; if (d && d.unppt === 1 && d.event) window.events.push(d.event); });
  document.getElementById('go').addEventListener('click', () => { window.events.push('CLICK'); f.contentWindow.postMessage({ unppt: 1, id: 1, cmd: 'enableSound' }, '*'); });
</script>""" % serve(OUT), encoding="utf-8")
        hp = b.new_page(viewport={"width": 960, "height": 600})
        hp.add_init_script(scenario)
        hp.goto(serve(OUT) + "/host.html")  # 两个服务端口不同：宿主页面和播放器跨域
        hp.wait_for_timeout(3000)
        hp.mouse.click(150, 30)
        hp.wait_for_timeout(1000)
        frame = next(f for f in hp.frames if f != hp.main_frame)
        got = hp.evaluate("window.events")
        cut = got.index("CLICK") if "CLICK" in got else len(got)
        before, after = got[:cut], got[cut + 1:]
        opened = frame.evaluate(a_js)
        ok_host = opened[:3] == [True, False, None]
        # 宿主页面上的点击算不算数由浏览器决定：算数就恢复出声；不算数的话仍然静音播着，并再发一次 soundblocked
        check("soundblocked" in before and "CLICK" in got and (ok_host or (opened[1:3] in ([True, "1"], [True, "2"]) and "soundblocked" in after)),
              f"iframe 里声音被拦截，宿主收到 {before}；点宿主页面上的按钮发 enableSound 后"
              f"{'恢复出声' if ok_host else '浏览器不认这次点击，仍然静音播着并再次通知'}：{opened} {after}")
        hp.close()
        b.close()
    print("\n全部通过" if not failed else f"\n{failed} 项失败")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
