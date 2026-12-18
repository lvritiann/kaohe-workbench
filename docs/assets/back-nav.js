/* ============================================================================
 * BACK-NAV v1  —  考核工作台「物理返回键 / 左滑手势」固定两级导航
 * ----------------------------------------------------------------------------
 * 背景（2026-12-18）：
 *   考核系统是从综合管理平台 Hub（https://lvritiann.github.io/hub/）用 WebView
 *   壳（安卓 APK / 鸿蒙）点进来的。Hub 里其它子系统都注入了 hub-home.js，
 *   右上角有「首页」按钮直接回 Hub；唯独考核系统从来没注入，导致用户按手机
 *   返回键只会退回浏览器历史里「上一次打开的那一块」，永远回不到 Hub。
 *
 * 用户要的行为（原话）：打完分返回 → 回打分台（考核首页）；再返回 → 永远回 Hub。
 *   这就是一个固定的两级映射，跟浏览器历史栈里到底压了什么无关：
 *     · 打分页 score.html   按返回 → index.html（考核工作台首页）
 *     · 考核首页 index.html 按返回 → Hub（https://lvritiann.github.io/hub/）
 *   其它二级页（rank/eff/calc/status/direct）按返回 → index.html。
 *
 * 为什么不用 history.back()：
 *   hub-home.js 的注释已经讲透 —— 跨站进入时 history 里未必有 Hub，
 *   退错地方比多一次加载更糟。这里同理：我们直接接管返回键，跳到明确的地址。
 *
 * 做法（History API 哨兵法）：
 *   页面加载时用 history.pushState 压一个「当前页」哨兵；当用户按返回键/左滑，
 *   浏览器会从哨兵后退一格、触发 popstate —— 此时我们不让它真的后退，
 *   而是 location.replace 到「该页面的固定上级」。这样连续按返回键时，
 *   每一级都落到指定页面，形成 hub ↔ 首页 ↔ 打分页 的「来回」闭环。
 *
 * ★ 硬约束（沿用 hub-home.js）：不得影响桌面端。
 *   电脑（鼠标/触控板 / 宽屏 >1024px）直接 return，不注册任何事件，
 *   桌面端浏览器返回键保持原样。
 * ========================================================================== */
(function () {
  'use strict';

  var HUB = window.HUB_HOME_URL || 'https://lvritiann.github.io/hub/';
  /* 每页在引入前设置 window.BACK_TARGET：该页按返回键要去的地方。
     留空则默认回考核首页 index.html。 */
  var DEFAULT_TARGET = 'index.html';

  /* 首页自身：返回键 → Hub；其余页 → 考核首页 */
  var isHome = /(^|\/)index\.html$/.test(location.pathname) ||
    /\/$/.test(location.pathname) ||
    /\/kaohe-workbench\/?$/.test(location.pathname);
  var TARGET = window.BACK_TARGET || (isHome ? HUB : DEFAULT_TARGET);

  /* ---- 桌面端零改动闸门 ----
     移动端判定：触屏指针 或 UA 含移动/WebView 特征；同时排除宽屏桌面。
     安卓 APK / 鸿蒙壳的 WebView 里 pointer:coarse 一般成立，但个别内核
     返回 false，故加 UA 兜底，确保手机上一定生效。 */
  var coarse = false;
  try { coarse = window.matchMedia('(pointer: coarse)').matches; } catch (e) { }
  var ua = '';
  try { ua = navigator.userAgent || ''; } catch (e) { }
  var mobileUA = /Android|iPhone|iPad|iPod|HarmonyOS|ArkWeb|Mobile|MicroMessenger/i.test(ua);
  var vw = window.innerWidth || document.documentElement.clientWidth || 0;
  if ((!coarse && !mobileUA) || vw > 1024) return;

  /* ---- 哨兵法接管返回键 ---- */
  var sent = false;
  function pushSentinel() {
    try { history.pushState({ __backNav: 1 }, ''); } catch (e) { }
  }
  function onPop() {
    /* 用户按了返回键：浏览器从哨兵后退，popstate 触发。
       立刻跳到固定上级；replace 避免把当前页又压回历史形成死循环。 */
    if (sent) return;
    sent = true;
    location.replace(TARGET);
  }

  pushSentinel();
  window.addEventListener('popstate', onPop);

  /* 本页内部若有 <a href> 正常跳转（如底部 tabbar、打分页「退出」），
     页面会被卸载，不需要额外清理 —— 新页面会重新压自己的哨兵。 */
})();
