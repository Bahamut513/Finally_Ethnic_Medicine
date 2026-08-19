// static/js/search.js - 优化版本

document.addEventListener('DOMContentLoaded', function() {
    const searchForm = document.getElementById('search-form');
    const typeSelect = document.getElementById('type');
    const categoryField = document.getElementById('category-field');
    const resultsDiv = document.getElementById('search-results');
    const historyBtn = document.getElementById('history-btn');
    const historyPanel = document.getElementById('history-panel');
    const closeHistory = document.getElementById('close-history');
    const resetBtn = document.getElementById('reset-btn');
    const keywordInput = document.getElementById('keyword');
    
    // 从全局变量获取用户认证状态
    const isAuthenticated = window.userAuthenticated === 'true';
    
    // 防抖函数
    function debounce(fn, delay = 300) {
        let timer = null;
        return function(...args) {
            clearTimeout(timer);
            timer = setTimeout(() => fn.apply(this, args), delay);
        };
    }
    
    // 类型切换显示/隐藏药材分类
    if (typeSelect) {
        typeSelect.addEventListener('change', function() {
            if (this.value === 'material') {
                categoryField.classList.remove('hidden');
            } else {
                categoryField.classList.add('hidden');
            }
        });
    }
    
    // 表单提交
    if (searchForm) {
        searchForm.addEventListener('submit', function(e) {
            e.preventDefault();
            performSearch();
        });
    }
    
    // 关键词输入防抖搜索（可选功能）
    if (keywordInput && resultsDiv) {
        keywordInput.addEventListener('input', debounce(function() {
            if (this.value.length >= 2) {
                performSearch();
            }
        }, 500));
    }
    
    // 重置表单
    if (resetBtn) {
        resetBtn.addEventListener('click', function() {
            searchForm.reset();
            categoryField.classList.add('hidden');
            resultsDiv.innerHTML = getEmptyStateHTML('search');
        });
    }
    
    // 获取表单数据
    function getFormData() {
        const formData = {
            q: document.getElementById('keyword').value.trim(),
            type: document.getElementById('type').value,
            family: document.getElementById('family').value,
            location: document.getElementById('location').value,
            category: document.getElementById('category') ? document.getElementById('category').value : 'all',
            altitude_min: document.getElementById('altitude_min').value,
            altitude_max: document.getElementById('altitude_max').value,
            year_from: document.getElementById('year_from').value,
            year_to: document.getElementById('year_to').value,
            sort_by: document.getElementById('sort_by').value,
            sort_order: document.getElementById('sort_order').value
        };
        
        // 添加审核状态（如果存在）
        const statusSelect = document.getElementById('status');
        if (statusSelect) {
            formData.status = statusSelect.value;
        }
        
        return formData;
    }
    
    // 执行搜索
    function performSearch() {
        const formData = getFormData();
        
        // 构建查询字符串
        const params = new URLSearchParams();
        for (let key in formData) {
            if (formData[key]) {
                params.append(key, formData[key]);
            }
        }
        
        // 显示加载中
        resultsDiv.innerHTML = getLoadingHTML();
        
        // 使用 AbortController 实现超时控制
        const controller = new AbortController();
        const timeoutId = setTimeout(() => controller.abort(), 15000); // 15秒超时
        
        // 发送搜索请求
        fetch(`/api/search?${params.toString()}`, {
            signal: controller.signal,
            headers: {
                'Accept': 'application/json'
            }
        })
            .then(response => {
                clearTimeout(timeoutId);
                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}: ${response.statusText}`);
                }
                return response.json();
            })
            .then(data => {
                if (data.success) {
                    displayResults(data.results);
                    
                    // 如果已登录，刷新搜索历史
                    if (isAuthenticated) {
                        loadSearchHistory();
                    }
                } else {
                    resultsDiv.innerHTML = getErrorHTML('搜索失败，请重试');
                }
            })
            .catch(error => {
                clearTimeout(timeoutId);
                console.error('搜索出错:', error);
                if (error.name === 'AbortError') {
                    resultsDiv.innerHTML = getErrorHTML('请求超时，请检查网络后重试');
                } else {
                    resultsDiv.innerHTML = getErrorHTML('网络错误，请重试');
                }
            });
    }
    
    // 显示搜索结果
    function displayResults(results) {
        if (!results || results.length === 0) {
            resultsDiv.innerHTML = getEmptyStateHTML('no-results');
            return;
        }
        
        let html = `<div class="mb-4 text-sm text-gray-500">找到 ${results.length} 条结果</div>`;
        html += '<div class="grid grid-cols-1 md:grid-cols-2 gap-4">';
        
        results.forEach(item => {
            // 图片处理
            const iconClass = item.type === 'herbarium' ? 'fa-leaf' : 'fa-flask';
            const bgColor = item.type === 'herbarium' ? 'bg-teal-600/90' : 'bg-indigo-500/90';
            
            const imageHtml = item.ImagePath 
                ? `<img src="/static/${item.ImagePath}" class="w-full h-full object-cover group-hover:scale-105 transition-transform duration-500" alt="${item.title || ''}" loading="lazy" onerror="this.parentElement.innerHTML='<div class=\'flex items-center justify-center h-full text-gray-300\'><i class=\'fas ${iconClass} text-3xl\'></i></div>';">`
                : `<div class="flex items-center justify-center h-full text-gray-300">
                    <i class="fas ${iconClass} text-3xl"></i>
                   </div>`;
            
            html += `
                <div class="bg-white rounded-xl shadow-sm hover:shadow-lg transition-all duration-300 overflow-hidden border border-gray-100 group">
                    <a href="/detail/${item.type}/${item.id}" class="block">
                        <div class="h-40 bg-gray-100 relative overflow-hidden">
                            ${imageHtml}
                            <span class="absolute top-2 right-2 px-2 py-1 rounded backdrop-blur-sm text-xs text-white ${bgColor}">
                                ${item.type_label}
                            </span>
                        </div>
                        <div class="p-4">
                            <h3 class="font-bold text-gray-900 mb-1 truncate">${escapeHtml(item.title || '')}</h3>
                            <p class="text-xs text-gray-500 mb-2 truncate">${escapeHtml(item.subtitle || '暂无描述')}</p>
                            <div class="flex justify-between items-center text-xs text-gray-400">
                                <span>${escapeHtml(item.Family || '')}</span>
                                ${item.CollectionDate ? `<span>${escapeHtml(item.CollectionDate)}</span>` : ''}
                            </div>
                        </div>
                    </a>
                </div>
            `;
        });
        
        html += '</div>';
        resultsDiv.innerHTML = html;
    }
    
    // HTML转义（防止XSS）
    function escapeHtml(text) {
        if (!text) return '';
        const div = document.createElement('div');
        div.textContent = text;
        return div.innerHTML;
    }
    
    // 加载中状态
    function getLoadingHTML() {
        return '<div class="text-center py-12"><i class="fas fa-spinner fa-spin text-3xl text-teal-600"></i><p class="mt-2 text-gray-500">搜索中...</p></div>';
    }
    
    // 错误状态
    function getErrorHTML(message) {
        return `<div class="text-center py-12 text-red-500">
            <i class="fas fa-exclamation-circle text-4xl mb-3"></i>
            <p>${escapeHtml(message)}</p>
        </div>`;
    }
    
    // 空状态
    function getEmptyStateHTML(type) {
        if (type === 'search') {
            return '<div class="text-center py-12 text-gray-400"><i class="fas fa-search text-4xl mb-3"></i><p>输入搜索条件开始查询</p></div>';
        }
        return `
            <div class="text-center py-16 bg-white rounded-2xl border border-dashed border-gray-300">
                <i class="fas fa-inbox text-5xl text-gray-300 mb-4"></i>
                <p class="text-gray-500">没有找到匹配的标本</p>
                <p class="text-sm text-gray-400 mt-2">试试其他搜索条件</p>
            </div>
        `;
    }
    
    // 加载搜索历史
    function loadSearchHistory() {
        fetch('/search/history')
            .then(response => {
                if (!response.ok) throw new Error('加载失败');
                return response.json();
            })
            .then(data => {
                const historyList = document.getElementById('history-list');
                if (!historyList) return;
                
                if (data.success && data.history && data.history.length > 0) {
                    let html = '';
                    data.history.forEach(item => {
                        const searchDate = new Date(item.SearchTime);
                        const formattedDate = searchDate.toLocaleDateString('zh-CN');
                        const safeKeyword = escapeHtml(item.Keyword);
                        html += `
                            <div class="flex justify-between items-center p-2 hover:bg-gray-50 rounded-lg">
                                <a href="javascript:void(0)" onclick="document.getElementById('keyword').value='${safeKeyword}'; document.getElementById('search-form').dispatchEvent(new Event('submit'));" class="text-sm text-gray-700 hover:text-teal-600">
                                    <i class="fas fa-history text-xs text-gray-400 mr-2"></i>
                                    ${safeKeyword}
                                </a>
                                <span class="text-xs text-gray-400">${formattedDate}</span>
                            </div>
                        `;
                    });
                    historyList.innerHTML = html;
                } else {
                    historyList.innerHTML = '<div class="text-center text-gray-400 py-4">暂无搜索历史</div>';
                }
            })
            .catch(error => {
                console.error('加载搜索历史失败:', error);
                const historyList = document.getElementById('history-list');
                if (historyList) {
                    historyList.innerHTML = '<div class="text-center text-gray-400 py-4">加载失败</div>';
                }
            });
    }
    
    // 搜索历史面板
    if (historyBtn) {
        historyBtn.addEventListener('click', function(e) {
            e.stopPropagation();
            historyPanel.classList.toggle('hidden');
            if (isAuthenticated) {
                loadSearchHistory();
            }
        });
    }
    
    if (closeHistory) {
        closeHistory.addEventListener('click', function() {
            historyPanel.classList.add('hidden');
        });
    }
    
    // 点击外部关闭历史面板
    document.addEventListener('click', function(e) {
        if (historyPanel && !historyPanel.contains(e.target) && historyBtn && !historyBtn.contains(e.target)) {
            historyPanel.classList.add('hidden');
        }
    });
    
    // 如果URL中有搜索参数，自动执行搜索
    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.has('q')) {
        const keywordEl = document.getElementById('keyword');
        if (keywordEl) {
            keywordEl.value = urlParams.get('q');
            performSearch();
        }
    }
});