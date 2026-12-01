# -*- coding: utf-8 -*-
"""考核记录·自动同步（触发式 · 跨工作簿写两本记录表）

v2.2  2026-11-26：按云端实测重排保存候选（ActiveWorkbook.Save 才是真入口）
v2.1  2026-11-26：保存/关闭改为运行时可探测，兼容桌面 ET 与云端 AirScript PY
v2.0  2026-11-26：兼容 73 项旧块与 80 项新块（题库换版）

版本自查：搜 "v2.2" 命中即最新；只有 "v2.1" 说明保存候选顺序还是旧的
（旧顺序也能跑对，只是会先撞一次 Workbooks.Save 不存在再回退，日志多一行异常）。

运行位置：数据源表「考核工作台数据源（V2.1）」的脚本。
  本簿「检查明细」被写入（手机提交 → AirScript webhook）→ 触发本脚本
  → 读明细 → 跨簿写 2026 / 2027 两本记录表的对应月份 sheet。

★★ v2.1 修的是「静默丢改动」，和跑在哪儿无关，两种环境都必须兜住：
  全局 Application 在桌面 ET 里指向「活动簿」（Open 之后就是目标簿），
  在云端 AirScript PY 沙箱里却永远指向**脚本宿主簿**（数据源表）。
  原来写死 Application.ActiveWorkbook.Save()：
    · 桌面端 → 能存对；
    · 云端   → 把数据源表存一遍，记录表的改动全部丢弃，
               日志还打印「已保存」，这是最难查的一类失败。
  现在 _save_ctx() / _close_ctx() 按优先级逐条试（先 ctx.Application 后全局），
  成功的那条会打进日志，形如「已保存 2027（ctx.Application.Workbooks.Save()）」。
  第一次跑完看这一行，就知道你的环境该用哪条，不必再猜。

★ v2.0 修了什么（都是拿 80 项表跑会出错的地方）：
  ① 明细区间与尾行改为**逐块探测**（按 A 列「合计」行定位），不再用 r0+75 / r0+77。
     旧值在 80 项块里错位 7 行：r0+75 是第 73 项（后 7 项永不写分），
     r0+77 是第 75 项（尾行的「折算得分」会把该项的序号、标准分、说明覆盖成文字）。
  ② PROBE_ROWS 2500 → 3200。80 项 30 块共 2550~2580 行，第 30 块标题在第 2466~2495 行，
     旧上限余量最多 5 行，模板顶部多一行说明就探不到第 30 块 → 整表被拒绝写入。
  ③ 每张表末尾打一行「块版式：80 项 × 30 块」，出问题时一眼看出踩了哪种块。
  ④ 明细为空时做一次只读自检，提前验证两本记录表能不能打开。

与 record_sync.py（手动版）的区别：
  ① 读明细优先用**本簿**，不再跨簿 Open 自己（少一次开销，也避免打开冲突）；
  ② 目标记录表**显式 Open（fileId）**，不再依赖「脚本所在的工作簿」——
     因为脚本现在住在数据源里，不是记录表里；
  ③ 不再按「当天会计月」挑一个月，而是处理**明细里出现过的最近 N 个月**。
     理由：现场检查在 25-31 日，正好跨 26 日会计月分界，一次行动会落在两个月里；
     按当天算必漏一半。改成「见谁写谁」，重复触发全量覆盖，天然幂等。

★ 触发器是「修改表格时」，会被每一次提交触发（15 站 × 每月 ≈ 15 次）。
  每次都全量重算，最后一次必然把所有站写对 —— 所以不要试图做增量，那才会漏。

★ 本脚本**只读**数据源，绝不对本簿写入 —— 否则会自己触发自己，形成死循环。
"""
import datetime

# ★ 金山 PY 沙箱进程是 UTC：实测 15:36 运行，脚本里 now() 记成 07:36，差 8 小时。
def _now():
    try:
        return (datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
                + datetime.timedelta(hours=8))
    except Exception:
        return datetime.datetime.utcnow() + datetime.timedelta(hours=8)


SRC_FILE_ID = "85jEfN5x3rM95XxYSTpi1xHALnB45UGde"   # 考核工作台数据源（本簿）
SRC_SHEET = "检查明细"

# 目标记录表：年份 → fileId（必须是**云文档**的 fileId，本地副本打不开）
TARGETS = {
    "2026": "AWRLUu972xMZmPAPqxiVrxHZwKguaLcED",                  # 考核记录_2026.xlsx（1-11 月 73 项/块高 78；12 月 80 项/85）
    "2027": "sGye2gpaJrMfmhiiZ4c6rxVEtevDVNFz1",                  # 考核记录_2027_新版.xlsx（全部 80 项/块高 85）
}

RECENT_MONTHS = 2       # 只处理明细里最近的 N 个会计月（2 = 覆盖跨 26 日分界）
INSPECT_BASE = 28.0     # V6：二级运营检查段基准分（V5 为 20）

# 明细为空时是否做「记录表连通性自检」（只读，Open + 探测 + Close，不写格子）。
# ★ 2026-11-26 已跑过并全部通过（两本各 12 张可写月表 / 30 块 × 80 项），故关闭。
#   实测这一趟要 77 秒（Open 2 本 + 24 张表各读 3200 行），而自动化触发有 5 分钟硬限，
#   留着它是纯浪费预算。只有在改过 fileId、换过表模板、或怀疑打不开时才临时改 True。
PROBE_ON_EMPTY = False

BLOCK_H = 79            # 仅当 _block_starts 只探到 1 块时的兜底步长；正常以标题行探测为准
TITLE_KEY = "二级运营检查记录"

# ★★ 2026-11-26 修正：探测上限从 2500 提到 3200。
#   80 项块高 85~86 行，30 块 = 2550~2580 行，第 30 块标题落在第 2466~2495 行。
#   旧值 2500 余量为 0（实测表顶留 5 行空行时第 30 块标题正好落在第 2500 行，
#   再多插 1 行说明就探不到它），
#   于是 len(starts)=29 → 整表被"安全拒绝"、当月数据一句不落地写不进。
#   宁可多读 700 行空值（几十毫秒），也不能少探一个块。
PROBE_ROWS = 3200

OFF_INFO = 1
OFF_ITEM_START = 3      # 明细首行固定 = 标题行 + 3（标题/信息/列头各 1 行）

# ★★ 下面两个偏移是 73 项旧版式的值，现已"退役为兜底"。
#   80 项新块里它们全错位 7 行：r0+75 是第 73 项、r0+77 是第 75 项。
#   若仍拿 r0+77 当尾行写「折算得分」，会把第 75 项的序号、标准分、说明直接覆盖掉
#   —— 而且覆盖成文字后 D 列不再可加，整块合计 100 变 93，一眼看去像题库坏了。
#   现在一律由 _block_layout() 按 A 列「合计」行探测真区间；这两个值只在两路探测
#   全失败时才用，并会打 WARN。
OFF_ITEM_END = 75       # 仅兜底：73 项时明细末行 = r0+75
OFF_TAIL = 77           # 仅兜底：73 项时尾行 = r0+77

TOTAL_WORDS = ("合计", "小计")

ACCEPT_TYPES = ("", "运营检查", "二级运营检查")
OK_WORDS = ("符合", "合格", "ok", "OK")

STATIONS = [
    "华山南", "华山北", "南沙南", "南沙北", "旬阳南", "旬阳北", "照金南", "照金北",
    "白河南", "白河北", "富平东", "富平西", "汉中东", "汉中西", "秦岭东", "秦岭西",
    "宁陕东", "宁陕西", "韩城东", "韩城西", "天汉水城东", "天汉水城西", "洋县东", "洋县西",
    "玉华宫东", "玉华宫西", "富县东", "富县西", "略阳东", "略阳西",
]


def _num(v, d=0.0):
    try:
        return float(v)
    except Exception:
        return d


def _norm_month(v):
    """「月份」列归一成 'YYYY-MM'。"""
    if v is None:
        return ""
    if hasattr(v, "year") and hasattr(v, "month"):
        return "%04d-%02d" % (int(v.year), int(v.month))
    s = str(v).strip()
    if not s:
        return ""
    if len(s) >= 7 and s[4] in "-/." and s[:4].isdigit() and s[5:7].isdigit():
        return "%s-%s" % (s[:4], s[5:7])
    digits = "".join(ch for ch in s if ch.isdigit())
    if len(digits) == 6:
        return "%s-%s" % (digits[:4], digits[4:6])
    return s


def _cell(r, i):
    return r[i] if len(r) > i else None


def _plain(v):
    """把 =DISPIMG("ID_xxx",1) 之类的公式转成纯文本。
    ★ 实测：明细 I 列（照片附件ID）是公式，原样搬进记录表会跨文件失去引用，
      单元格显示 #REF!。去掉前导等号，当文本存，至少留得下 ID 可查。"""
    s = str(v if v is not None else "").strip()
    if s.startswith("="):
        return s.lstrip("=").strip()
    return s


def _fmt_time(v):
    """明细「提交时间」可能是 Excel 日期序列号（如 46345.6194444444）。
    ★ 实测直接 str() 会写成那串数字，肉眼没法看。基准取 1899-12-30
      （Excel 为 1900 闰年 bug 做的偏移）。"""
    if v is None or v == "":
        return ""
    if isinstance(v, (int, float)) and 20000 < float(v) < 80000:
        try:
            base = datetime.datetime(1899, 12, 30)
            # 按秒四舍五入，避免截断成前一分钟（46345.6194444444 → 14:52 而非 14:51）
            secs = int(round(float(v) * 86400))
            return (base + datetime.timedelta(seconds=secs)).strftime("%Y-%m-%d %H:%M")
        except Exception:
            return str(v)
    s = str(v).strip()
    return s


def _open_ctx(file_id):
    """打开目标工作簿。返回 (ctx, opened)。
    不做「是否已打开」的探测：WPS 对已打开的文件会返回同一实例，
    而按 FullName 猜 fileId 的写法既不可靠又容易误判。"""
    return Workbooks.Open(file_id, "et"), True


# ★★ 保存/关闭：两种运行环境的语义完全不同，必须都兜住
#
#   桌面 ET（wpspyapi 模块）：Workbooks.Open 之后「活动簿」就是目标簿，
#                             Application.ActiveWorkbook.Save() 才对。
#   云端 AirScript PY 沙箱：全局 Application 永远指向**脚本宿主簿**（数据源表），
#                             目标簿只能从 ctx.Application 拿。
#                             此时用全局 ActiveWorkbook.Save() 会把数据源表存一遍，
#                             而记录表的改动**全部丢弃**——日志还显示「已保存」，
#                             是最难查的那种静默失败。
#
#   ★ 2026-11-26 12:24 云端实测（脚本环境 2.0，跑一段只读探针）：
#       B g.Application          : 有     ← 目标簿自带 Application，可用
#       C …Workbooks             : 有
#       D …Workbooks.Save        : 无  ★ 没有这个方法！集合只有 Close
#       E …Workbooks.Close       : 有  ★ 关闭走它，实测成功
#       F …ActiveWorkbook        : 有  ★ 保存走它
#       G g.Save / H g.Close     : 无
#     所以保存的正确入口是 ctx.Application.ActiveWorkbook.Save()，
#     而不是我原先猜的 Workbooks.Save()。顺序已按实测重排。
#
#   仍保留逐条兜底：客户端 wpspyapi 与云端沙箱的成员表不完全一致，
#   换环境时不该因为一条不认就整月不落表。
_SAVE_METHOD = None      # 首次成功后缓存，30 个站块不再重复试
_CLOSE_METHOD = None


def _candidates_save(ctx):
    out = []
    app = getattr(ctx, "Application", None)
    if app is not None:
        # 实测可用的一条，放最前
        out.append(("ctx.Application.ActiveWorkbook.Save()",
                    lambda: app.ActiveWorkbook.Save()))
        # 下面两条是给别的客户端版本留的后路，实测当前环境没有
        out.append(("ctx.Application.Workbooks.Save()",
                    lambda: app.Workbooks.Save()))
        out.append(("ctx.Application.Save()", lambda: app.Save()))
    out.append(("ctx.Workbooks.Save()",
                lambda: ctx.Workbooks.Save()))
    out.append(("ctx.Save()", lambda: ctx.Save()))
    # 全局这条放最后：它只对桌面语义成立，云端会存错本
    out.append(("Application.ActiveWorkbook.Save()",
                lambda: Application.ActiveWorkbook.Save()))
    return out


def _candidates_close(ctx):
    out = []
    app = getattr(ctx, "Application", None)
    if app is not None:
        out.append(("ctx.Application.Workbooks.Close()",
                    lambda: app.Workbooks.Close()))
        out.append(("ctx.Application.ActiveWorkbook.Close()",
                    lambda: app.ActiveWorkbook.Close()))
    out.append(("ctx.Workbooks.Close()", lambda: ctx.Workbooks.Close()))
    out.append(("ctx.Close()", lambda: ctx.Close()))
    out.append(("Application.ActiveWorkbook.Close()",
                lambda: Application.ActiveWorkbook.Close()))
    return out


def _call_first(cands, cache_attr):
    """按顺序试，第一个不抛异常的算成功。→ (描述, 错误串)
    成功后写进模块级缓存，后续直接复用同一条。"""
    global _SAVE_METHOD, _CLOSE_METHOD
    cached = _SAVE_METHOD if cache_attr == "_SAVE_METHOD" else _CLOSE_METHOD
    if cached:
        for name, fn in cands:
            if name == cached:
                try:
                    fn()
                    return name, ""
                except Exception as e:
                    # 缓存的那条这次不行了，作废重试全部
                    if cache_attr == "_SAVE_METHOD":
                        _SAVE_METHOD = None
                    else:
                        _CLOSE_METHOD = None
                    break
    errs = []
    for name, fn in cands:
        try:
            fn()
            if cache_attr == "_SAVE_METHOD":
                _SAVE_METHOD = name
            else:
                _CLOSE_METHOD = name
            return name, ""
        except Exception as e:
            errs.append("%s → %s" % (name, e))
    return "", " ｜ ".join(errs)


def _save_ctx(ctx):
    """保存 Open 出来的目标簿。→ (是否成功, 说明)"""
    name, err = _call_first(_candidates_save(ctx), "_SAVE_METHOD")
    if name:
        return True, name
    return False, err


def _close_ctx(ctx):
    """关闭 Open 出来的目标簿。→ (是否成功, 说明)"""
    name, err = _call_first(_candidates_close(ctx), "_CLOSE_METHOD")
    if name:
        return True, name
    return False, err


def _ws(ctx, name):
    if ctx is None:
        return Application.Sheets(name)
    app = getattr(ctx, "Application", None) or ctx
    return app.Sheets(name)


def _read_detail():
    """优先读本簿；本簿没有「检查明细」再跨簿拉数据源。"""
    try:
        return list(Application.Sheets(SRC_SHEET).Range("A1:S3000").Value2 or ())
    except Exception:
        pass
    g = Workbooks.Open(SRC_FILE_ID, "et")
    try:
        return list(g.Application.Sheets(SRC_SHEET).Range("A1:S3000").Value2 or ())
    finally:
        try:
            g.Application.Workbooks.Close()
        except Exception:
            pass


def _collect(rows):
    """→ rec[(站,月)] = {序号: (得分, 结果, 说明, 照片文件名, 照片附件ID)}
       meta[(站,月)] = (检查人, 检查日期, 否决串)
       months = 明细里出现过的会计月集合
       dropped = 表类型不在白名单的 (月, 站, 表类型)"""
    rec, meta, months, dropped = {}, {}, set(), []
    for r in rows[1:]:
        if not r or len(r) < 2:
            continue
        m = _norm_month(_cell(r, 0))
        st = str(_cell(r, 1) or "").strip()
        if not m or not st:
            continue
        typ = str(_cell(r, 2) or "").strip()
        if typ not in ACCEPT_TYPES:
            dropped.append((m, st, typ))
            continue
        months.add(m)
        key = (st, m)
        who = str(_cell(r, 10) or "").strip()
        when = _fmt_time(_cell(r, 11))
        veto = str(_cell(r, 16) or "").strip()
        w0, d0, v0 = meta.get(key, ("", "", ""))
        # 否决项文本写在该站每一行，必须保序去重，否则拼成 N 遍
        if veto:
            parts = [x.strip() for x in v0.split("；") if x.strip()]
            for x in veto.split("；"):
                x = x.strip()
                if x and x not in parts:
                    parts.append(x)
            v0 = "；".join(parts)
        meta[key] = (who or w0, when or d0, v0)
        no = _cell(r, 3)
        if no in (None, ""):
            continue                    # 占位行（满分站）
        try:
            no = int(no)
        except Exception:
            continue                    # 'v3' 等否决序号
        raw = _cell(r, 7)
        score = _num(raw, None) if raw not in (None, "") else None
        res = str(_cell(r, 8) or "").strip() or "扣分"
        note = str(_cell(r, 9) or "").strip()
        photo = str(_cell(r, 12) or "").strip()
        pid = _plain(_cell(r, 13))
        rec.setdefault(key, {})[no] = (score, res, note, photo, pid)
    return rec, meta, months, dropped


def _read_col_a(ws):
    """一次读回整列 A（PROBE_ROWS 行），供块起点探测与区间探测共用。

    ★ 为什么：云端每次 Range 往返都有固定开销，30 个站块逐个读 A 列等于 30 次往返。
      实测空自检（24 张表 × 1 次读 3200 行）就要 77 秒，逐块读会是这个数的几十倍。
      读一次、在内存里切片，是这里性价比最高的优化。"""
    try:
        return ws.Range("A1:A%d" % PROBE_ROWS).Value2 or ()
    except Exception:
        return ()


def _block_starts(ws, colvals=None):
    """按 A 列「二级运营检查记录」标题行探测块起点（1-based）。探测不到返回 []。"""
    vals = colvals if colvals is not None else _read_col_a(ws)
    out = []
    for i, row in enumerate(vals):
        v = row[0] if isinstance(row, (list, tuple)) else row
        if isinstance(v, str) and TITLE_KEY in v:
            out.append(i + 1)
    return out


def _block_layout(ws, r0, next_r0, colvals=None):
    """探测一个站块的三处关键行号，兼容 73 项旧块与 80 项新块。

    返回 (item_start, item_end, tail_row, item_count, how)
      item_start = r0 + 3                固定（标题/信息/列头各 1 行）
      item_end   = 合计行 - 1
      tail_row   = 合计行 + 1
      how        = 'probe'（按「合计」字样定位）/ 'seq'（按末个序号行）/ 'step' / 'fallback'

    ★ 为什么必须探测：2026 年 1—11 月是 73 项（块高 78/79），2026-12 起是 80 项（块高 85/86）。
      同一份脚本要同时能写这两种块，写死任一种都会把分数写到错行。
    ★ colvals 传进来就复用（一次大读），不传则自己读这一段的 A 列。
    """
    limit = (next_r0 - 1) if next_r0 else (r0 + 110)
    if limit <= r0:
        limit = r0 + 110
    if colvals is not None:
        vals = colvals[r0 - 1:limit]        # colvals 从第 1 行起，切片即 r0..limit 行
    else:
        vals = ws.Range("A%d:A%d" % (r0, limit)).Value2 or ()
    for i, row in enumerate(vals):
        v = row[0] if isinstance(row, (list, tuple)) else row
        if isinstance(v, str) and v.strip() in TOTAL_WORDS:
            tr = r0 + i
            a = r0 + OFF_ITEM_START
            if tr - 1 < a:                     # 异常块：合计行跑到明细之前
                break
            return a, tr - 1, tr + 1, tr - a, 'probe'

    # 兜底一：没有「合计」字样，就用块内最后一个整数序号行定位明细末尾。
    # 不能用「末行是否为空」猜分页空行 —— 尾行本来就是空的，文字由本脚本写入。
    a = r0 + OFF_ITEM_START
    last_no_row = None
    for i, row in enumerate(vals):
        v = row[0] if isinstance(row, (list, tuple)) else row
        try:
            n = int(v)
        except Exception:
            continue
        if 1 <= n <= 200:
            last_no_row = r0 + i
    if last_no_row and last_no_row >= a:
        return a, last_no_row, last_no_row + 2, last_no_row - a + 1, 'seq'

    # 兜底二：整块没有任何序号，按块步长推
    if next_r0:
        last = next_r0 - 1
        try:
            tailval = ws.Range("A%d" % last).Value2
            if isinstance(tailval, (list, tuple)):
                tailval = tailval[0] if tailval else None
            if tailval is None or str(tailval).strip() == "":
                last -= 1
        except Exception:
            pass
        return a, last - 1, last, last - a, 'step'

    return a, r0 + OFF_ITEM_END, r0 + OFF_TAIL, OFF_ITEM_END - OFF_ITEM_START + 1, 'fallback'


def _fill_block(ws, r0, dct, a=None, b=None):
    """写一块的明细得分/结果/说明/照片列。a/b 由 _block_layout 探测传入。
    → (折算分, 运营段得分, 消费掉的序号集合, 结果与得分矛盾的项数)

    计分与 docs/assets/engine.js 的 inspectResult() 对齐：
      NA 项  → 标准分不进分母、不记得分（effective = 100 − NA标准分）
      符合   → 得标准分（得分栏若给了更小的值，以结果列为准并计入 conflict）
      扣分   → 该项全扣；若手工填了 0<得分<标准分，按部分得分采信
      未出现 → 视为符合（该项不在明细里 = 没被挑出毛病）"""
    if a is None:
        a = r0 + OFF_ITEM_START
    if b is None:
        b = r0 + OFF_ITEM_END
    block = ws.Range("A%d:D%d" % (a, b)).Value2 or ()
    out, got, na, total = [], 0.0, 0.0, 0.0
    used, conflict = set(), 0
    for row in block:
        no, std = row[0], _num(row[3])
        try:
            no = int(no)
        except Exception:
            no = None
        total += std
        if no is not None and no in dct:
            used.add(no)
            sc, res, note, photo, pid = dct[no]
            rn = str(res).strip()
            if rn.upper() == "NA":
                na += std
                out.append(["NA", "NA", note, photo, pid])
                continue
            if rn in OK_WORDS:
                if sc is not None and sc < std:
                    conflict += 1
                score = std
            elif sc is not None and 0 < sc < std:
                score = sc
                conflict += 1
            else:
                if sc is not None and sc >= std:
                    conflict += 1
                score = 0.0
            got += score
            if score >= std:
                out.append([std, "符合", "", photo, pid])
            else:
                out.append([score, rn or "扣分", note, photo, pid])
        else:
            got += std
            out.append([std, "符合", "", "", ""])
    ws.Range("E%d:I%d" % (a, b)).Value2 = out
    eff = total - na
    conv = round(got / eff * 100.0, 2) if eff > 0 else 0.0
    op = round(conv / 100.0 * INSPECT_BASE, 2)
    if op > INSPECT_BASE:
        op = INSPECT_BASE
    if abs(total - 100.0) > 0.01:
        print("[WARN] 第 %d-%d 行站块标准分合计 = %.2f（应为 100），请核对模板。" % (a, b, total))
    return conv, op, used, conflict


def sync_month(ctx, month, rec, meta):
    """把某个月写进 ctx 指向的记录表。→ (有扣分站数, 满分站数, 未检查站数)"""
    try:
        ws = _ws(ctx, month)
    except Exception:
        print("  · 记录表无「%s」sheet，跳过" % month)
        return -1, 0, 0
    # ★ 整列 A 只读一次，块起点探测与 30 个块的区间探测全部复用（省 30 次云端往返）
    colvals = _read_col_a(ws)
    starts = _block_starts(ws, colvals)
    if len(starts) != len(STATIONS):
        print("  · [ERROR]「%s」探测到 %d 块，期望 %d 块，本表不动"
              % (month, len(starts), len(STATIONS)))
        return -1, 0, 0
    now = _now().strftime("%Y-%m-%d %H:%M")
    filled = clean = 0
    skipped = []
    layout_seen = {}            # item_count → 出现次数，用于末尾一行汇报
    for i, st in enumerate(STATIONS):
        r0 = starts[i]
        next_r0 = starts[i + 1] if (i + 1) < len(starts) else None
        a, b, tail, cnt, how = _block_layout(ws, r0, next_r0, colvals)
        layout_seen[cnt] = layout_seen.get(cnt, 0) + 1
        if how == 'fallback' or cnt not in (73, 80):
            # 不中断：探测法已经尽量拿到真区间了，中断等于整月不落表。
            # 但要吼出来，否则 80/73 混排时数字错了没人知道。
            print("  · [WARN] %s 第 %d 块项数 %d（探测法 %s，区间 %d-%d），"
                  "与 73/80 都不符，请核对模板" % (month, i + 1, cnt, how, a, b))
        key = (st, month)
        dct = rec.get(key, {}) or {}
        who, when, veto = meta.get(key, ("", "", ""))
        if key not in meta:
            skipped.append(st)
            continue
        conv, op, used, conflict = _fill_block(ws, r0, dct, a, b)
        if dct:
            filled += 1
        else:
            clean += 1
        if dct and set(dct.keys()) - used:
            print("  · [WARN] %s 序号 %s 在记录表找不到对应行，扣分丢失"
                  % (st, sorted(set(dct.keys()) - used)))
        if conflict:
            print("  · [WARN] %s 有 %d 处「结果」与「得分」不一致，已按结果列计分"
                  % (st, conflict))
        ws.Range("E%d" % (r0 + OFF_INFO)).Value2 = "检查人：%s" % who
        ws.Range("G%d" % (r0 + OFF_INFO)).Value2 = "检查日期：%s" % when
        ws.Range("I%d" % (r0 + OFF_INFO)).Value2 = "生成 %s" % now
        # ★ 尾行必须用探测到的 tail，不能用 OFF_TAIL：
        #   80 项块里 r0+77 是第 75 项，写进去就把该项的序号/标准分/说明覆盖成文字。
        ws.Range("A%d" % tail).Value2 = "折算得分(100)：%s" % conv
        ws.Range("D%d" % tail).Value2 = "运营段得分(%d)：%s" % (INSPECT_BASE, op)
        ws.Range("G%d" % tail).Value2 = "一票否决项：%s" % (veto or "无")
    print("  · 「%s」块版式：%s" % (month,
          "、".join("%d 项 × %d 块" % (k, v) for k, v in sorted(layout_seen.items()))))
    return filled, clean, len(skipped)


def _probe_year(year, fid):
    """只读探测一本记录表：能不能打开、12 张月表各是多少块 / 多少项。
    返回 [(月, 块数, 项数集合 或 None)]，None 表示该月 sheet 不存在。

    ★ 只读不写：不碰任何单元格，Close 时不保存。"""
    out = []
    ctx, opened = _open_ctx(fid)
    try:
        for m in range(1, 13):
            name = "%s-%02d" % (year, m)
            try:
                ws = _ws(ctx, name)
                starts = _block_starts(ws)
            except Exception:
                out.append((name, None, None))
                continue
            if not starts:
                out.append((name, 0, None))
                continue
            cnts = set()
            for i, s in enumerate(starts):
                nx = starts[i + 1] if (i + 1) < len(starts) else None
                _a, _b, _tl, c, _how = _block_layout(ws, s, nx)
                cnts.add(c)
            out.append((name, len(starts), sorted(cnts)))
        return out
    finally:
        if opened:
            _ok, _info = _close_ctx(ctx)
            if not _ok:
                print("  · [WARN] 关闭 %s 未生效：%s" % (year, _info))
            else:
                print("  · 关闭 %s 走的是 %s" % (year, _info))


def _probe_targets():
    """明细为空时的连通性自检。

    ★ 为什么需要：本脚本的主流程在 months 为空时直接 return，
      于是 Workbooks.Open(TARGETS) 这条路径**永远没被走过**。
      等 12 月第一条真实数据进来才第一次 Open，一旦 fileId 失效、
      云文档没权限、或 WPS 弹了「文件已修改」对话框，当月数据就整月落不进来，
      而且现场不会有人认为这是脚本问题。
      空窗期先跑一遍，把这类问题提前暴露出来，成本只有几十秒。
    """
    print("")
    print("-" * 62)
    print("【自检】明细无数据，先验证两本记录表能否打开（只读，不写任何格子）")
    for year in sorted(TARGETS):
        fid = TARGETS[year]
        try:
            res = _probe_year(year, fid)
        except Exception as e:
            print("  · [ERROR] %s 记录表打不开（fileId %s）：%s" % (year, fid, e))
            print("           → 检查该文件是否还在、当前账号有没有打开权限、fileId 是否被复制错")
            continue
        if not res:
            continue
        missing = [n for n, k, c in res if k is None]
        no_blk = [n for n, k, c in res if k == 0]
        bad = [(n, k, c) for n, k, c in res if k not in (None, 0)
               and (k != len(STATIONS) or any(x not in (73, 80) for x in c))]
        ok = [n for n, k, c in res if k not in (None, 0) and n not in [x[0] for x in bad]]
        print("  · %s：可写月表 %d 张%s" % (
            year, len(ok),
            ("，缺 sheet：" + "、".join(missing)) if missing else ""))
        if no_blk:
            print("    [WARN] 这些 sheet 探不到站块标题：%s" % "、".join(no_blk))
        for n, k, c in bad[:6]:
            print("    [WARN] %s 有 %d 块 / 项数 %s，期望 %d 块 / 73 或 80 项"
                  % (n, k, c, len(STATIONS)))
        if ok:
            sample = ok[-1]
            hit = [x for x in res if x[0] == sample][0]
            print("    %s 抽检：%d 块 × %s 项" % (sample, hit[1], hit[2]))
    print("-" * 62)


def _secs(t0):
    """距 t0 的秒数。用 utcnow 差值，不依赖沙箱时区。"""
    return (datetime.datetime.utcnow() - t0).total_seconds()


def main():
    t0 = datetime.datetime.utcnow()
    rows = _read_detail()
    rec, meta, months, dropped = _collect(rows)
    if not months:
        if dropped:
            print("[ERROR] 明细有 %d 行，但「表类型」都不在白名单 %s 内（实际：%s）"
                  % (len(dropped), ACCEPT_TYPES,
                     "、".join(sorted(set(t for _, _, t in dropped)))))
        else:
            print("检查明细暂无数据，跳过（%.1f 秒）" % _secs(t0))
        if PROBE_ON_EMPTY:
            # 空窗期自检：验证两本记录表能打开。任何异常都吞掉，不影响"空表跳过"的语义。
            try:
                _probe_targets()
            except Exception as e:
                print("[WARN] 自检本身出错（不影响主流程）：%s" % e)
        return
    todo = sorted(months)[-RECENT_MONTHS:]
    print("明细现有会计月：%s；本次处理：%s（读明细 %.1f 秒）"
          % ("、".join(sorted(months)), "、".join(todo), _secs(t0)))
    # ★ 补录提醒：明细是累积的，超过 RECENT_MONTHS 的旧月份默认不处理。
    #   现场事后补一条上上个月的扣分时，最容易以为"跑了就同步了"，其实没进范围。
    older = sorted(months)[:-RECENT_MONTHS] if len(months) > RECENT_MONTHS else []
    if older:
        print("  · 另有 %d 个更早月份不在本次范围（要补录就把 RECENT_MONTHS 临时调大）：%s"
              % (len(older), "、".join(older)))

    # ★ 按年份分组：同一本记录表只 Open / Save / Close 一次。
    #   跨 26 日分界时 todo 会有两个月，若恰好同属一年，逐个 Open 等于白白多开一次大簿
    #   （云端开一个 2500 行的簿要十几秒），而自动化触发只有 5 分钟预算。
    by_year = {}
    for month in todo:
        by_year.setdefault(month[:4], []).append(month)

    done = []
    for year in sorted(by_year):
        fid = TARGETS.get(year)
        if not fid:
            print("[WARN] %s 年没有对应记录表的 fileId（TARGETS 里补 %s 项），跳过：%s"
                  % (year, year, "、".join(by_year[year])))
            continue
        t_open = datetime.datetime.utcnow()
        try:
            ctx, opened = _open_ctx(fid)
        except Exception as e:
            print("[ERROR] 打不开 %s 的记录表（fileId %s）：%s" % (year, fid, e))
            continue
        print("  · 打开 %s 记录表（%.1f 秒）" % (year, _secs(t_open)))
        try:
            for month in by_year[year]:
                t_m = datetime.datetime.utcnow()
                f, c, k = sync_month(ctx, month, rec, meta)
                if f >= 0:
                    done.append("%s：有扣分 %d / 满分 %d / 未检查 %d" % (month, f, c, k))
                    print("  · %s 写完（%.1f 秒）" % (month, _secs(t_m)))
            if opened:
                t_s = datetime.datetime.utcnow()
                _ok, _info = _save_ctx(ctx)
                if _ok:
                    print("  · 已保存 %s（%s，%.1f 秒）" % (year, _info, _secs(t_s)))
                else:
                    print("  · [ERROR] %s 保存失败，改动会丢！试过：%s" % (year, _info))
        finally:
            if opened:
                # ★ 关闭结果必须打出来：失败时每触发一次就多开一个句柄，
                #   一个月 15 次提交会堆到云端会话耗尽，不能静默吞掉。
                _ok, _info = _close_ctx(ctx)
                if _ok:
                    print("  · 已关闭 %s（%s）" % (year, _info))
                else:
                    print("  · [WARN] 关闭 %s 未生效：%s" % (year, _info))

    if done:
        print("已同步 · " + " ｜ ".join(done))
    stray = [k for k in rec if k[0] not in STATIONS and k[1] in todo]
    if stray:
        print("[WARN] 有下列站名不在 30 物理站清单内，未消费：%s"
              % "、".join(sorted(set(k[0] for k in stray))))
        print("       现场按服务区（如「华山」）录的应改成物理站（华山南 / 华山北）。")
    print("总耗时 %.1f 秒（云端自动化触发上限 5 分钟，留一半余量才安全）" % _secs(t0))
    return done


def _run():
    """★ 不用 if __name__ == "__main__" 包 main()：
    自动化流程 / 编辑器「运行」按钮下，__name__ 未必是 "__main__"，
    不兜底就会出现「耗时 1.5 秒、输出空白」——看着像跑了其实什么都没干。
    任何异常都必须打到日志里，绝不静默。"""
    try:
        main()
    except Exception as _e:
        try:
            import traceback
            print("[FATAL] %s: %s" % (type(_e).__name__, _e))
            print(traceback.format_exc())
        except Exception:
            pass


_run()
