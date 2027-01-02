using System.Net.NetworkInformation;

namespace QwenLocalChat.Core;

internal static class LocalServicePort
{
    // Process exit and socket teardown do not necessarily complete together.
    // Observe only. A replacement listener is never ours to stop.
    public static async Task<bool> WaitForReleaseAsync(int port, CancellationToken cancellationToken)
    {
        if (HasNoListener(port)) return true;
        for (var retry = 0; retry < 20; retry++)
        {
            await Task.Delay(100, cancellationToken);
            if (HasNoListener(port)) return true;
        }
        return false;
    }

    public static bool HasNoListener(int port)
    {
        try
        {
            var listeners = IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners();
            return !listeners.Any(endpoint => endpoint.Port == port);
        }
        catch (NetworkInformationException)
        {
            // If the OS cannot list listeners, fall back to the service's normal health and identity checks.
            return false;
        }
    }
}
