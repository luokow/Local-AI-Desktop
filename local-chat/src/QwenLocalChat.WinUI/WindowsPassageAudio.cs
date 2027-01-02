using Microsoft.UI.Dispatching;
using QwenLocalChat.Core;
using Windows.Media.Core;
using Windows.Media.Devices;
using Windows.Media.Playback;
using Windows.Media.SpeechSynthesis;

namespace QwenLocalChat_WinUI;

/// <summary>A single in-memory Windows synthesis stream. No media keys, files or recording.</summary>
internal sealed class WindowsPassageAudio : IPassageAudio
{
    private readonly SpeechSynthesisStream _stream;
    private MediaSource? _source;
    private MediaPlayer? _player;
    public event Action<bool>? Ended;

    private WindowsPassageAudio(SpeechSynthesisStream stream) => _stream = stream;

    public static async Task<IPassageAudio> PrepareAsync(string selected, VoiceInformation voice, double rate,
        DispatcherQueue dispatcher, CancellationToken token)
    {
        token.ThrowIfCancellationRequested();
        if (string.IsNullOrEmpty(MediaDevice.GetDefaultAudioRenderId(AudioDeviceRole.Default)))
            throw new InvalidOperationException("No audio output");
        using var synth = new SpeechSynthesizer { Voice = voice };
        synth.Options.SpeakingRate = rate;
        var audio = new WindowsPassageAudio(await synth.SynthesizeTextToStreamAsync(selected).AsTask(token));
        try
        {
            token.ThrowIfCancellationRequested();
            audio._source = MediaSource.CreateFromStream(audio._stream, audio._stream.ContentType);
            var player = audio._player = new MediaPlayer();
            player.AutoPlay = false;
            player.CommandManager.IsEnabled = false;
            player.MediaEnded += (_, _) => dispatcher.TryEnqueue(() => audio.Ended?.Invoke(false));
            player.MediaFailed += (_, _) => dispatcher.TryEnqueue(() => audio.Ended?.Invoke(true));
            player.Source = audio._source;
            return audio;
        }
        catch
        {
            audio.Dispose();
            throw;
        }
    }

    public void Play() => _player!.Play();
    public void Pause() => _player!.Pause();

    public void Dispose()
    {
        Ended = null;
        // Loss of an audio endpoint can also make Pause or Close fail.
        try { _player?.Pause(); } catch (Exception) { }
        try { _player?.Dispose(); } catch (Exception) { }
        try { _source?.Dispose(); } catch (Exception) { }
        try { _stream.Dispose(); } catch (Exception) { }
        _player = null;
        _source = null;
    }
}
