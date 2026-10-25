#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Interactive host preview/design tool for the X-Boot menu.

Compiles the real ``src/xboot_menu_canvas.c`` renderer with
``tools/menu_preview.c`` and serves a local page. The page renders at the
display's physical pixel size (so glyphs stay crisp) and offers a layered design
view: a toolbar, a collapsible element/layer outline, a canvas and a contextual
inspector exposing every tunable colour, metric and font. Every frame is
produced by the same C renderer used in U-Boot.

Usage:
    python3 tools/menu_preview.py [--host 127.0.0.1] [--port 8757] [--open]
"""
import argparse
import base64
import datetime
import hashlib
import json
import os
import subprocess
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILD = os.path.join(ROOT, "build", "menu-preview")
BIN = os.path.join(BUILD, "menu_preview")
CACHE = {}


def build():
    """Compile the preview binary when sources are newer than the output."""
    sources = [os.path.join(ROOT, "src", "xboot_menu_canvas.c"),
               os.path.join(ROOT, "tools", "menu_preview.c")]
    if os.path.exists(BIN) and all(os.path.getmtime(s) <= os.path.getmtime(BIN)
                                   for s in sources):
        return
    os.makedirs(BUILD, exist_ok=True)
    cmd = ["cc", "-std=gnu11", "-O2", "-Wall", "-Wextra", "-Isrc",
           "src/xboot_menu_canvas.c", "tools/menu_preview.c", "-o", BIN]
    print("building:", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def state_args(state):
    """Translate the page state into the driver's key=value arguments."""
    mode = state.get("mode", "menu")
    if mode not in ("menu", "transition", "result"):
        mode = "menu"
    entries = (state.get("entries") or [])[:8]
    args = [
        "out=-",
        "width=%d" % int(state.get("width", 540)),
        "height=%d" % int(state.get("height", 1200)),
        "mode=%s" % mode,
        "count=%d" % max(2, len(entries)),
        "active=%d" % int(state.get("active", 0)),
        "gap=%d" % int(state.get("gap", 0)),
        "countdown=%d" % (1 if state.get("countdown") else 0),
        "seconds=%d" % int(state.get("seconds", 15)),
        "success=%d" % (1 if state.get("success", True) else 0),
        "title=%s" % (state.get("rtitle", "") if mode == "result" else state.get("title", "")),
        "status=%s" % state.get("status", ""),
        "line1=%s" % state.get("line1", ""),
        "line2=%s" % state.get("line2", ""),
    ]
    for i, e in enumerate(entries):
        args.append("entry.%d.name=%s" % (i, e.get("name", "")))
        args.append("entry.%d.sub=%s" % (i, e.get("sub", "")))
        args.append("entry.%d.role=%d" % (i, int(e.get("role", -1))))
        args.append("entry.%d.h=%d" % (i, int(e.get("h", 0))))
    for tid, t in (state.get("text") or {}).items():
        args.append("text.%s.scale=%d" % (tid, int(t.get("scale", 0))))
        args.append("text.%s.tracking=%d" % (tid, int(t.get("tracking", -10000))))
        args.append("text.%s.bold=%d" % (tid, int(t.get("bold", -1))))
        rgb = str(t.get("rgb", "") or "")
        args.append("text.%s.rgb=%s" % (tid, ("0x" + rgb) if rgb else "0"))
    for name, value in (state.get("show") or {}).items():
        args.append("show.%s=%d" % (name, int(value)))
    for key, value in (state.get("theme") or {}).items():
        if isinstance(value, str) and value.startswith("#"):
            args.append("theme.%s=0x%s" % (key, value[1:]))
        elif value not in (None, ""):
            args.append("theme.%s=%d" % (key, int(value)))
    for key, value in (state.get("str") or {}).items():
        args.append("str.%s=%s" % (key, value))
    return args


def run_driver(state, regions=False):
    args = state_args(state) + (["regions=1"] if regions else [])
    proc = subprocess.run([BIN] + args, cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace").strip())
    return proc.stdout


def decode_state(raw):
    raw = raw + "=" * (-len(raw) % 4)
    data = base64.urlsafe_b64decode(raw.encode())
    return json.loads(data.decode("utf-8"))


def cached(kind, raw, state):
    key = (kind, raw)
    if key not in CACHE:
        CACHE[key] = run_driver(state, regions=(kind == "layout"))
    return CACHE[key]


def bootmenu_commands():
    """Parse src/xboot.env bootmenu_N=Title=command into a list."""
    out = []
    path = os.path.join(ROOT, "src", "xboot.env")
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line.startswith("bootmenu_"):
                continue
            _, _, value = line.partition("=")
            title, _, command = value.partition("=")
            out.append({"title": title, "command": command})
    return out


def run_package(design):
    """Bake the design, build U-Boot and produce a flashable boot image."""
    os.makedirs(BUILD, exist_ok=True)
    design_path = os.path.join(BUILD, "design.json")
    with open(design_path, "w") as f:
        json.dump(design, f)
    header = os.path.join(ROOT, "src", "xboot_theme_generated.h")
    subprocess.run([sys.executable, "tools/bake_theme.py", design_path, header],
                   cwd=ROOT, check=True)
    subprocess.run(["make", "op8"], cwd=ROOT, check=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    outdir = "artifacts/op8-editor-%s" % stamp
    profile = design.get("profile") or "configs/local-op8-dualboot-lpi-candidate.json"
    subprocess.run([sys.executable, "scripts/package.py", "--profile", profile,
                    "--output", outdir], cwd=ROOT, check=True)
    exp = os.path.join(outdir, "xboot-op8-experimental.img")
    pdir = outdir + "-persistent"
    subprocess.run([sys.executable, "scripts/prepare_persistent_boot.py",
                    "--image", exp, "--output", os.path.join(pdir, "boot_a.img")],
                   cwd=ROOT, check=True)
    image = os.path.join(pdir, "boot_a.img")
    with open(image, "rb") as f:
        sha = hashlib.sha256(f.read()).hexdigest()
    return {"image": image, "experimental": exp, "sha256": sha, "profile": profile,
            "steps": ["fastboot -s <serial> flash boot_b %s" % image,
                      "fastboot -s <serial> flash boot_a %s" % image,
                      "fastboot -s <serial> set_active a"]}


PAGE = r"""<!doctype html>
<html lang="zh">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>X-Boot 启动界面设计器</title>
<style>
  :root { color-scheme: dark; --bg:#0e0e13; --panel:#15151c; --panel2:#1b1b23;
    --line:#26262f; --ink:#e8e8ee; --dim:#8b8b96; --accent:#ff843e; --red:#f52c3e; }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body { margin: 0; background: var(--bg); color: var(--ink);
    font: 13px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif;
    display: grid; grid-template-columns: 250px minmax(0, 1fr) 310px;
    grid-template-rows: 46px minmax(0, 1fr); height: 100vh; overflow: hidden; }
  #topbar { grid-column: 1 / -1; display: flex; align-items: center; gap: 14px;
    padding: 0 14px; background: var(--panel); border-bottom: 1px solid var(--line); }
  .brand { font-weight: 700; letter-spacing: .6px; white-space: nowrap; }
  .brand span { color: var(--accent); font-weight: 600; margin-left: 4px; }
  .tabs { display: flex; gap: 4px; background: var(--bg); padding: 3px; border-radius: 8px; }
  .tabs button, .zoom button { border: 0; background: transparent; color: var(--dim);
    padding: 5px 12px; border-radius: 6px; cursor: pointer; font: inherit; }
  .tabs button.active { background: var(--panel2); color: #fff; }
  .zoom { display: flex; gap: 4px; }
  .zoom button { border: 1px solid var(--line); background: var(--panel2); padding: 4px 9px; }
  .zoom button.active { border-color: var(--accent); color: #fff; }
  .buildbtn { border: 1px solid var(--accent); background: #241820; color: #ff843e;
    border-radius: 6px; padding: 5px 10px; cursor: pointer; font: inherit; white-space: nowrap; }
  .buildbtn:disabled { opacity: .55; cursor: progress; }
  input.mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; }
  .spacer { flex: 1; }
  .meta { color: var(--dim); font-size: 11px; max-width: 330px; text-align: right; line-height: 1.3; }
  .hintbar { padding: 8px 12px; color: var(--dim); font-size: 11px; border-bottom: 1px solid var(--line); }
  .grphead { padding: 10px 12px 4px; color: var(--dim); font-size: 11px;
    letter-spacing: .5px; text-transform: uppercase; }
  #layers { grid-column: 1; grid-row: 2; overflow: auto; background: var(--panel);
    border-right: 1px solid var(--line); padding-bottom: 8px; }
  .layer { display: flex; align-items: center; gap: 6px; padding: 5px 10px;
    cursor: pointer; color: var(--dim); }
  .layer:hover { background: var(--panel2); color: var(--ink); }
  .layer.sel { background: #241820; color: #fff; box-shadow: inset 2px 0 0 var(--accent); }
  .layer .nm { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .caret { width: 16px; text-align: center; border: 0; background: transparent;
    color: var(--dim); cursor: pointer; font: inherit; }
  .layer .eye { border: 0; background: transparent; color: var(--dim); cursor: pointer; font-size: 14px; }
  .layer .eye.on { color: var(--accent); }
  .layer .del { border: 0; background: transparent; color: var(--red); cursor: pointer; font-size: 12px; }
  .layer.add { color: var(--accent); }
  #stage { grid-column: 2; grid-row: 2; overflow: auto; display: flex; padding: 24px;
    background: repeating-conic-gradient(#141419 0% 25%, #101015 0% 50%) 50% / 24px 24px; }
  #screen { margin: auto; border-radius: 22px; border: 1px solid #2a2a33;
    box-shadow: 0 20px 60px #000a; image-rendering: pixelated; cursor: grab;
    touch-action: none; user-select: none; background: #09090d; }
  #screen.dragging { cursor: grabbing; }
  #inspector { grid-column: 3; grid-row: 2; overflow: auto; background: var(--panel);
    border-left: 1px solid var(--line); padding: 12px; }
  #inspector h2 { font-size: 13px; margin: 2px 0 10px; color: #fff; }
  .subhead { margin: 14px 0 4px; color: var(--accent); font-size: 11px;
    letter-spacing: .4px; text-transform: uppercase; }
  .field { margin: 8px 0; }
  .field > label { display: block; color: var(--dim); font-size: 11px; margin-bottom: 3px; }
  label.row { display: flex; align-items: center; gap: 8px; color: var(--dim); font-size: 11px; }
  label.row > span.val { margin-left: auto; }
  .grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .swatch { display: flex; align-items: center; gap: 8px; }
  .swatch input[type=color] { flex: 1; }
  .reset { border: 0; background: transparent; color: var(--dim); cursor: pointer;
    font-size: 12px; margin-left: auto; }
  .reset:hover { color: var(--accent); }
  input[type=range] { width: 100%; accent-color: var(--red); }
  input[type=text], input[type=number], select { width: 100%; background: var(--panel2);
    color: var(--ink); border: 1px solid var(--line); border-radius: 6px; padding: 5px 7px; font: inherit; }
  .presets { display: flex; flex-wrap: wrap; gap: 4px; }
  .presets button { border: 1px solid var(--line); background: var(--panel2); color: var(--dim);
    border-radius: 6px; padding: 4px 8px; cursor: pointer; font: inherit; }
  .presets button:hover { border-color: var(--accent); color: #fff; }
  .check { display: flex; align-items: center; gap: 7px; margin: 7px 0; }
  .check input { accent-color: var(--red); }
  .val { color: var(--accent); font-variant-numeric: tabular-nums; }
  .note { color: var(--dim); font-size: 11px; margin-top: 4px; }
  .font { border-top: 1px solid var(--line); padding-top: 8px; margin-top: 8px; }
  .font .name { color: #c9c9d1; font-size: 12px; margin-bottom: 4px; }
  input[type=color] { width: 100%; height: 28px; background: var(--panel2);
    border: 1px solid var(--line); border-radius: 6px; }
  #modal { position: fixed; inset: 0; background: #000a; display: flex; align-items: center;
    justify-content: center; z-index: 50; }
  #modal[hidden] { display: none; }
  #modal .card { background: var(--panel); border: 1px solid var(--line); border-radius: 12px;
    padding: 16px; width: min(600px, 92vw); max-height: 82vh; overflow: auto; }
  #modal h2 { margin: 0 0 10px; font-size: 14px; color: #fff; }
  #modal a.dl { display: inline-block; margin: 4px 8px 4px 0; padding: 6px 10px; border-radius: 6px;
    border: 1px solid var(--accent); color: var(--accent); text-decoration: none; font-size: 12px; }
  #modal pre { background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 8px;
    overflow: auto; font-size: 11px; white-space: pre-wrap; word-break: break-all; }
</style>
<header id="topbar">
  <div class="brand">X-BOOT<span>设计器</span></div>
  <nav class="tabs">
    <button data-scene="menu">启动菜单</button>
    <button data-scene="transition">启动过渡页</button>
    <button data-scene="result">信息结果页</button>
  </nav>
  <div class="spacer"></div>
  <div class="zoom">
    <button data-zoom="0.5">50%</button>
    <button data-zoom="1">适应</button>
    <button data-zoom="1.5">150%</button>
    <button data-zoom="2">200%</button>
  </div>
  <button id="buildb" class="buildbtn" title="烘焙当前设计并打包成可烧写镜像">构建可烧写镜像</button>
  <div class="meta" id="meta"></div>
</header>
<aside id="layers"></aside>
<main id="stage"><img id="screen" alt="X-Boot menu preview" draggable="false"></main>
<aside id="inspector"></aside>
<div id="modal" hidden><div class="card">
  <h2 id="modaltitle">可烧写镜像已生成</h2>
  <div id="buildout"></div>
  <button class="buildbtn" id="modalclose">关闭</button>
</div></div>
<script>
const $ = id => document.getElementById(id);
const img = $('screen');

const SHOW_LABEL = { glow:'顶部光晕', logo:'徽标', brand:'品牌文字', header:'页眉',
  card:'卡片', label:'条目文字', subtitle:'条目副题',
  icon:'条目图标', arrow:'进入箭头' };
const TEXT_LABEL = { brand_title:'品牌标题', brand_sub:'品牌副题', header:'页眉',
  entry_name:'条目名称', entry_sub:'条目副题', exit:'退出项',
  countdown:'倒计时', trans_title:'过渡标题', trans_sub:'过渡副题',
  result_title:'结果标题', result_status:'状态词', result_line:'结果行',
  result_hint:'底部提示' };
const ALL_TEXTS = Object.keys(TEXT_LABEL);
const STRS = {
  brand_title:{ label:'主标题', def:'X-BOOT' },
  brand_sub:{ label:'品牌副题', def:'OCTOBER ZWEI' },
  header_left:{ label:'页眉左', def:'CHOOSE YOUR SYSTEM' },
  header_right:{ label:'页眉右', def:'X-BOOT V0.1' },
  trans_title:{ label:'过渡标题', def:'BOOTING ANDROID' },
  trans_sub:{ label:'过渡副题', def:'X-BOOT - OCTOBER ZWEI' },
  countdown:{ label:'倒计时（{s}=秒）', def:'ANDROID STARTS IN {s} S - ANY KEY TO PAUSE' },
  countdown_paused:{ label:'暂停提示', def:'AUTOBOOT PAUSED - CHOOSE WHEN READY' },
  result_status_ok:{ label:'成功状态词', def:'READY' },
  result_status_bad:{ label:'失败状态词', def:'ATTENTION NEEDED' },
  result_hint1:{ label:'结果页脚 1', def:'POWER / ENTER / ESC - BACK TO MENU' },
  result_hint2:{ label:'结果页脚 2', def:'X-BOOT - OCTOBER ZWEI' },
};
const NODES = {
  canvas:{ label:'画布', theme:['bg'] },
  top:{ label:'顶部区域', children:['glow', 'logo', 'brand'] },
  glow:{ label:'顶部光晕', show:'glow', theme:['glow', 'glow_h'] },
  logo:{ label:'徽标', show:'logo',
    theme:['logo_a', 'logo_b', 'logo_scale', 'logo_dx', 'logo_dy'] },
  brand:{ label:'品牌文字', show:'brand', texts:['brand_title', 'brand_sub'],
    strings:['brand_title', 'brand_sub'] },
  content:{ label:'内容区', children:['header', 'entries', 'countdown'] },
  header:{ label:'页眉', show:'header', texts:['header'],
    strings:['header_left', 'header_right'] },
  entries:{ label:'入口列表', flags:['card', 'label', 'subtitle', 'icon', 'arrow'],
    texts:['entry_name', 'entry_sub'], entries:true,
    theme:['card_border', 'card_fill', 'card_border_sel', 'card_fill_sel', 'card_radius',
      'accent_a', 'accent_b', 'puck', 'puck_sel', 'icon', 'icon_sel', 'icon_scale',
      'name', 'name_sel', 'arrow', 'arrow_sel'] },
  countdown:{ label:'倒计时', countdown:true, texts:['countdown'],
    strings:['countdown', 'countdown_paused'] },
  pages:{ label:'其它页面', children:['transition', 'result'] },
  transition:{ label:'过渡页文字', texts:['trans_title', 'trans_sub'],
    strings:['trans_title', 'trans_sub'], theme:['bar_a', 'bar_b'] },
  result:{ label:'结果页文字',
    texts:['result_title', 'result_status', 'result_line', 'result_hint'],
    strings:['result_status_ok', 'result_status_bad', 'result_hint1', 'result_hint2'],
    theme:['result_card', 'result_card_fill', 'status_ok', 'status_bad'] },
};
const ROOTS = ['canvas', 'top', 'content', 'pages'];
const THEME_SPEC = {
  bg:{ label:'背景颜色', kind:'color', def:'#09090d' },
  glow:{ label:'光晕颜色', kind:'color', def:'#271016' },
  glow_h:{ label:'光晕高度', kind:'metric', def:12, min:0, max:60 },
  logo_a:{ label:'徽标渐变起', kind:'color', def:'#f52c3e' },
  logo_b:{ label:'徽标渐变止', kind:'color', def:'#ff843e' },
  logo_scale:{ label:'徽标缩放%', kind:'metric', def:100, min:20, max:300 },
  logo_dx:{ label:'徽标水平偏移', kind:'metric', def:0, min:-40, max:40 },
  logo_dy:{ label:'徽标垂直偏移', kind:'metric', def:0, min:-40, max:40 },
  card_border:{ label:'卡片描边', kind:'color', def:'#30272b' },
  card_fill:{ label:'卡片底色', kind:'color', def:'#17151a' },
  card_border_sel:{ label:'选中描边', kind:'color', def:'#8e2934' },
  card_fill_sel:{ label:'选中底色', kind:'color', def:'#2d161c' },
  card_radius:{ label:'圆角(单位)', kind:'metric', def:2, min:0, max:12 },
  accent_a:{ label:'强调条起', kind:'color', def:'#f52c3e' },
  accent_b:{ label:'强调条止', kind:'color', def:'#ff843e' },
  puck:{ label:'图标底盘', kind:'color', def:'#302a30' },
  puck_sel:{ label:'图标底盘(选中)', kind:'color', def:'#f43b42' },
  icon:{ label:'图标颜色', kind:'color', def:'#b9afb2' },
  icon_sel:{ label:'图标颜色(选中)', kind:'color', def:'#f4f0ed' },
  icon_scale:{ label:'图标缩放%', kind:'metric', def:100, min:20, max:300 },
  name:{ label:'条目文字', kind:'color', def:'#c8c1c2' },
  name_sel:{ label:'条目文字(选中)', kind:'color', def:'#f4f0ed' },
  arrow:{ label:'箭头颜色', kind:'color', def:'#918c8e' },
  arrow_sel:{ label:'箭头颜色(选中)', kind:'color', def:'#ff843e' },
  bar_a:{ label:'进度条起', kind:'color', def:'#f52c3e' },
  bar_b:{ label:'进度条止', kind:'color', def:'#ff843e' },
  result_card:{ label:'结果卡描边', kind:'color', def:'#30272b' },
  result_card_fill:{ label:'结果卡底色', kind:'color', def:'#17151a' },
  status_ok:{ label:'成功色', kind:'color', def:'#ff843e' },
  status_bad:{ label:'失败色', kind:'color', def:'#f52c3e' },
};
const ROLES = ['XeinOS 圆环', 'Arch A', '校验盾', '列表', '控制台',
  '退出箭头', 'Fastboot 闪电', '重启环', '关机', '通用', 'Recovery 工具箱', '设置滑杆'];
const DEFAULT_ENTRIES = [
  { name:'ANDROID', sub:'XEINOS - OCTOBER ZWEI', role:0, h:0 },
  { name:'LINUX', sub:'ARCH LINUX ARM', role:1, h:0 },
  { name:'VERIFY BOOT BUNDLE', sub:'', role:2, h:0 },
  { name:'AVAILABLE SYSTEMS', sub:'', role:3, h:0 },
  { name:'RESCUE CONSOLE', sub:'', role:4, h:0 },
  { name:'FASTBOOT', sub:'', role:6, h:0 },
  { name:'REBOOT', sub:'', role:7, h:0 },
  { name:'SHUTDOWN', sub:'', role:8, h:0 },
  { name:'RECOVERY', sub:'', role:10, h:0 },
  { name:'SETTINGS', sub:'DEFAULT / QUIET / TIMEOUT', role:11, h:0 },
  { name:'0 OR ESC - RETURN TO CONSOLE', sub:'', role:5, h:0 },
];

function makeState() {
  const text = {};
  for (const id of ALL_TEXTS) text[id] = { scale:0, tracking:-10000, bold:-1, rgb:'' };
  const show = {};
  for (const k in SHOW_LABEL) show[k] = 1;
  return { mode:'menu', width:540, height:1200, active:0, countdown:true, seconds:15,
    success:true, title:'1. Android', rtitle:'BOOT INFORMATION', status:'',
    line1:'Android: XeinOS', line2:'Linux: Arch Linux ARM',
    gap:0, entries: DEFAULT_ENTRIES.map(e => ({ ...e })), text, show, theme:{}, str:{} };
}
const state = makeState();
const ui = { sel:{ kind:'canvas' }, zoom:1, collapsed:{} };
let COMMANDS = [];
fetch('/env').then(r => r.json()).then(d => { COMMANDS = d.commands || []; });
let PACKAGING = null;

function setPath(path, value) {
  const parts = path.split('.');
  let o = state;
  for (let i = 0; i < parts.length - 1; i++) o = o[parts[i]];
  o[parts[parts.length - 1]] = value;
}
function esc(s) { return String(s).replace(/[&<>"]/g,
  c => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;' }[c])); }

/* ---------- layer tree ---------- */
function nodeFlagKeys(id) {
  const n = NODES[id];
  if (n.children) return n.children.flatMap(nodeFlagKeys);
  const out = [];
  if (n.show) out.push(['show', n.show]);
  for (const f of (n.flags || [])) out.push(['show', f]);
  if (n.countdown) out.push(['countdown', 'countdown']);
  return out;
}
const flagOn = ([kind, key]) => kind === 'countdown' ? state.countdown : state.show[key] !== -1;
function setFlag([kind, key], on) {
  if (kind === 'countdown') state.countdown = on;
  else state.show[key] = on ? 1 : -1;
}
function nodeEye(id) {
  const flags = nodeFlagKeys(id);
  if (!flags.length) return '<span class="eye"></span>';
  const on = flags.every(flagOn);
  return `<button class="eye ${on ? 'on' : ''}" data-eye-node="${id}"
    title="${on ? '隐藏' : '显示'}">${on ? '◉' : '○'}</button>`;
}
function layerNode(id, depth) {
  const n = NODES[id];
  const sel = ui.sel.kind === 'group' && ui.sel.id === id;
  const caret = n.children
    ? `<button class="caret" data-collapse="${id}">${ui.collapsed[id] ? '▸' : '▾'}</button>`
    : '<span class="caret"></span>';
  let h = `<div class="layer ${sel ? 'sel' : ''}" data-sel-group="${id}"
    style="padding-left:${10 + depth * 14}px">${caret}<span class="nm">${n.label}</span>${nodeEye(id)}</div>`;
  if (n.children && !ui.collapsed[id])
    for (const c of n.children) h += layerNode(c, depth + 1);
  if (n.entries && !ui.collapsed[id]) {
    state.entries.forEach((e, i) => {
      const es = ui.sel.kind === 'entry' && ui.sel.index === i;
      h += `<div class="layer ${es ? 'sel' : ''}" data-sel-entry="${i}"
        style="padding-left:${10 + (depth + 1) * 14}px">
        <span class="nm">${i + 1}. ${esc(e.name || '（空）')}</span>
        <button class="del" data-del="${i}" title="删除">✕</button></div>`;
    });
    h += `<div class="layer add" data-act="add"
      style="padding-left:${10 + (depth + 1) * 14}px"><span class="nm">＋ 添加条目</span></div>`;
  }
  return h;
}
function renderLayers() {
  let h = '<div class="grphead">图层</div>';
  for (const id of ROOTS) h += layerNode(id, 0);
  $('layers').innerHTML = h;
}

/* ---------- inspector widgets ---------- */
function themeControl(key) {
  const sp = THEME_SPEC[key];
  const v = state.theme[key];
  const reset = `<button class="reset" data-theme-reset="${key}" title="恢复默认">↺</button>`;
  if (sp.kind === 'color') {
    return `<div class="field"><label class="row">${sp.label}${reset}</label>
      <input type="color" value="${v || sp.def}" data-theme="${key}"></div>`;
  }
  const n = (v === undefined ? sp.def : v);
  return `<div class="field"><label class="row">${sp.label}
      <span class="val">${v === undefined ? '默认' : n}</span>${reset}</label>
    <input type="range" min="${sp.min}" max="${sp.max}" value="${n}" data-theme="${key}"></div>`;
}
function strDefault(key) {
  if (key === 'trans_title') {
    const m = { '1. Android':'BOOTING ANDROID', '2. Linux':'BOOTING LINUX',
      '3. Verify':'VERIFYING BUNDLE', '4. Systems':'READING SYSTEMS',
      '5. Console':'OPENING CONSOLE' };
    return m[state.title] || 'OPENING CONSOLE';
  }
  return STRS[key].def;
}
function strInput(key) {
  const v = (state.str[key] === undefined ? strDefault(key) : state.str[key]);
  return `<div class="field"><label class="row">${STRS[key].label}
      <button class="reset" data-str-reset="${key}" title="恢复默认">↺</button></label>
    <input type="text" value="${esc(v)}" data-str="${key}"></div>`;
}
function strBlock(node) {
  if (!node.strings || !node.strings.length) return '';
  let h = '<div class="subhead">文字内容</div>';
  for (const k of node.strings) h += strInput(k);
  return h;
}
function fontBlock(id) {
  const t = state.text[id];
  const sizeRow = id === 'entry_sub'
    ? '<div class="note">字号固定为主标题的 1/2，随主标题缩放</div>'
    : `<div class="field"><label class="row">字号
        <span class="val" id="ts_${id}">${t.scale ? t.scale + '%' : '默认'}</span></label>
      <input type="range" min="0" max="300" value="${t.scale}" data-bind="text.${id}.scale"></div>`;
  return `<div class="font">
    <div class="name">${TEXT_LABEL[id]}</div>
    ${sizeRow}
    <div class="grid2">
      <div class="field"><label>字距</label>
        <input type="number" value="${t.tracking}" data-bind="text.${id}.tracking"></div>
      <div class="field"><label>字重</label><select data-bind="text.${id}.bold">
        <option value="-1" ${t.bold === -1 ? 'selected' : ''}>自动</option>
        <option value="0" ${t.bold === 0 ? 'selected' : ''}>常规</option>
        <option value="1" ${t.bold === 1 ? 'selected' : ''}>加粗</option>
      </select></div>
    </div>
    <div class="field"><label>颜色 <span class="val">${t.rgb ? '#' + t.rgb : '默认'}</span></label>
      <input type="color" value="#${t.rgb || 'f4f0ed'}" data-bind="text.${id}.rgb"></div>
  </div>`;
}
function transitionSelect() {
  const opts = [['1. Android', '启动 Android / XeinOS'], ['2. Linux', '启动 Linux / Arch'],
    ['3. Verify', '校验启动包'], ['4. Systems', '读取系统列表'], ['5. Console', '打开救援控制台']];
  return `<div class="field"><label>过渡内容</label><select data-bind="title">${
    opts.map(([v, l]) => `<option value="${v}" ${state.title === v ? 'selected' : ''}>${l}</option>`).join('')
  }</select></div>`;
}
function canvasInspector() {
  let h = '<h2>画布</h2>';
  h += `<div class="field"><label>屏幕预设</label><div class="presets">
    <button data-size="540,1200">540×1200</button>
    <button data-size="360,800">360×800</button>
    <button data-size="1080,2400">1080×2400</button></div></div>`;
  h += `<div class="grid2">
    <div class="field"><label>宽</label><input type="number" min="320" max="1080" value="${state.width}" data-bind="width"></div>
    <div class="field"><label>高</label><input type="number" min="480" max="2400" value="${state.height}" data-bind="height"></div>
  </div>`;
  h += `<div class="field"><label>状态行（运行时，如 SLOT _a  STATE orange）</label>
    <input type="text" data-bind="status" value="${esc(state.status)}"></div>`;
  if (state.mode === 'menu') {
    h += `<div class="field"><label class="row">条目数 <span class="val">${state.entries.length}</span></label>
      <input type="range" min="2" max="12" id="countRange" value="${state.entries.length}"></div>`;
    h += `<div class="field"><label class="row">条目间距 <span class="val" id="gapVal">${state.gap || '默认'}</span></label>
      <input type="range" min="0" max="20" value="${state.gap}" data-bind="gap"></div>`;
    h += `<div class="check"><input type="checkbox" data-bind="countdown" ${state.countdown ? 'checked' : ''}> 自动启动倒计时</div>`;
    h += `<div class="field"><label class="row">剩余秒数 <span class="val" id="secVal">${state.seconds}</span></label>
      <input type="range" min="-1" max="15" value="${state.seconds}" data-bind="seconds" ${state.countdown ? '' : 'disabled'}></div>`;
  } else if (state.mode === 'transition') {
    h += transitionSelect();
  } else {
    h += `<div class="check"><input type="checkbox" data-bind="success" ${state.success ? 'checked' : ''}> 成功状态</div>`;
    h += `<div class="field"><label>标题</label><input type="text" data-bind="rtitle" value="${esc(state.rtitle)}"></div>`;
    h += `<div class="field"><label>第一行</label><input type="text" data-bind="line1" value="${esc(state.line1)}"></div>`;
    h += `<div class="field"><label>第二行</label><input type="text" data-bind="line2" value="${esc(state.line2)}"></div>`;
  }
  h += '<div class="subhead">背景</div>' + themeControl('bg');
  return h;
}
function groupInspector(id) {
  const n = NODES[id];
  if (id === 'canvas') return canvasInspector();
  if (n.children) {
    return `<h2>${n.label}</h2>
      <div class="note">在左侧展开并选择子元素进行编辑；点击眼睛可整组显示/隐藏。</div>`;
  }
  let h = `<h2>${n.label}</h2>`;
  const own = [];
  if (n.show) own.push([n.show, false]);
  for (const f of (n.flags || [])) own.push([f, false]);
  if (n.countdown) own.push(['countdown', true]);
  for (const [f, isCd] of own) {
    const on = isCd ? state.countdown : state.show[f] !== -1;
    const bind = isCd ? 'countdown' : 'show.' + f;
    h += `<div class="check"><input type="checkbox" data-bind="${bind}" ${on ? 'checked' : ''}> ${SHOW_LABEL[f]}</div>`;
  }
  if (n.countdown) {
    h += `<div class="field"><label class="row">剩余秒数 <span class="val" id="secVal">${state.seconds}</span></label>
      <input type="range" min="-1" max="15" value="${state.seconds}" data-bind="seconds" ${state.countdown ? '' : 'disabled'}></div>`;
  }
  if (n.entries) {
    h += `<div class="field"><label class="row">条目间距 <span class="val" id="gapVal">${state.gap || '默认'}</span></label>
      <input type="range" min="0" max="20" value="${state.gap}" data-bind="gap"></div>`;
  }
  if (id === 'result') {
    h += `<div class="subhead">结果页文案</div>
      <div class="check"><input type="checkbox" data-bind="success" ${state.success ? 'checked' : ''}> 成功状态</div>
      <div class="field"><label>标题</label><input type="text" data-bind="rtitle" value="${esc(state.rtitle)}"></div>
      <div class="field"><label>第一行</label><input type="text" data-bind="line1" value="${esc(state.line1)}"></div>
      <div class="field"><label>第二行</label><input type="text" data-bind="line2" value="${esc(state.line2)}"></div>`;
  }
  h += strBlock(n);
  if (n.theme && n.theme.length) {
    h += '<div class="subhead">样式</div>';
    for (const key of n.theme) h += themeControl(key);
  }
  if (n.texts && n.texts.length) {
    h += '<div class="subhead">字体</div>';
    for (const id2 of n.texts) h += fontBlock(id2);
  }
  if (n.entries)
    h += '<div class="note">选中左侧具体条目可编辑名称、副题与高度。</div>';
  return h;
}
function entryInspector(i) {
  const e = state.entries[i];
  if (!e) return '<h2>条目</h2>';
  return `<h2>条目 ${i + 1}</h2>
    <div class="field"><label>名称</label><input type="text" data-bind="entries.${i}.name" value="${esc(e.name)}"></div>
    <div class="field"><label>副题</label><input type="text" data-bind="entries.${i}.sub" value="${esc(e.sub)}"></div>
    <div class="field"><label>图标角色</label><select data-bind="entries.${i}.role">${
      ROLES.map((r, k) => `<option value="${k}" ${k === e.role ? 'selected' : ''}>${r}</option>`).join('')
    }</select></div>
    <div class="field"><label class="row">高度 <span class="val" id="h${i}">${e.h || '默认'}</span></label>
      <input type="range" min="0" max="40" value="${e.h}" data-bind="entries.${i}.h">
      <div class="note">文字随高度自适应，副标题固定为主标题的 1/2。</div></div>
    <div class="subhead">对应操作</div>
    <div class="field"><label>菜单动作（src/xboot.env bootmenu_${i}）</label>
      <input type="text" class="mono" readonly
        value="${esc((COMMANDS[i] || {}).command || '（由 xboot.env 定义）')}"></div>
    <div class="note">固件启动时执行该命令。${i === state.entries.length - 1 ? '（退出项，对应 ESC/0）' : ''}</div>
    <div class="subhead">标题字体</div>${fontBlock('entry_name')}
    <div class="subhead">副题字体</div>${fontBlock('entry_sub')}`;
}
function renderInspector() {
  let h;
  if (ui.sel.kind === 'canvas') h = canvasInspector();
  else if (ui.sel.kind === 'entry') h = entryInspector(ui.sel.index);
  else h = groupInspector(ui.sel.id);
  $('inspector').innerHTML = h;
}
function renderToolbar() {
  document.querySelectorAll('[data-scene]').forEach(b =>
    b.classList.toggle('active', b.dataset.scene === state.mode));
  document.querySelectorAll('[data-zoom]').forEach(b =>
    b.classList.toggle('active', Number(b.dataset.zoom) === ui.zoom));
}
function renderAll() { renderLayers(); renderInspector(); renderToolbar(); }

/* ---------- structural changes ---------- */
function refreshLabels(changed) {
  const set = (id, v) => { const e = $(id); if (e) e.textContent = v; };
  if (/^entries\.\d+\.h$/.test(changed)) {
    const i = changed.split('.')[1];
    set('h' + i, state.entries[i].h ? state.entries[i].h : '默认');
  } else if (/^text\..+\.scale$/.test(changed)) {
    const id = changed.split('.')[1];
    set('ts_' + id, state.text[id].scale ? state.text[id].scale + '%' : '默认');
  } else if (changed === 'gap') set('gapVal', state.gap ? state.gap : '默认');
  else if (changed === 'seconds') set('secVal', state.seconds);
}
function setCount(n) {
  n = Math.max(2, Math.min(12, n));
  while (state.entries.length < n) {
    const i = state.entries.length;
    state.entries.push({ name:'ITEM ' + (i + 1), sub:'', role:6, h:0 });
  }
  state.entries.length = n;
  if (state.active >= n) state.active = n - 1;
  if (ui.sel.kind === 'entry' && ui.sel.index >= n) ui.sel = { kind:'group', id:'entries' };
  renderAll(); schedule();
}
function addEntry() { setCount(state.entries.length + 1); }
function removeEntry(i) {
  if (state.entries.length <= 2) return;
  state.entries.splice(i, 1);
  if (state.active >= state.entries.length) state.active = state.entries.length - 1;
  if (ui.sel.kind === 'entry')
    ui.sel = { kind:'entry', index:Math.min(state.active, state.entries.length - 1) };
  renderAll(); schedule();
}
function selectEntry(i) {
  if (state.mode === 'menu') state.active = i;
  ui.sel = { kind:'entry', index:i };
  renderLayers(); renderInspector(); schedule();
}
function selectGroup(id) { ui.sel = { kind:'group', id }; renderLayers(); renderInspector(); }
function syncActive() {
  if (ui.sel.kind === 'entry') ui.sel.index = state.active;
  renderLayers();
  if (ui.sel.kind === 'entry') renderInspector();
}

/* ---------- events ---------- */
$('layers').addEventListener('click', e => {
  const collapse = e.target.closest('[data-collapse]');
  if (collapse) {
    const id = collapse.dataset.collapse;
    ui.collapsed[id] = !ui.collapsed[id];
    renderLayers(); return;
  }
  const eye = e.target.closest('[data-eye-node]');
  if (eye) {
    const flags = nodeFlagKeys(eye.dataset.eyeNode);
    const on = !flags.every(flagOn);
    flags.forEach(f => setFlag(f, on));
    renderLayers(); renderInspector(); renderToolbar(); schedule(); return;
  }
  const del = e.target.closest('[data-del]');
  if (del) { removeEntry(Number(del.dataset.del)); return; }
  if (e.target.closest('[data-act="add"]')) { addEntry(); return; }
  const entry = e.target.closest('[data-sel-entry]');
  if (entry) { selectEntry(Number(entry.dataset.selEntry)); return; }
  const grp = e.target.closest('[data-sel-group]');
  if (grp) selectGroup(grp.dataset.selGroup);
});
$('inspector').addEventListener('input', e => {
  const th = e.target.closest('[data-theme]');
  if (th) {
    const key = th.dataset.theme;
    if (THEME_SPEC[key].kind === 'color') state.theme[key] = '#' + th.value.replace('#', '');
    else state.theme[key] = Number(th.value);
    const val = th.closest('.field').querySelector('.val');
    if (val) val.textContent = th.value;
    schedule(); return;
  }
  const st = e.target.closest('[data-str]');
  if (st) { state.str[st.dataset.str] = st.value; schedule(); return; }
  const el = e.target.closest('[data-bind]');
  if (!el) return;
  const path = el.dataset.bind;
  let v = el.value;
  if (el.type === 'checkbox') v = el.checked;
  else if (el.type === 'number' || el.type === 'range') v = Number(v);
  else if (path.endsWith('.role')) v = Number(v);
  else if (path.endsWith('.rgb')) v = v.replace('#', '');
  if (path.startsWith('show.')) v = el.checked ? 1 : -1;
  setPath(path, v);
  refreshLabels(path);
  if (path === 'countdown') { renderLayers(); renderInspector(); }
  else if (path.startsWith('show.')) renderLayers();
  schedule();
});
$('inspector').addEventListener('change', e => {
  const cr = e.target.closest('#countRange');
  if (cr) { setCount(Number(cr.value)); return; }
  const el = e.target.closest('[data-bind]');
  if (el && el.tagName === 'SELECT') { refreshLabels(el.dataset.bind); schedule(); }
});
$('inspector').addEventListener('click', e => {
  const reset = e.target.closest('[data-theme-reset]');
  if (reset) { delete state.theme[reset.dataset.themeReset]; renderInspector(); schedule(); return; }
  const sreset = e.target.closest('[data-str-reset]');
  if (sreset) { delete state.str[sreset.dataset.strReset]; renderInspector(); schedule(); return; }
  const size = e.target.closest('[data-size]');
  if (size) {
    const [w, h] = size.dataset.size.split(',').map(Number);
    state.width = w; state.height = h; lastKey = ''; renderInspector(); schedule();
  }
});
$('topbar').addEventListener('click', e => {
  const tab = e.target.closest('[data-scene]');
  if (tab) { state.mode = tab.dataset.scene; renderAll(); schedule(); return; }
  const z = e.target.closest('[data-zoom]');
  if (z) { ui.zoom = Number(z.dataset.zoom); renderToolbar(); schedule(); }
});

$('buildb').addEventListener('click', async () => {
  if (PACKAGING) return;
  PACKAGING = true;
  const b = $('buildb'); const old = b.textContent;
  b.disabled = true; b.textContent = '构建中…';
  $('meta').textContent = '烘焙设计并构建镜像（bake + make op8 + package）…';
  try {
    const res = await fetch('/package?state=' + encodeState(state));
    if (!res.ok) throw new Error(await res.text());
    const d = await res.json();
    $('meta').textContent = '镜像完成：' + d.image + ' · ' + d.sha256.slice(0, 12) + '…';
    const dl = p => '/download?path=' + encodeURIComponent(p);
    $('buildout').innerHTML =
      '<div class="field"><label>固件镜像（96 MiB，带 AVB footer，可直接刷 boot_a/boot_b）</label>' +
      '<a class="dl" href="' + dl(d.image) + '">下载 boot 镜像</a>' +
      (d.experimental ? '<a class="dl" href="' + dl(d.experimental) + '">下载实验镜像（无 AVB）</a>' : '') +
      '</div><div class="note">profile: ' + d.profile + '<br>sha256: ' + d.sha256 + '</div>' +
      '<div class="field"><label>烧写命令（自行执行）</label><pre>' + d.steps.join('\n') + '</pre></div>';
    $('modaltitle').textContent = '可烧写镜像已生成';
    $('modal').hidden = false;
  } catch (err) {
    $('meta').textContent = '构建失败：' + err.message;
    $('buildout').innerHTML = '<pre>构建失败：\n' + err.message + '</pre>';
    $('modaltitle').textContent = '构建失败';
    $('modal').hidden = false;
  } finally {
    PACKAGING = null; b.disabled = false; b.textContent = old;
  }
});
$('modalclose').addEventListener('click', () => { $('modal').hidden = true; });

/* ---------- rendering requests ---------- */
function encodeState(s) {
  const bytes = new TextEncoder().encode(JSON.stringify(s || state));
  let bin = '';
  bytes.forEach(b => bin += String.fromCharCode(b));
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}
const DPR = () => window.devicePixelRatio || 1;
let render = { w: state.width, h: state.height };
function targetSize() {
  const stage = $('stage');
  const availW = Math.max(1, stage.clientWidth - 48);
  const availH = Math.max(1, stage.clientHeight - 48);
  const aspect = state.width / state.height;
  let fitW = availW, fitH = fitW / aspect;
  if (fitH > availH) { fitH = availH; fitW = fitH * aspect; }
  const cssW = fitW * ui.zoom, cssH = fitH * ui.zoom;
  const rw = Math.max(320, Math.min(1080, Math.round(cssW * DPR())));
  const rh = Math.max(480, Math.min(2400, Math.round(cssH * DPR())));
  return { rw, rh, cssW: rw / DPR(), cssH: rh / DPR() };
}
let pending = null, token = 0, lastKey = '', layoutCache = { sig: '', data: null };
function schedule() {
  if (pending) return;
  pending = requestAnimationFrame(() => { pending = null; update(); });
}
async function update() {
  const t = targetSize();
  render = { w: t.rw, h: t.rh };
  const raw = encodeState(Object.assign({}, state, { width: t.rw, height: t.rh }));
  if (raw === lastKey) return;
  lastKey = raw;
  img.style.width = t.cssW + 'px';
  img.style.height = t.cssH + 'px';
  const id = ++token;
  const t0 = performance.now();
  const probe = new Image();
  probe.onload = () => {
    if (id !== token) return;
    img.src = probe.src;
    $('meta').textContent = '渲染 ' + Math.round(performance.now() - t0) + ' ms · ' +
      t.rw + '×' + t.rh + ' · 1:1 物理像素' + (DPR() > 1 ? '（' + DPR() + 'x）' : '') +
      ' · 真实 C 渲染器输出';
  };
  probe.onerror = () => { $('meta').textContent = '渲染失败'; };
  probe.src = '/frame.bmp?state=' + raw;
}
async function fetchLayout() {
  const sig = JSON.stringify([render.w, render.h, state.entries.length, state.gap,
    state.entries.map(e => e.h)]);
  if (layoutCache.sig === sig && layoutCache.data) return layoutCache.data;
  const s = Object.assign({}, state, { width: render.w, height: render.h });
  const res = await fetch('/layout?state=' + encodeState(s));
  layoutCache = { sig, data: await res.json() };
  return layoutCache.data;
}

/* ---------- canvas interaction ---------- */
let drag = null, moved = false;
img.addEventListener('pointerdown', e => {
  if (state.mode !== 'menu') return;
  drag = { x:e.clientX, y:e.clientY, a:state.active, s:state.seconds };
  moved = false;
  img.classList.add('dragging');
  img.setPointerCapture(e.pointerId);
});
img.addEventListener('pointermove', e => {
  if (!drag) return;
  e.preventDefault();
  if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 6) moved = true;
  const step = img.clientHeight / (state.entries.length + 4);
  state.active = Math.max(0, Math.min(state.entries.length - 1,
    drag.a + Math.round((e.clientY - drag.y) / step)));
  if (state.countdown)
    state.seconds = Math.max(-1, Math.min(15, drag.s - Math.round((e.clientX - drag.x) / 22)));
  syncActive();
  schedule();
});
for (const ev of ['pointerup', 'pointercancel'])
  img.addEventListener(ev, async e => {
    if (!drag) return;
    img.classList.remove('dragging');
    const wasDrag = moved;
    drag = null;
    if (!wasDrag && state.mode === 'menu') {
      const rect = img.getBoundingClientRect();
      const x = (e.clientX - rect.left) * render.w / rect.width;
      const y = (e.clientY - rect.top) * render.h / rect.height;
      const lay = await fetchLayout();
      for (const card of lay.cards)
        if (x >= card.x && x < card.x + card.w && y >= card.y && y < card.y + card.h) {
          selectEntry(card.index); break;
        }
    }
  });
window.addEventListener('resize', () => { lastKey = ''; schedule(); });

renderAll();
update();
</script>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _state(self, parsed):
        raw = parse_qs(parsed.query).get("state", [""])[0]
        return raw, decode_state(raw)

    def _send(self, body, ctype, code=200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path in ("/", "/index.html"):
            self._send(PAGE.encode(), "text/html; charset=utf-8")
            return
        if parsed.path in ("/frame.bmp", "/layout"):
            try:
                raw, state = self._state(parsed)
                kind = "bmp" if parsed.path == "/frame.bmp" else "layout"
                body = cached(kind, raw, state)
            except Exception as exc:  # noqa: BLE001 - report errors to the page
                self._send(str(exc).encode(), "text/plain; charset=utf-8", 500)
                return
            self._send(body, "image/bmp" if kind == "bmp" else "application/json")
            return
        if parsed.path == "/env":
            body = json.dumps({"commands": bootmenu_commands()}).encode()
            self._send(body, "application/json")
            return
        if parsed.path == "/package":
            try:
                _, state = self._state(parsed)
                body = json.dumps(run_package(state)).encode()
            except Exception as exc:  # noqa: BLE001 - report build errors to the page
                self._send(str(exc).encode(), "text/plain; charset=utf-8", 500)
                return
            self._send(body, "application/json")
            return
        if parsed.path == "/download":
            rel = parse_qs(parsed.query).get("path", [""])[0]
            base = os.path.realpath(os.path.join(ROOT, "artifacts"))
            full = os.path.realpath(rel if os.path.isabs(rel) else os.path.join(ROOT, rel))
            if not full.startswith(base + os.sep) or not os.path.isfile(full):
                self.send_error(403)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition",
                             'attachment; filename="%s"' % os.path.basename(full))
            self.send_header("Content-Length", str(os.path.getsize(full)))
            self.end_headers()
            with open(full, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    self.wfile.write(chunk)
            return
        self.send_error(404)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8757)
    ap.add_argument("--open", action="store_true", help="open the page in a browser")
    args = ap.parse_args()

    build()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = "http://%s:%d/" % (args.host, args.port)
    print("X-Boot menu design preview:", url, flush=True)
    print("press Ctrl-C to stop", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
