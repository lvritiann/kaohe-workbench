# -*- coding: utf-8 -*-
"""record_sync_auto 端到端模拟：造真表结构 → 喂模拟提交 → 跑 main() → 导出结果

目的：在不碰云端的前提下，看「记录表最后长什么样」。
用 docs/data/items.json 的真实 80 项题库与分值，块结构、行序、尾行位置
都和线上 2026-12 一模一样。

模拟三条明细（对应三种真实情形）：
  · 华山南：扣第 5 项(2分) + 第 80 项(1分)，NA 第 12 项(1分)  → 折算/运营段都要算
  · 旬阳南：零扣分占位行（序号为空）                          → 应为满分 100
  · 白河南：扣第 30 项，另有一票否决 v1                       → 否决文本要落尾行
其余 27 站未检查（保持空白，验证「不写」而不是「写 0」）

用法：python tools/_sim_sync_auto.py
输出：内部文档/模拟_记录表_2026-12_写入效果.xlsx
"""
import datetime
import importlib.util
import io
import json
import os
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "内部文档")
OUT_XLSX = os.path.join(OUT_DIR, "模拟_记录表_2026-12_写入效果.xlsx")

MONTH = "2026-12"
BLOCK_H = 85


def load(name, filename):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(ROOT, "tools", filename))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# _t_sync_auto 里有现成的 FakeRange/FakeWS/make_block 和 load_auto()
T = load("t_sync", "_t_sync_auto.py")
auto = T.load_auto()


def make_real_block(ws, r0, items, station):
    """造一块与线上一致的表：标题 / 信息 / 列头 / 80 项(序号·大类·项目·标准分) / 合计。"""
    ws.Range("A%d" % r0).Value2 = "二级运营检查记录 · %s站" % station
    ws.Range("A%d" % (r0 + 1)).Value2 = "站名：%s" % station
    ws.Range("C%d" % (r0 + 1)).Value2 = "会计月：%s" % MONTH
    ws.Range("A%d" % (r0 + 2)).Value2 = "序号"
    ws.Range("B%d" % (r0 + 2)).Value2 = "大类"
    ws.Range("C%d" % (r0 + 2)).Value2 = "检查项目"
    ws.Range("D%d" % (r0 + 2)).Value2 = "标准分"
    ws.Range("E%d" % (r0 + 2)).Value2 = "得分"
    ws.Range("F%d" % (r0 + 2)).Value2 = "结果"
    ws.Range("G%d" % (r0 + 2)).Value2 = "说明"
    ws.Range("H%d" % (r0 + 2)).Value2 = "照片文件名"
    ws.Range("I%d" % (r0 + 2)).Value2 = "照片附件ID"
    for i, it in enumerate(items):
        r = r0 + 3 + i
        ws.Range("A%d" % r).Value2 = it["no"]
        ws.Range("B%d" % r).Value2 = it["cat"]
        ws.Range("C%d" % r).Value2 = it["name"]
        ws.Range("D%d" % r).Value2 = it["score"]
    tr = r0 + 3 + len(items)
    ws.Range("A%d" % tr).Value2 = "合计"
    ws.Range("D%d" % tr).Value2 = sum(x["score"] for x in items)


def detail_row(month, station, no, score, result, note, cat="", name="",
               inspector="张明", when="2026-12-26 10:30", photo="", pid="",
               veto=""):
    """跟 score_write.js 完全一样的 19 列。"""
    return [month, station, "运营检查", no, cat, name, "", score, result,
            note, inspector, when, photo, pid, None, None, veto, "手机直落表", when]


def main():
    d = json.load(io.open(os.path.join(ROOT, "docs", "data", "items.json"), encoding="utf-8"))
    items = d["items"]
    per = [x["score"] for x in items]
    ST = auto.STATIONS

    # ---------- 1. 造 2026-12 记录表（30 块 × 85 行） ----------
    ws = T.FakeWS(BLOCK_H * len(ST) + 10)
    for k in range(len(ST)):
        make_real_block(ws, 1 + k * BLOCK_H, items, ST[k])
    T.SHEETS.clear()
    T.SHEETS[MONTH] = ws

    # ---------- 2. 造明细（模拟 3 次手机提交） ----------
    header = ["月份", "站名", "表类型", "序号", "大类", "项目", "标准分", "得分",
              "结果", "说明", "检查人", "提交时间", "照片文件名", "照片附件ID",
              "折算", "运营段", "否决项", "来源", "生成时间"]
    rows = [header]
    # 华山南：扣 2 项 + 1 项 NA
    rows.append(detail_row(MONTH, "华山南", 5, 0, "扣分", "灭火器压力不足，未按期检查",
                           items[4]["cat"], items[4]["name"],
                           photo="5_灭火器.jpg", pid="ID_5abc"))
    rows.append(detail_row(MONTH, "华山南", 80, 0, "扣分", "住宿登记缺 3 人签字",
                           items[79]["cat"], items[79]["name"]))
    rows.append(detail_row(MONTH, "华山南", 12, None, "NA", "本站无此法定义务事项",
                           items[11]["cat"], items[11]["name"]))
    # 旬阳南：零扣分占位行（序号空）
    rows.append([MONTH, "旬阳南", "运营检查", "", "", "本项巡检未发现不符合项（满分）",
                 "", "", "符合", "", "李强", "2026-12-27 09:10", "", "", None, None,
                 "", "手机直落表", "2026-12-27 09:10"])
    # 白河南：扣 1 项 + 一个一票否决
    rows.append(detail_row(MONTH, "白河南", 30, 0, "扣分", "危废暂存间未上锁",
                           items[29]["cat"], items[29]["name"], inspector="王涛",
                           when="2026-12-28 15:40"))
    rows.append(detail_row(MONTH, "白河南", "v1", None, "否决", "散装汽油销售未实名登记",
                           "一票否决", "散装汽油销售管控", inspector="王涛",
                           when="2026-12-28 15:40", veto="散装汽油销售管控"))

    # ---------- 3. 跑完整 main() ----------
    print("=" * 70)
    print("模拟执行 main()　（记录表 30 块 × 80 项，明细 7 行）")
    print("=" * 70)
    opens = []

    def _open(fid, kind=None):
        opens.append(fid)
        return T.auto_builtin_app()

    import builtins
    _o, _od = builtins.Workbooks, auto._read_detail
    builtins.Workbooks = types.SimpleNamespace(Open=_open)
    auto._read_detail = lambda: rows
    auto._SAVE_METHOD = None
    auto._CLOSE_METHOD = None
    try:
        result = auto.main()
    finally:
        builtins.Workbooks, auto._read_detail = _o, _od

    # ---------- 4. 导出 xlsx ----------
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    wb = Workbook()
    sh = wb.active
    sh.title = MONTH
    hdr_fill = PatternFill("solid", fgColor="DDEBF7")
    bad_fill = PatternFill("solid", fgColor="FFC7CE")
    na_fill = PatternFill("solid", fgColor="FFF2CC")
    ok_fill = PatternFill("solid", fgColor="E2EFDA")
    gray_font = Font(color="808080")

    for r, row in enumerate(ws.grid, start=1):
        for c, v in enumerate(row, start=1):
            if v is None:
                continue
            cell = sh.cell(row=r, column=c, value=v)
            cell.alignment = Alignment(vertical="center", wrap_text=(c == 3))
        a = row[0] if row else None
        if isinstance(a, str) and "二级运营检查记录" in a:
            for c in range(1, 10):
                sh.cell(row=r, column=c).fill = hdr_fill
            sh.cell(row=r, column=1).font = Font(bold=True, size=12)
        f = row[5] if len(row) > 5 else None
        if isinstance(a, str) and a.strip() in ("合计",):
            for c in range(1, 10):
                sh.cell(row=r, column=c).fill = ok_fill
        if f == "NA":
            for c in range(1, 10):
                sh.cell(row=r, column=c).fill = na_fill
        elif f == "扣分":
            for c in range(1, 10):
                sh.cell(row=r, column=c).fill = bad_fill
        if isinstance(a, str) and ("折算得分" in a or "运营段" in a or "一票否决" in a):
            for c in range(1, 10):
                sh.cell(row=r, column=c).fill = ok_fill
            sh.cell(row=r, column=1).font = Font(bold=True)

    widths = [7, 16, 30, 8, 8, 8, 34, 16, 12]
    for i, w in enumerate(widths, start=1):
        sh.column_dimensions[sh.cell(row=1, column=i).column_letter].width = w
    sh.freeze_panes = "A3"

    if not os.path.isdir(OUT_DIR):
        os.makedirs(OUT_DIR)
    wb.save(OUT_XLSX)

    # ---------- 5. 打印关键块 ----------
    def dump(station, note=""):
        k = ST.index(station)
        r0 = 1 + k * BLOCK_H
        print("")
        print("─" * 70)
        print("【%s】%s" % (station, note))
        print("─" * 70)
        g = ws.grid
        def show(r, label=""):
            row = g[r - 1] if r - 1 < len(g) else []
            cells = []
            for i in range(9):
                v = row[i] if i < len(row) else None
                cells.append("" if v is None else str(v))
            print("  行%-4d %s| %s" % (r, ("%-8s " % label) if label else "",
                                       " | ".join(cells)))
        show(r0, "标题")
        show(r0 + 1, "信息")
        show(r0 + 2, "列头")
        for no in (1, 5, 12, 30, 74, 79, 80):
            show(r0 + 2 + no, "第%d项" % no)
        show(r0 + 83, "合计")
        show(r0 + 84, "尾行")
        # 统计
        got = 0.0
        na = 0.0
        for i in range(80):
            row = g[r0 + 2 + i]
            v = row[4] if len(row) > 4 else None
            if isinstance(v, (int, float)):
                got += v
            elif v == "NA":
                na += (row[3] if isinstance(row[3], (int, float)) else 0)
        eff = 100.0 - na
        wrote_any = any(
            (g[r0 + 2 + i][4] is not None) for i in range(80)
            if r0 + 2 + i < len(g) and len(g[r0 + 2 + i]) > 4)
        if not wrote_any:
            print("  ── 未检查：E/F/G 三列一格都没写（这是对的：未检查 ≠ 0 分）")
        else:
            print("  ── 明细得分合计 %.2f（NA 扣分母 %.0f 分）→ 折算 %g ÷ %.0f × 100 = %.2f"
                  % (got, na, got, eff, (got / eff * 100) if eff else 0))

    dump("华山南", "扣第5项 + 第80项，NA 第12项（演示扣分/NA/折算三者同时出现）")
    dump("旬阳南", "零扣分占位行 → 应满分")
    dump("白河南", "扣第30项(1分) + 一票否决（否决文本落尾行）")
    dump(ST[3], "未检查站 → 应保持空白（不写 0）")

    print("")
    print("=" * 70)
    print("已导出：%s" % OUT_XLSX)
    print("Open 次数：%d（同一本簿只开一次）" % len(opens))
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
