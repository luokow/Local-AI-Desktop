namespace QwenLocalChat.Core;

/// <summary>One send owns both operations. Memory is optional, the model is required.</summary>
public static class ChatPreparation
{
    public static async Task<(string? Context, Exception? Error)> RunAsync(
        Func<CancellationToken, Task> prepareModel, Func<CancellationToken, Task<string>>? recall,
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        var model = prepareModel(cancellationToken);
        if (recall is null || model.IsFaulted || model.IsCanceled)
        {
            await model;
            return (null, null);
        }

        using var scope = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        var memory = TryRecallAsync(recall, scope.Token);
        try { await model; }
        catch
        {
            scope.Cancel();
            await memory;
            throw;
        }
        var result = await memory;
        cancellationToken.ThrowIfCancellationRequested();
        return result;
    }

    private static async Task<(string? Context, Exception? Error)> TryRecallAsync(
        Func<CancellationToken, Task<string>> recall, CancellationToken token)
    {
        try { return (await recall(token), null); }
        catch (Exception error) { return (null, error); }
    }
}
