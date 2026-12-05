namespace QwenLocalChat.Core;

/// <summary>
/// Classifies SYSTEM transcript lines so model-lifecycle chatter is not re-persisted
/// and re-appended on every cold start (which previously duplicated "已复用…" notices).
/// </summary>
public static class SystemNoticePolicy
{
    public static bool IsEmptySessionPlaceholder(string label, string? text)
        => string.Equals(label, "SYSTEM", StringComparison.OrdinalIgnoreCase)
           && text is "新会话已开始。可在顶栏切换或新建会话；切换不会中断其它会话的生成。"
               or "当前会话为空。"
               or "正在检查本地模型服务；长期记忆和磁盘日志默认关闭。"
               or "欢迎使用 Local AI：聊天和视频模型仅监听本机回环地址，不调用云端 API。"
               or "快速上手：顶栏可切换/新建会话；底部开关控制 MemOS 与日志；「设置」调参数；停止或达上限后可用「继续生成」；「更多」里可导出对话。"
               or "已清空当前会话内容。其它会话与 MemOS/日志文件未被删除。";

    public static bool IsModelLifecycleNotice(string? text)
    {
        if (string.IsNullOrWhiteSpace(text)) return false;
        var t = text.Trim();
        return t.Contains("已复用当前本地模型服务", StringComparison.Ordinal)
               || t.Contains("本地模型服务已由本窗口启动", StringComparison.Ordinal)
               || t.StartsWith("正在检查本地模型服务", StringComparison.Ordinal);
    }

    /// <summary>Whether a transcript row should be written into sessions.json.</summary>
    public static bool ShouldPersist(string label, string text)
    {
        if (!string.Equals(label, "SYSTEM", StringComparison.OrdinalIgnoreCase))
            return true;
        return !IsModelLifecycleNotice(text);
    }
}
