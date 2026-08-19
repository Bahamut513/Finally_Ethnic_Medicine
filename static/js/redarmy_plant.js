/* 红军本草·药材详情 交互（来自 D:\Destop\minyao\app.js，选择器限定本页）
   收藏/分享为占位入口，正式 API 接入留待后续。 */
(function () {
  var root = document.getElementById('redarmy-detail');
  if (!root) return;

  function $(sel) { return root.querySelector(sel); }
  function $$(sel) { return root.querySelectorAll(sel); }

  var toast = $('#toast');
  var toastTimer;
  function msg(t) {
    if (!toast) return;
    toast.textContent = t;
    toast.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { toast.classList.remove('show'); }, 1600);
  }

  // 收藏：本地占位 toggle（无后端）
  var fav = $('#fav');
  if (fav) {
    fav.addEventListener('click', function () {
      var on = fav.dataset.on === '1';
      fav.dataset.on = on ? '0' : '1';
      fav.textContent = on ? '☆ 收藏' : '★ 已收藏';
      msg(on ? '已取消收藏' : '已加入收藏');
    });
  }

  // 分享：复制当前页地址
  var share = $('#share');
  if (share) {
    share.addEventListener('click', async function () {
      try { await navigator.clipboard.writeText(location.href); msg('页面地址已复制'); }
      catch (e) { msg('已打开分享入口'); }
    });
  }

  // 展开 / 收起 .extra
  var expand = $('#expand');
  if (expand) {
    expand.addEventListener('click', function () {
      $$('.extra').forEach(function (x) { x.style.display = x.style.display === 'flex' ? 'none' : 'flex'; });
      expand.textContent = expand.textContent.indexOf('展开') !== -1 ? '收起全部 ↑' : '展开全部 ↓';
    });
  }

  // 知识图谱：关系图 / 列表 切换
  $$('.tabs button').forEach(function (b) {
    b.addEventListener('click', function () {
      var wrap = b.closest('.graph-card');
      if (!wrap) return;
      b.parentElement.querySelectorAll('button').forEach(function (x) { x.classList.remove('active'); });
      b.classList.add('active');
      var mode = b.dataset.view;
      var graph = wrap.querySelector('.graph');
      var list = wrap.querySelector('.graph-list');
      if (graph) graph.style.display = mode === 'graph' ? 'block' : 'none';
      if (list) list.style.display = mode === 'list' ? 'grid' : 'none';
      msg(b.textContent + '视图');
    });
  });

  // 相关视频/知识 tabs：切换内容面板
  $$('.knowledge-tabs button').forEach(function (b) {
    b.addEventListener('click', function () {
      b.parentElement.querySelectorAll('button').forEach(function (x) { x.classList.remove('active'); });
      b.classList.add('active');
      $$('.knowledge-pane').forEach(function (p) { p.style.display = 'none'; });
      var pane = document.getElementById(b.dataset.pane);
      if (pane) pane.style.display = 'block';
    });
  });

  // 视觉资料：植物图片 / 标本照片 页签切换（仅本卡内）
  $$('.vis-tabs button').forEach(function (b) {
    b.addEventListener('click', function () {
      var wrap = b.closest('.card.specimen');
      if (!wrap) return;
      wrap.querySelectorAll('.vis-tabs button').forEach(function (x) { x.classList.remove('active'); });
      b.classList.add('active');
      wrap.querySelectorAll('.vis-pane').forEach(function (p) { p.style.display = 'none'; });
      var pane = wrap.querySelector('.vis-pane[data-pane="' + b.dataset.pane + '"]');
      if (pane) pane.style.display = 'block';
    });
  });

  // 标本照片：展开 / 收起上传区
  var mediaToggle = $('#media-upload-toggle');
  var mediaBox = $('#media-upload');
  if (mediaToggle && mediaBox) {
    mediaToggle.addEventListener('click', function () {
      var show = mediaBox.style.display === 'none';
      mediaBox.style.display = show ? 'block' : 'none';
      mediaToggle.textContent = show ? '收起上传' : '＋ 添加标本照片';
    });
  }
})();
