using System.Net.NetworkInformation;

namespace QwenLocalChat.Core;

internal static class LocalServicePort
{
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
