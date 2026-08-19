/**
 * 科普视频管理 - 操作函数
 */

function deleteVideo(id, title) {
    if (!confirm(`确定要删除视频「${title}」吗？此操作不可恢复。`)) {
        return;
    }
    
    fetch(`/admin/video/delete/${id}`, {
        method: 'POST',
        headers: {
            'X-Requested-With': 'XMLHttpRequest'
        }
    })
    .then(response => response.json())
    .then(data => {
        if (data.success) {
            location.reload();
        } else {
            alert('删除失败：' + (data.message || '未知错误'));
        }
    })
    .catch(error => {
        alert('网络错误，请重试');
    });
}
