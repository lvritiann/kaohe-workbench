# -*- coding: utf-8 -*-
"""record_sync_auto.py 块版式回归测试（不依赖金山环境）

背景：2026-11-26 发现 auto 版仍写死 73 项偏移（OFF_ITEM_END=75 / OFF_TAIL=77），
      在已换版的 80 项表上会做两件坏事：
        ① 第 74—80 项永远不写分（E:I 只写到 r0+75）
        ② 尾行的「折算得分」写进 r0+77 = 第 75 项那一行，
           把该项的序号/标准分/说明覆盖成文字 → 整块合计从 100 变 93
      本测试就盯这两件事。

验证点：
  1. 80 项块：明细 80 行全写、尾行落在 r0+84、第 75 项完好
  2. 80 项块：第 80 项扣分能落到 E/F 列（旧版会丢）
  3. 73 项旧块：行为不变（尾行 r0+77）
  4. 同表混排 73/80 不串行
  5. 表顶有 5 行空行 + 86 行块高时仍能探到 30 块（PROBE_ROWS 余量）

用法：python tools/_t_sync_auto.py
"""
import importlib.util
import io
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAIL = []


def chk(cond, msg):
    if cond:
        print("  ok   %s" % msg)
    else:
        print("  FAIL %s" % msg)
        FAIL.append(msg)


# ---------------------------------------------------------------- Range mock
class FakeRange:
    def __init__(self, ws, ref):
        self.ws = ws
        self.ref = ref

    def _parse(self):
        return self.ref.split(":") if ":" in self.ref else (self.ref, self.ref)

    @staticmethod
    def _split(cell):
        col = ""
        for ch in cell:
            if ch.isalpha():
                col += ch
            else:
                break
        return col.upper(), int(cell[len(col):])

    @staticmethod
    def _ci(col):
        n = 0
        for ch in col:
            n = n * 26 + (ord(ch) - 64)
        return n - 1

    def _cells(self):
        a, b = self._parse()
        c1, r1 = self._split(a)
        c2, r2 = self._split(b)
        return self._ci(c1), r1, self._ci(c2), r2

    @property
    def Value2(self):
        c1, r1, c2, r2 = self._cells()
        g = self.ws.grid
        if r1 == r2 and c1 == c2:
            return g[r1 - 1][c1] if r1 - 1 < len(g) and c1 < len(g[r1 - 1]) else None
        out = []
        for r in range(r1, r2 + 1):
            row = g[r - 1] if r - 1 < len(g) else []
            out.append([(row[c] if c < len(row) else None) for c in range(c1, c2 + 1)])
        return out

    @Value2.setter
    def Value2(self, val):
        c1, r1, c2, r2 = self._cells()
        g = self.ws.grid
        while len(g) < r2:
            g.append([])
        if r1 == r2 and c1 == c2:
            row = g[r1 - 1]
            while len(row) <= c1:
                row.append(None)
            row[c1] = val
            return
        for i, r in enumerate(range(r1, r2 + 1)):
            row = g[r - 1]
            while len(row) <= c2:
                row.append(None)
            src = val[i] if i < len(val) else []
            for j, c in enumerate(range(c1, c2 + 1)):
                row[c] = src[j] if j < len(src) else None


class FakeWS:
    def __init__(self, nrows):
        self.grid = [[None] * 9 for _ in range(nrows)]

    def Range(self, ref):
        return FakeRange(self, ref)


def make_block(ws, r0, items):
    """r0 为 1-based 标题行；items: [(no, std)]"""
    ws.Range("A%d" % r0).Value2 = "二级运营检查记录"
    ws.Range("A%d" % (r0 + 2)).Value2 = "序号"
    for i, (no, std) in enumerate(items):
        r = r0 + 3 + i
        ws.Range("A%d" % r).Value2 = no
        ws.Range("D%d" % r).Value2 = std
    tr = r0 + 3 + len(items)
    ws.Range("A%d" % tr).Value2 = "合计"
    ws.Range("G%d" % tr).Value2 = sum(s for _, s in items)


SHEETS = {}


class FakeSheets(object):
    pass


class FakeApp(object):
    def __init__(self):
        self.ActiveWorkbook = types.SimpleNamespace(
            Save=lambda: None, Close=lambda: None)

    def Sheets(self, name):
        return SHEETS[name]


def auto_builtin_app():
    """取回 load_auto() 注入到 builtins 的那个 FakeApp 实例。"""
    import builtins
    return builtins.Application


def load_auto():
    """加载 record_sync_auto.py。它在模块末尾无条件 _run()，
    所以先把 Application / Workbooks 塞进 builtins，让它安全空转。"""
    import builtins
    builtins.Application = FakeApp()
    builtins.Workbooks = types.SimpleNamespace(
        Open=lambda *a, **k: (_ for _ in ()).throw(Exception("mock: 打不开")))
    spec = importlib.util.spec_from_file_location(
        "record_sync_auto",
        os.path.join(ROOT, "tools", "airscript", "record_sync_auto.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def build_sheet(n_blocks, n_items, per, block_h, top_pad=0):
    rows = top_pad + block_h * n_blocks + 5
    ws = FakeWS(rows)
    items = [(i + 1, per[i]) for i in range(n_items)]
    for k in range(n_blocks):
        make_block(ws, top_pad + 1 + k * block_h, items)
    return ws


def main():
    d = json.load(io.open(os.path.join(ROOT, "docs", "data", "items.json"), encoding="utf-8"))
    per80 = [it["score"] for it in d["items"]]
    per73 = [2] * 27 + [1] * 46

    print("\n[0] 加载脚本")
    auto = load_auto()
    chk(len(per80) == 80 and sum(per80) == 100,
        "items.json 80 项 / 合计 %d 分" % sum(per80))
    chk(auto.PROBE_ROWS >= 2600,
        "PROBE_ROWS = %d（80 项 30 块需 ≥2600）" % auto.PROBE_ROWS)

    ST = auto.STATIONS

    # ---------- 情形 1：80 项 · 85 行/块 ----------
    print("\n[1] 80 项 / 85 行每块 · 30 站")
    SHEETS.clear()
    ws = build_sheet(30, 80, per80, 85)
    SHEETS["2026-12"] = ws
    starts = auto._block_starts(ws)
    chk(len(starts) == 30, "块起点探测 = %d 块" % len(starts))

    rec = {(ST[0], "2026-12"): {80: (0, "扣分", "末项扣分测试", "p.jpg", "")}}
    meta = {(ST[0], "2026-12"): ("张三", "2026-12-10", "")}
    f, c, k = auto.sync_month(None, "2026-12", rec, meta)
    chk((f, c, k) == (1, 0, 29), "有扣分 1 / 满分 0 / 未检查 29（实得 %d/%d/%d）" % (f, c, k))

    r0 = 1
    # ★ 核心断言一：第 75 项（r0+77）不能被尾行覆盖
    chk(ws.Range("A%d" % (r0 + 77)).Value2 == 75,
        "第 75 项序号完好（实际 %r）" % (ws.Range("A%d" % (r0 + 77)).Value2,))
    chk(ws.Range("D%d" % (r0 + 77)).Value2 == per80[74],
        "第 75 项标准分完好（实际 %r）" % (ws.Range("D%d" % (r0 + 77)).Value2,))
    g75 = str(ws.Range("G%d" % (r0 + 77)).Value2 or "")
    chk("折算" not in g75 and "运营段" not in g75 and "一票否决" not in g75,
        "第 75 项说明未被尾行覆盖（实际 %r）" % (g75,))

    # ★ 核心断言二：第 74—80 项全部写了分（旧版这三行之后是空白）
    missing = []
    for no in range(74, 81):
        r = r0 + 3 + (no - 1)
        if ws.Range("E%d" % r).Value2 is None:
            missing.append(no)
    chk(not missing, "第 74—80 项全部写入得分（漏写：%s）" % (missing or "无"))

    # ★ 核心断言三：第 80 项扣分落到 E/F 列
    r80 = r0 + 3 + 79
    chk(ws.Range("E%d" % r80).Value2 == 0, "第 80 项得分 = 0（实际 %r）" % (ws.Range("E%d" % r80).Value2,))
    chk(ws.Range("F%d" % r80).Value2 == "扣分",
        "第 80 项结果 = 扣分（实际 %r）" % (ws.Range("F%d" % r80).Value2,))
    chk(ws.Range("G%d" % r80).Value2 == "末项扣分测试", "第 80 项说明带过来了")

    # ★ 核心断言四：尾行落在 r0+84，且合计行仍是「合计」
    chk(ws.Range("A%d" % (r0 + 84)).Value2 is not None
        and "折算得分" in str(ws.Range("A%d" % (r0 + 84)).Value2),
        "尾行 r0+84 写了折算得分（实际 %r）" % (ws.Range("A%d" % (r0 + 84)).Value2,))
    chk(ws.Range("A%d" % (r0 + 83)).Value2 == "合计",
        "合计行仍在 r0+83（实际 %r）" % (ws.Range("A%d" % (r0 + 83)).Value2,))
    chk(ws.Range("D%d" % (r0 + 84)).Value2 is not None, "尾行运营段得分已写")

    # 折算分：扣掉第 80 项，其余满分 → 100 - per80[79]
    conv_txt = str(ws.Range("A%d" % (r0 + 84)).Value2)
    exp = round((100 - per80[79]) / 100.0 * 100, 2)
    chk(("%g" % exp) in conv_txt, "折算分 %.2f 已写入（%s）" % (exp, conv_txt))

    # ---------- 情形 2：73 项旧块行为不变 ----------
    print("\n[2] 73 项 / 78 行每块 · 旧块不受影响")
    SHEETS.clear()
    ws2 = build_sheet(30, 73, per73, 78)
    SHEETS["2026-11"] = ws2
    rec2 = {(ST[0], "2026-11"): {73: (0, "扣分", "旧块末项", "", "")}}
    meta2 = {(ST[0], "2026-11"): ("李四", "2026-11-10", "")}
    f, c, k = auto.sync_month(None, "2026-11", rec2, meta2)
    chk((f, c, k) == (1, 0, 29), "旧块统计 = %d/%d/%d" % (f, c, k))
    # 73 项块：明细 r0+3…r0+75（第 73 项在 76 行），合计 77 行，尾行 78 行
    chk(ws2.Range("A76").Value2 == 73, "第 73 项序号完好（实际 %r）" % (ws2.Range("A76").Value2,))
    chk(ws2.Range("A77").Value2 == "合计", "合计行仍在 77（实际 %r）" % (ws2.Range("A77").Value2,))
    chk(ws2.Range("A78").Value2 is not None
        and "折算得分" in str(ws2.Range("A78").Value2),
        "尾行 78 写了折算得分（旧版式正确，实际 %r）" % (ws2.Range("A78").Value2,))

    # ---------- 情形 3：混排 73/80 不串行 ----------
    print("\n[3] 同表混排 73 项块与 80 项块")
    SHEETS.clear()
    ws3 = FakeWS(78 * 10 + 85 * 10 + 20)
    items73 = [(i + 1, per73[i]) for i in range(73)]
    items80 = [(i + 1, per80[i]) for i in range(80)]
    r = 1
    for k2 in range(10):
        make_block(ws3, r, items73)
        r += 78
    for k2 in range(10):
        make_block(ws3, r, items80)
        r += 85
    starts3 = auto._block_starts(ws3)
    chk(len(starts3) == 20, "混排块起点 = %d 块" % len(starts3))
    cnts = []
    for i, s in enumerate(starts3):
        nx = starts3[i + 1] if i + 1 < len(starts3) else None
        a, b, tail, cnt, how = auto._block_layout(ws3, s, nx)
        cnts.append(cnt)
    chk(cnts[:10] == [73] * 10, "前 10 块识别为 73 项")
    chk(cnts[10:] == [80] * 10, "后 10 块识别为 80 项")
    # 第 11 块（首个 80 项块）的尾行应是 r0+84，不是 r0+77
    s11 = starts3[10]
    a, b, tail, cnt, how = auto._block_layout(ws3, s11, starts3[11])
    chk(tail == s11 + 84, "80 项块尾行 = r0+84（实际偏移 %d）" % (tail - s11))

    # ---------- 情形 4：表顶 5 行空行 + 86 行块高 → 仍要探到 30 块 ----------
    print("\n[4] 表顶留 5 行 + 86 行块高（PROBE_ROWS 余量）")
    SHEETS.clear()
    ws4 = build_sheet(30, 80, per80, 86, top_pad=5)
    starts4 = auto._block_starts(ws4)
    last_title = starts4[-1] if starts4 else 0
    chk(len(starts4) == 30, "探到 %d 块（末块标题行 %d）" % (len(starts4), last_title))
    chk(last_title < auto.PROBE_ROWS, "末块标题 %d < PROBE_ROWS %d" % (last_title, auto.PROBE_ROWS))

    # ---------- 情形 5：块数不足 30 时必须拒绝写入 ----------
    print("\n[5] 块数 ≠ 30 时整表拒绝")
    SHEETS.clear()
    ws5 = build_sheet(29, 80, per80, 85)
    SHEETS["2026-12"] = ws5
    before = [list(x) for x in ws5.grid]
    r5 = auto.sync_month(None, "2026-12",
                         {(ST[0], "2026-12"): {1: (0, "扣分", "", "", "")}},
                         {(ST[0], "2026-12"): ("王五", "2026-12-01", "")})
    chk(r5[0] == -1, "返回 -1 表示未写入（实际 %s）" % (r5,))
    chk(ws5.grid == before, "一格都没动")

    # ---------- 情形 6：空表自检（明细为空时验证记录表能否打开） ----------
    print("\n[6] 空表自检 _probe_year / _probe_targets")
    SHEETS.clear()
    SHEETS["2027-01"] = build_sheet(30, 80, per80, 85)
    SHEETS["2026-11"] = build_sheet(30, 73, per73, 78)
    _APP = auto_builtin_app()
    auto.Workbooks = types.SimpleNamespace(Open=lambda fid, kind=None: _APP)
    res = auto._probe_year("2027", "fid2027")
    chk(len(res) == 12, "试了 12 个月（%d）" % len(res))
    hit = [x for x in res if x[0] == "2027-01"][0]
    chk(hit[1] == 30 and hit[2] == [80], "2027-01 探到 %d 块 × %s 项" % (hit[1], hit[2]))
    miss = [x for x in res if x[1] is None]
    chk(len(miss) == 11, "其余 11 个月判为缺 sheet（%d）" % len(miss))
    res2 = auto._probe_year("2026", "fid2026")
    hit2 = [x for x in res2 if x[0] == "2026-11"][0]
    chk(hit2[1] == 30 and hit2[2] == [73], "2026-11 探到 %d 块 × %s 项" % (hit2[1], hit2[2]))
    # 自检整体不能抛异常（打不开要打印、要吞掉，不能阻断「空表跳过」）
    try:
        auto._probe_targets()
        ok = True
    except Exception as e:
        ok = False
        print("    异常：%s" % e)
    chk(ok, "_probe_targets() 不抛异常")

    # ---------- 情形 7：保存必须落到「Open 出来的那本簿」，不能落到宿主簿 ----------
    print("\n[7] 保存语义（云端：全局 Application 指向宿主簿）")

    class _Rec(object):
        def __init__(self, can_save=True):
            self.calls = []
            self.can_save = can_save

        def Save(self):
            # ★ 按 2026-11-26 12:24 云端实测：Workbooks 集合没有 Save
            if not self.can_save:
                raise AttributeError("Save")
            self.calls.append("save")

        def Close(self):
            self.calls.append("close")

    class _App(object):
        def __init__(self, tag):
            self.tag = tag
            self.wb = _Rec()
            self.Workbooks = _Rec(can_save=False)   # 只有 Close，模拟真实成员表
            self.ActiveWorkbook = _Rec()

        def Save(self):
            self.wb.Save()

    # 模拟云端：ctx 自带 Application；全局 Application 是「脚本宿主簿」
    ctx = types.SimpleNamespace()
    ctx.Application = _App("target")
    host = _App("host")
    import builtins
    saved_global = builtins.Application
    builtins.Application = host
    try:
        auto._SAVE_METHOD = None
        auto._CLOSE_METHOD = None
        ok, name = auto._save_ctx(ctx)
        chk(ok, "保存成功（走 %s）" % name)
        chk(name == "ctx.Application.ActiveWorkbook.Save()",
            "选中实测可用的 ActiveWorkbook 那条（实际 %s）" % name)
        chk(ctx.Application.ActiveWorkbook.calls == ["save"], "目标簿被 Save 了一次")
        chk(ctx.Application.Workbooks.calls == [], "Workbooks 没有 Save，没被误调")
        chk(host.wb.calls == [] and host.Workbooks.calls == [],
            "宿主簿一格没动（全局 Save 调用 %d 次）"
            % (len(host.wb.calls) + len(host.Workbooks.calls)))
        chk(auto._SAVE_METHOD == name, "生效方法已缓存：%s" % auto._SAVE_METHOD)
        ok2, name2 = auto._close_ctx(ctx)
        chk(ok2, "关闭成功（走 %s）" % name2)
        chk(host.Workbooks.calls == [], "关闭也没碰宿主簿")
    finally:
        builtins.Application = saved_global
        auto._SAVE_METHOD = None
        auto._CLOSE_METHOD = None

    # ---------- 情形 8：同一年两个月 → 记录表只 Open 一次 ----------
    print("\n[8] 同年两个月只 Open 一次（5 分钟预算）")
    SHEETS.clear()
    SHEETS["2027-01"] = build_sheet(30, 80, per80, 85)
    SHEETS["2027-02"] = build_sheet(30, 80, per80, 85)
    opens = []

    def _fake_open(fid, kind=None):
        opens.append(fid)
        return auto_builtin_app()

    detail = [["月份", "站名", "表类型", "序号", None, None, None, "得分",
               "结果", "说明", "检查人", "检查时间", "照片", "附件ID", None, "", "否决"]]
    for m in ("2027-01", "2027-02"):
        detail.append([m, ST[0], "运营检查", 1, None, None, None, 0,
                       "扣分", "测试", "张三", m + "-05", "p.jpg", "", None, "", ""])
    _orig_open = auto.Workbooks
    _orig_detail = auto._read_detail
    auto.Workbooks = types.SimpleNamespace(Open=_fake_open)
    auto._read_detail = lambda: detail
    auto._SAVE_METHOD = None
    auto._CLOSE_METHOD = None
    try:
        out = auto.main()
    finally:
        auto.Workbooks = _orig_open
        auto._read_detail = _orig_detail
        auto._SAVE_METHOD = None
        auto._CLOSE_METHOD = None
    chk(len(opens) == 1, "两个月同属 2027，Open 次数 = %d（应为 1）" % len(opens))
    chk(out is not None and len(out) == 2, "两个月都写了（%s）" % (out,))
    # 两个月的第 1 项都应被扣成 0
    r1 = SHEETS["2027-01"].Range("E4").Value2
    r2 = SHEETS["2027-02"].Range("E4").Value2
    chk(r1 == 0 and r2 == 0, "两月的第 1 项都写到 0（%r / %r）" % (r1, r2))

    print("\n" + "=" * 60)
    if FAIL:
        print("失败 %d 项：" % len(FAIL))
        for x in FAIL:
            print("  -", x)
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
