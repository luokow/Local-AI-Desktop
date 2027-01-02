namespace QwenLocalChat.Core;

public interface IPassageAudio : IDisposable
{
    event Action<bool>? Ended;
    void Play();
    void Pause();
}

public enum PassageState { Idle, Preparing, Playing, Paused, Stopped, Finished, Failed }

public sealed class PassageReader(Func<bool> isCurrent)
{
    public PassageState State { get; private set; }
    public event Action? Changed;
    private CancellationTokenSource? _preparing;
    private IPassageAudio? _audio;
    private Action<bool>? _ended;

    // All calls, including completion notifications from the adapter, run on the UI dispatcher.
    public async Task StartAsync(string selection, Func<string, CancellationToken, Task<IPassageAudio>> prepare)
    {
        if (string.IsNullOrWhiteSpace(selection) || _preparing != null || _audio != null || !isCurrent()) return;
        using var pending = new CancellationTokenSource();
        _preparing = pending;
        Update(PassageState.Preparing);
        try
        {
            var audio = await prepare(selection, pending.Token);
            if (!ReferenceEquals(_preparing, pending))
            {
                audio.Dispose();
                return;
            }
            _preparing = null;
            _audio = audio;
            if (!isCurrent()) { Stop(); return; }
            _ended = failed =>
            {
                if (ReferenceEquals(_audio, audio))
                    Finish(failed ? PassageState.Failed : PassageState.Finished);
            };
            audio.Ended += _ended;
            audio.Play();
            if (_audio != null) Update(PassageState.Playing);
        }
        catch (Exception)
        {
            if (!pending.IsCancellationRequested) Finish(PassageState.Failed);
        }
    }

    public void TogglePause()
    {
        if (_audio is not { } player) return;
        if (!isCurrent()) { Stop(); return; }
        var pause = State == PassageState.Playing;
        try
        {
            if (pause) player.Pause();
            else player.Play();
            if (_audio != null) Update(pause ? PassageState.Paused : PassageState.Playing);
        }
        catch (Exception) { Finish(PassageState.Failed); }
    }

    public void Stop()
    {
        if (_preparing != null || _audio != null) Finish(PassageState.Stopped);
    }

    private void Finish(PassageState state)
    {
        var preparing = _preparing;
        _preparing = null;
        preparing?.Cancel();
        if (_audio is { } player)
        {
            _audio = null;
            player.Ended -= _ended;
            _ended = null;
            player.Dispose();
        }
        Update(state);
    }

    private void Update(PassageState state)
    {
        State = state;
        Changed?.Invoke();
    }
}
