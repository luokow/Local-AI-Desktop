using System.Runtime.InteropServices;
using QwenLocalChat.Core;

namespace QwenLocalChat_WinUI;

/// <summary>Windows may expose a built-in voice through desktop SAPI only.
/// Synthesize to a memory stream. Never select a sound device or interpret a script as XML.</summary>
internal static class VideoDesktopNarration
{
    public static Task<byte[]> SpeakAsync(VideoCue cue, string locale, CancellationToken token)
        => Task.Run(() => Render(cue, locale, token), token);

    private static byte[] Render(VideoCue cue, string locale, CancellationToken token)
    {
        const int TextOnly = 16, Mono22050Pcm = 22;
        var handles = new Stack<object>();
        dynamic Keep(object value) { handles.Push(value); return value; }
        dynamic Open(string id) => Keep(Activator.CreateInstance(Type.GetTypeFromProgID(id)
            ?? throw new InvalidDataException("no-voice")) ?? throw new InvalidDataException("no-voice"));
        try
        {
            var language = locale switch { "en-US" => "409", "zh-CN" => "804", _ => throw new InvalidDataException("no-voice") };
            dynamic speaker = Open("SAPI.SpVoice");
            dynamic tokens = Keep(speaker.GetVoices("Language=" + language, ""));
            object? installed = null;
            for (int i = 0; i < (int)tokens.Count; i++)
            {
                dynamic candidate = Keep(tokens.Item(i));
                if (((string)candidate.Id).StartsWith(@"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices\Tokens\TTS_MS_",
                        StringComparison.OrdinalIgnoreCase))
                {
                    installed = candidate;
                    break;
                }
            }
            if (installed == null) throw new InvalidDataException("no-voice");
            speaker.Voice = (dynamic)installed;
            var available = cue.End - cue.Start;
            double original = 0;
            for (int speed = 0; speed <= 3; speed++)
            {
                token.ThrowIfCancellationRequested();
                dynamic audio = Open("SAPI.SpMemoryStream");
                dynamic format = Open("SAPI.SpAudioFormat");
                format.Type = Mono22050Pcm;
                audio.Format = format;
                speaker.AllowAudioOutputFormatChangesOnNextSet = false;
                speaker.AudioOutputStream = audio;
                if (!ReferenceEquals((object)speaker.AudioOutputStream, (object)audio)) throw new InvalidDataException("no-voice");
                speaker.Rate = speed;
                speaker.Speak(cue.Text, TextOnly);
                token.ThrowIfCancellationRequested();
                if ((int)audio.Format.Type != Mono22050Pcm) throw new InvalidDataException("audio-duration");
                var samples = (byte[])audio.GetData();
                if (samples.Length < 2 || samples.Length % 2 != 0) throw new InvalidDataException("silent-voice");
                var seconds = samples.Length / 44100.0;
                if (speed == 0) original = seconds;
                if (original > 1.45 * seconds) break;
                if (seconds <= available) return Wave(samples);
            }
            throw new InvalidDataException("voice-too-long");
        }
        catch (Exception ex) when (ex is COMException or Microsoft.CSharp.RuntimeBinder.RuntimeBinderException)
        {
            throw new InvalidDataException("no-voice",ex);
        }
        finally
        {
            foreach (var handle in handles)
                if (Marshal.IsComObject(handle)) Marshal.ReleaseComObject(handle);
        }
    }

    private static byte[] Wave(byte[] samples)
    {
        using var output = new MemoryStream(samples.Length + 44);
        using var writer = new BinaryWriter(output);
        writer.Write("RIFF"u8);
        writer.Write(36 + samples.Length);
        writer.Write("WAVEfmt "u8);
        writer.Write(16);
        writer.Write((short)1);
        writer.Write((short)1);
        writer.Write(22050);
        writer.Write(44100);
        writer.Write((short)2);
        writer.Write((short)16);
        writer.Write("data"u8);
        writer.Write(samples.Length);
        writer.Write(samples);
        return output.ToArray();
    }
}
