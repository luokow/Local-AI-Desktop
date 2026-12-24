namespace QwenLocalChat.Core;

public sealed record MemoryWriteOutcome(long Sequence, string SessionId, Exception? Error, bool WasCancelled)
{
    public bool Succeeded => Error is null && !WasCancelled;
}

public sealed class MemoryWriteQueue : IDisposable
{
    private readonly object _gate = new();
    private readonly CancellationTokenSource _stop = new();
    private Task _tail = Task.CompletedTask;
    private int _pendingCount;
    private long _nextSequence;

    public int PendingCount => Volatile.Read(ref _pendingCount);
    public Exception? LastError { get; private set; }
    public event EventHandler? StateChanged;
    public event EventHandler<MemoryWriteOutcome>? Completed;

    public void Enqueue(Func<CancellationToken, Task> write)
        => Enqueue(string.Empty, write);

    public long Enqueue(string sessionId, Func<CancellationToken, Task> write)
    {
        ArgumentNullException.ThrowIfNull(write);
        sessionId ??= string.Empty;
        var sequence = Interlocked.Increment(ref _nextSequence);
        Interlocked.Increment(ref _pendingCount);
        StateChanged?.Invoke(this, EventArgs.Empty);
        lock (_gate)
            _tail = RunAfterAsync(_tail, sequence, sessionId, write);
        return sequence;
    }

    private async Task RunAfterAsync(Task previous, long sequence, string sessionId, Func<CancellationToken, Task> write)
    {
        Exception? error = null;
        var cancelled = false;
        try
        {
            try { await previous.ConfigureAwait(false); } catch { }
            _stop.Token.ThrowIfCancellationRequested();
            await write(_stop.Token).ConfigureAwait(false);
        }
        catch (OperationCanceledException) when (_stop.IsCancellationRequested)
        {
            cancelled = true;
        }
        catch (Exception caught)
        {
            error = caught;
        }
        finally
        {
            LastError = error;
            Interlocked.Decrement(ref _pendingCount);
            Completed?.Invoke(this, new MemoryWriteOutcome(sequence, sessionId, error, cancelled));
            StateChanged?.Invoke(this, EventArgs.Empty);
        }
    }

    public Task DrainAsync()
    {
        lock (_gate) return _tail;
    }

    public void CancelPending() => _stop.Cancel();

    public void Dispose() => _stop.Dispose();
}
