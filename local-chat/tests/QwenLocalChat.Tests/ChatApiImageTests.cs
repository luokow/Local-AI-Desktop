using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using QwenLocalChat.Core;

internal static class ChatApiImageTests
{
    public static void Wire() => Run().GetAwaiter().GetResult();

    public static void Unsupported() => RejectUnsupported().GetAwaiter().GetResult();

    private static async Task RejectUnsupported()
    {
        using var server = new TcpListener(IPAddress.Loopback, 0);
        server.Start();
        var root = Directory.CreateTempSubdirectory("api-image-reject-");
        try
        {
            var address = $"http://127.0.0.1:{((IPEndPoint)server.LocalEndpoint).Port}/v1/";
            foreach (var protocol in new[] { ChatApiProtocol.ChatCompletions, ChatApiProtocol.Anthropic, ChatApiProtocol.Gemini })
            {
                var localRoot = Path.Combine(root.FullName, protocol.ToString());
                var store = new ChatApiStore(localRoot);
                var profile = store.SaveModel(null, false, "fixture", protocol, address, "model", "synthetic-key", new());
                var row = new ChatMessage("user", "look") { ApiImage = new("image/png", [1, 2, 3]) };
                try
                {
                    await ChatApiClient.CompleteAsync(store.Open(profile), [row], false, TimeSpan.FromSeconds(5), null, CancellationToken.None);
                    throw new InvalidOperationException("An unsupported protocol accepted an image");
                }
                catch (ChatApiRequestException) { }
            }
            if (server.Pending()) throw new InvalidOperationException("Unsupported image reached the network");
        }
        finally { root.Delete(recursive: true); }
    }

    private static async Task Run()
    {
        foreach (var protocol in new[] { ChatApiProtocol.OpenAIChat, ChatApiProtocol.Responses })
        {
            using var server = new TcpListener(IPAddress.Loopback, 0);
            server.Start();
            using var cancel = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            var root = Directory.CreateTempSubdirectory("api-image-wire-");
            try
            {
                var store = new ChatApiStore(root.FullName);
                var address = $"http://127.0.0.1:{((IPEndPoint)server.LocalEndpoint).Port}/v1/";
                var profile = store.SaveModel(null, false, "fixture", protocol, address, "model", "synthetic-key", new());
                var connection = store.Open(profile);
                byte[] bytes = Convert.FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAEElEQVR4nGP8zwACTGCSAQANHQEDgslx/wAAAABJRU5ErkJggg==");
                var row = new ChatMessage("user", "look") { ApiImage = new("image/png", bytes) };
                var call = ChatApiClient.CompleteAsync(connection, [row], false, TimeSpan.FromSeconds(10), null, cancel.Token);
                using var peer = await server.AcceptTcpClientAsync(cancel.Token);
                using var reader = new StreamReader(peer.GetStream(), Encoding.ASCII, false, 1024, leaveOpen: true);
                var requestLine = await reader.ReadLineAsync(cancel.Token);
                if (requestLine is null || !requestLine.StartsWith("POST ", StringComparison.Ordinal)) throw new InvalidOperationException("No POST");
                var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
                while (await reader.ReadLineAsync(cancel.Token) is { Length: > 0 } line)
                {
                    var pair = line.Split(':', 2); headers.Add(pair[0], pair[1].Trim());
                }
                if (headers.GetValueOrDefault("Authorization") != "Bearer synthetic-key") throw new InvalidOperationException("Wrong key");
                var content = new char[int.Parse(headers["Content-Length"], System.Globalization.CultureInfo.InvariantCulture)];
                if (await reader.ReadBlockAsync(content.AsMemory(), cancel.Token) != content.Length) throw new InvalidOperationException("Truncated request");
                using var doc = JsonDocument.Parse(new string(content));
                var rootJson = doc.RootElement;
                var container = rootJson.GetProperty(protocol == ChatApiProtocol.Responses ? "input" : "messages");
                var parts = container[0].GetProperty("content");
                var expectedType = protocol == ChatApiProtocol.Responses ? "input_image" : "image_url";
                if (parts[1].GetProperty("type").GetString() != expectedType) throw new InvalidOperationException("Wrong image part");
                var actual = parts[1].GetProperty("image_url");
                var url = protocol == ChatApiProtocol.Responses ? actual.GetString() : actual.GetProperty("url").GetString();
                if (url != "data:image/png;base64," + Convert.ToBase64String(bytes)) throw new InvalidOperationException("Image bytes differ");
                var body = protocol == ChatApiProtocol.Responses
                    ? "{\"status\":\"completed\",\"output\":[{\"type\":\"message\",\"role\":\"assistant\",\"content\":[{\"type\":\"output_text\",\"text\":\"ok\"}]}]}"
                    : "{\"choices\":[{\"message\":{\"role\":\"assistant\",\"content\":\"ok\"},\"finish_reason\":\"stop\"}]}";
                var data = Encoding.UTF8.GetBytes(body);
                var response = Encoding.ASCII.GetBytes($"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {data.Length}\r\nConnection: close\r\n\r\n");
                await peer.GetStream().WriteAsync(response, cancel.Token);
                await peer.GetStream().WriteAsync(data, cancel.Token);
                if ((await call).Content != "ok") throw new InvalidOperationException("Reply not received");
                var serialized = JsonSerializer.Serialize(row);
                if (serialized.Contains("ApiImage", StringComparison.Ordinal)
                    || serialized.Contains(Convert.ToBase64String(bytes), StringComparison.Ordinal))
                    throw new InvalidOperationException("Image serialized into session");
            }
            finally { root.Delete(recursive: true); }
        }
    }
}
